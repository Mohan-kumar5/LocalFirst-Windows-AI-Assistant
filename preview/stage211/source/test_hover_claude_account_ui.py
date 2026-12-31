"""Real authenticated loopback UI routes; injected native dialog and synthetic keys only."""
import json,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from test_hover_provider_store import ProtectedAPIProfiles,LocalFileCAS,SyntheticProtector
from hover_native_provider_enrollment import EnrollmentController
from hover_claude_account_ui import ClaudeAccountUIBridge,ClaudeOnlyProfiles,MODEL,KEY_PAGE,native_claude_account_ui

class ClaudeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
        self.path=p/"synthetic-api.bin";self.opened=[];self.dialogs=[];self.clear=[]
        self.key="synthetic-only-claude-key-one";self.free=True;self.replace=False
        def backend(active):
            return EnrollmentController(self.store(),lambda provider,slot:self.clear.append((provider,slot)) is None and active())
        def dialog(review,active,submit):
            self.dialogs.append((review.provider,review.slot,review.model,review.purpose))
            return submit(self.key,confirmed=True,cost_reviewed=self.free,replacement=self.replace)
        self.bridge=ClaudeAccountUIBridge(backend,lambda url:self.opened.append(url) is None,dialog,fixture_only=True)
        (p/"workspace").mkdir();self.models=FakeModels();self.app=LocalFirst(p/"workspace",models=self.models)
        self.server=LocalServer(0,self.app,siwc_account_ui=self.bridge)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        worker=self.bridge._worker
        if worker:worker.join(3)
        self.assertEqual(self.models.calls,[])
    def store(self):return ClaudeOnlyProfiles(LocalFileCAS(self.path),SyntheticProtector())
    def call(self,d=None,path="/api/siwc-account-ui",auth=True):
        h={"Content-Type":"application/json","Origin":self.server.origin}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        with urlopen(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=5) as r:return json.loads(r.read())
    def prepare(self,slot=1,purpose="save",model=MODEL):
        return self.call(dict(op="prepare",provider="claude",slot=slot,model=model,purpose=purpose))
    def op(self,p,op,**kw):return self.call(dict(op=op,slot=p["slot"],ticket=p["ticket"],**kw))
    def wait(self,p,state):
        for _ in range(100):
            v=self.op(p,"status")
            if v["state"]==state:return v
            if v["state"] in ("failed","removed","saved","cancelled","refused","expired"):self.fail(str(v))
            time.sleep(.02)
        self.fail("timeout")
    def start(self,slot=1,purpose="save"):
        p=self.prepare(slot,purpose);self.assertEqual(p["state"],"prepared")
        self.op(p,"begin",confirmed=True,plan_consent=True)
        self.wait(p,"browser_requested" if purpose=="save" else "remove_ready")
        return p
    def finish(self,p,state):
        self.op(p,"finish",confirmed=True)
        return self.wait(p,state)
    def test_card_open_save_local_only_then_selected_signout(self):
        v=self.call(path="/api/provider-connections")
        self.assertTrue(v["claude_account_ui"]["fixture_only"]);self.assertNotIn("siwc_account_ui",v);self.assertFalse(v["authorization_enabled"])
        p=self.start(2)
        self.assertEqual(self.opened,[KEY_PAGE]);self.assertEqual(self.dialogs,[])
        r=self.finish(p,"saved")
        for forbidden in (self.key,"binding","revision","authorization_url"):
            self.assertNotIn(forbidden,json.dumps(r))
        self.assertFalse(r["identity_verified"]);self.assertFalse(r["models_verified"]);self.assertFalse(r["billing_verified"]);self.assertFalse(r["inference_enabled"])
        self.assertTrue(self.store().metadata("claude",2).saved)
        self.assertFalse(self.store().metadata("claude",1).saved)
        self.assertFalse(self.store().metadata("gemini",2).saved)
        self.assertNotIn(self.key.encode(),self.path.read_bytes())
        self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        p=self.start(2,"remove");self.finish(p,"removed")
        self.assertEqual(self.opened,[KEY_PAGE]);self.assertFalse(self.store().metadata("claude",2).saved)
    def test_wrong_model_cost_consent_and_renderer_secret_refusal(self):
        self.assertFalse(self.prepare(model="wrong-model")["ok"])
        p=self.prepare()
        self.assertFalse(self.op(p,"begin",confirmed=True,plan_consent=False)["ok"])
        self.assertEqual(self.opened,[])
        self.op(p,"begin",confirmed=True,plan_consent=True);self.wait(p,"browser_requested")
        self.assertFalse(self.op(p,"finish",confirmed=True,key=self.key)["ok"]);self.assertEqual(self.dialogs,[])
        self.free=False;self.finish(p,"failed");self.assertFalse(self.store().metadata("claude",1).saved)
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403)
    def test_duplicate_stale_and_replace(self):
        p=self.start();self.finish(p,"saved")
        self.finish(self.start(2),"failed")
        self.key="synthetic-only-claude-key-two"
        p=self.start();self.finish(p,"failed")
        self.replace=True
        p=self.start();self.finish(p,"saved")
        p=self.start(2)
        self.store().save_selected("claude",2,MODEL,"synthetic-only-other-key",expected_revision=0,authorized=True)
        self.key="synthetic-only-new-key-three";self.finish(p,"failed")
        self.assertTrue(self.store().metadata("claude",2).saved)
    def test_terminal_receipt_waits_for_dialog_and_cleanup(self):
        entered=threading.Event();release=threading.Event();base=self.bridge._dialog
        def held(*args):
            result=base(*args);entered.set();release.wait(3);return result
        self.bridge._dialog=held;p=self.start()
        try:
            self.op(p,"finish",confirmed=True);self.assertTrue(entered.wait(2))
            self.assertTrue(self.store().metadata("claude",1).saved)
            self.assertEqual(self.op(p,"status")["state"],"committing")
            self.assertEqual(self.prepare(2)["state"],"refused")
            self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        finally:release.set()
        r=self.wait(p,"saved");self.assertFalse(r["inference_enabled"])
        self.assertIsNone(self.bridge._worker);self.assertIsNone(self.bridge._controller)
        self.assertEqual(self.prepare(2)["state"],"prepared")
        self.assertFalse(self.store().metadata("claude",2).saved)
    def test_cancel_after_durable_save_returns_receipt_without_authority(self):
        entered=threading.Event();release=threading.Event();base=self.bridge._dialog
        def held(*args):
            result=base(*args);entered.set();release.wait(3);return result
        self.bridge._dialog=held;p=self.start(2)
        try:
            self.op(p,"finish",confirmed=True);self.assertTrue(entered.wait(2))
            self.assertTrue(self.store().metadata("claude",2).saved)
            receipt={"provider":"claude","slot":2,"purpose":"save","outcome":"saved_commit_confirmed","inference_enabled":False}
            cancelled=self.op(p,"cancel");self.assertEqual(cancelled["local_record_receipt"],receipt)
            self.assertIsNone(cancelled["ticket"]);self.assertIsNone(cancelled["slot"])
            stopped=self.call({},path="/api/stop");self.assertEqual(stopped["local_record_receipt"],receipt)
            self.assertFalse(self.op(p,"status")["ok"]);self.assertFalse(self.prepare(1)["ok"])
            self.call({},path="/api/resume");self.assertFalse(self.prepare(1)["ok"])
        finally:
            worker=self.bridge._worker;release.set()
            if worker:worker.join(3)
        self.assertTrue(self.store().metadata("claude",2).saved)
        self.assertFalse(self.store().metadata("claude",1).saved)
        self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        print(json.dumps({"actual_authenticated_http":True,"committed_save_cancel_and_stop_receipt":receipt,"old_ticket_refused":True,"worker_held_prepare_refused":True,"synthetic_only":True}))
    def test_stop_during_already_authorized_cas_waits_and_reports_commit(self):
        from unittest.mock import patch
        entered=threading.Event();release=threading.Event();returned=threading.Event();results=[];late=[]
        original=ClaudeOnlyProfiles._commit
        def held(store,*args):
            entered.set();release.wait(3);return original(store,*args)
        base=self.bridge._dialog
        def dialog(review,active,submit):
            result=base(review,active,submit);returned.wait(3)
            late.append(submit("synthetic-only-other-key",confirmed=True,cost_reviewed=True));return result
        self.bridge._dialog=dialog;p=self.start()
        with patch.object(ClaudeOnlyProfiles,"_commit",held):
            self.op(p,"finish",confirmed=True);self.assertTrue(entered.wait(2))
            def stop():
                results.append(self.call({},path="/api/stop"));returned.set()
            stopper=threading.Thread(target=stop);stopper.start()
            try:
                for _ in range(200):
                    if self.app.approvals.stopped:break
                    time.sleep(.005)
                self.assertTrue(self.app.approvals.stopped);self.assertTrue(stopper.is_alive());self.assertEqual(results,[])
            finally:release.set()
            stopper.join(4);returned.set();worker=self.bridge._worker
            if worker:worker.join(3)
        self.assertEqual(len(results),1);self.assertEqual(results[0]["local_record_receipt"]["outcome"],"saved_commit_confirmed")
        self.assertEqual(late,[False]);self.assertTrue(self.store().metadata("claude",1).saved)
        self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        print(json.dumps({"actual_authenticated_http":True,"stop_waited_for_already_authorized_cas":True,"receipt":results[0]["local_record_receipt"],"late_submit_refused":True,"synthetic_only":True}))
    def test_uncertain_after_storage_write_reports_review_required(self):
        from unittest.mock import patch
        entered=threading.Event();release=threading.Event();original=ClaudeOnlyProfiles._commit;base=self.bridge._dialog
        def uncertain(store,*args):
            original(store,*args);raise OSError("synthetic lost commit receipt")
        def held(*args):
            result=base(*args);entered.set();release.wait(3);return result
        self.bridge._dialog=held;p=self.start()
        with patch.object(ClaudeOnlyProfiles,"_commit",uncertain):
            try:
                self.op(p,"finish",confirmed=True);self.assertTrue(entered.wait(2))
                self.assertTrue(self.store().metadata("claude",1).saved)
                r=self.call({},path="/api/stop");self.assertEqual(r["local_record_receipt"]["outcome"],"commit_outcome_unconfirmed")
            finally:
                worker=self.bridge._worker;release.set()
                if worker:worker.join(3)
        self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
    def test_stop_and_cancel_before_native_submit(self):
        entered=threading.Event();release=threading.Event()
        def dialog(review,active,submit):
            entered.set();release.wait(3);self.assertFalse(submit(self.key,confirmed=True,cost_reviewed=True))
        self.bridge._dialog=dialog;p=self.start();self.op(p,"finish",confirmed=True)
        try:
            self.assertTrue(entered.wait(2));r=self.call({},path="/api/stop");self.assertEqual(r["local_record_receipt"]["outcome"],"cancelled_before_commit");self.call({},path="/api/resume")
        finally:
            worker=self.bridge._worker;release.set()
            if worker:worker.join(3)
        self.assertFalse(self.store().metadata("claude",1).saved)
        self.assertFalse(self.op(p,"status")["ok"])
    def test_expiry_and_wrong_role_store(self):
        now=[100.]
        self.bridge._clock=lambda:now[0]
        p=self.prepare(5);now[0]+=61
        self.assertEqual(self.op(p,"begin",confirmed=True,plan_consent=True)["state"],"expired")
        self.assertEqual(self.opened,[])
        wrong=ProtectedAPIProfiles(LocalFileCAS(self.path),SyntheticProtector())
        wrong.save_selected("gemini",1,"gemini-helium","synthetic-wrong-role-key",expected_revision=0,authorized=True)
        before=self.path.read_bytes()
        p=self.prepare(1);self.op(p,"begin",confirmed=True,plan_consent=True);self.wait(p,"failed")
        self.assertEqual(self.path.read_bytes(),before);self.assertEqual(self.opened,[])
    def test_unauthenticated_wrong_slot_wrong_provider_and_default(self):
        with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",provider="claude",slot=1,model=MODEL,purpose="save"),auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.call(dict(op="prepare",provider="gpt",slot=1,model=MODEL,purpose="save"))["ok"])
        p=self.prepare();self.assertFalse(self.call(dict(op="begin",slot=2,ticket=p["ticket"],confirmed=True,plan_consent=True))["ok"])
        self.op(p,"cancel");self.assertFalse(self.op(p,"begin",confirmed=True,plan_consent=True)["ok"])
        self.assertEqual(self.opened,[])
        self.server.siwc_account_ui=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
        with self.assertRaises(ValueError):native_claude_account_ui(Path(self.tmp.name))

    def test_cleanup_uncertain_blocks_other_slots_after_cancel_resume(self):
        from unittest.mock import patch
        p=self.start(1)
        # Fake the final controller cleanup failure; the synthetic save still
        # commits and must not be reported as undone. No real account involved.
        controller=self.bridge._controller
        original=EnrollmentController.close
        close_calls=[]
        def fail_selected(obj):
            if obj is controller and not close_calls:
                close_calls.append(1)
                raise RuntimeError("synthetic cleanup failure")
            return original(obj)
        with patch.object(EnrollmentController,"close",fail_selected):
            self.op(p,"finish",confirmed=True)
            worker=self.bridge._worker
            if worker:worker.join(3)
            self.assertTrue(self.store().metadata("claude",1).saved)
            status=self.op(p,"status")
            self.assertEqual(status["state"],"cleanup_unconfirmed")
            self.assertFalse(status["inference_enabled"])
            self.assertFalse(self.prepare(2)["ok"])
            cancelled=self.op(p,"cancel")
            self.assertEqual(cancelled["state"],"cleanup_unconfirmed")
            self.assertEqual(cancelled["local_record_receipt"]["outcome"],"saved_commit_confirmed")
            self.assertEqual(self.call({},path="/api/stop")["local_record_receipt"]["outcome"],"saved_commit_confirmed")
            self.call({},path="/api/resume")
            self.assertFalse(self.prepare(2)["ok"])
            self.assertFalse(self.store().metadata("claude",2).saved)
            self.assertEqual(len(close_calls),1)

