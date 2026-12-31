"""Actual authenticated local UI and protected store synthetic tests."""
import json,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from test_hover_provider_store import LocalFileCAS,SyntheticProtector
from hover_groq_account_ui import GroqAccountUIBridge,ProtectedGroqProfile,KEY_PAGE,MODEL,Refused
KEY="gsk_synthetic-only-key-1234567890"
class GroqTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
        self.path=p/"fake.bin";self.opened=[];self.dialogs=[];self.free=True;self.key=KEY
        def dialog(purpose,active,submit):
            self.dialogs.append(purpose);return submit(self.key,confirmed=True,free_review=self.free)
        self.bridge=GroqAccountUIBridge(self.store,lambda u:self.opened.append(u) is None,dialog,fixture_only=True)
        self.models=FakeModels();(p/"workspace").mkdir();self.app=LocalFirst(p/"workspace",models=self.models)
        self.server=LocalServer(0,self.app,siwc_account_ui=self.bridge);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        if self.bridge.worker:self.bridge.worker.join(3)
        self.assertEqual(self.models.calls,[])
    def store(self):return ProtectedGroqProfile(LocalFileCAS(self.path),SyntheticProtector())
    def call(self,d=None,path="/api/siwc-account-ui",auth=True):
        h={"Content-Type":"application/json","Origin":self.server.origin}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        with urlopen(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=5) as r:return json.loads(r.read())
    def prepare(self,purpose="save",model=MODEL):return self.call(dict(op="prepare",profile=1,model=model,purpose=purpose))
    def op(self,p,op,**kw):return self.call(dict(op=op,ticket=p["ticket"],**kw))
    def wait(self,p,state):
        for _ in range(100):
            r=self.op(p,"status")
            if r["state"]==state:return r
            if r["state"] in ("failed","refused","record_empty","already_saved","record_saved"):self.fail(str(r))
            time.sleep(.02)
        self.fail("timeout")
    def start(self,purpose="save",expected="browser_requested"):
        p=self.prepare(purpose);self.assertEqual(p["state"],"prepared");self.op(p,"begin",confirmed=True);self.wait(p,expected);return p
    def finish(self,p,state):
        self.op(p,"finish",confirmed=True);return self.wait(p,state)
    def test_save_inspect_remove_restart_and_no_secret(self):
        self.assertTrue(self.call(path="/api/provider-connections")["groq_account_ui"]["fixture_only"])
        p=self.start();self.assertEqual(self.opened,[KEY_PAGE]);self.assertEqual(self.dialogs,[])
        r=self.finish(p,"saved");self.assertNotIn(KEY,json.dumps(r));self.assertNotIn(KEY.encode(),self.path.read_bytes());self.assertEqual(self.store().status(),("saved",1))
        self.assertFalse(r["billing_verified"]);self.assertFalse(r["inference_enabled"]);self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        self.start("inspect","record_saved");self.assertEqual(self.dialogs,["save"])
        self.start("save","already_saved");self.assertEqual(self.opened,[KEY_PAGE])
        p=self.start("remove","remove_ready");self.finish(p,"removed");self.assertEqual(self.store().status(),("empty",2));self.start("inspect","record_empty")
    def test_explicit_free_review_and_renderer_key_refusal(self):
        self.assertFalse(self.prepare(model="qwen/qwen3.8-27b")["ok"])
        p=self.prepare();self.assertFalse(self.op(p,"begin",confirmed=False)["ok"]);self.assertEqual(self.opened,[])
        self.op(p,"begin",confirmed=True);self.wait(p,"browser_requested")
        self.assertFalse(self.op(p,"finish",confirmed=True,key=KEY)["ok"]);self.assertEqual(self.dialogs,[])
        self.free=False;self.finish(p,"failed");self.assertEqual(self.store().status(),("empty",0))
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403)
    def test_stale_revision_and_duplicate_protected_record(self):
        p=self.start();self.store().save(0,"gsk_synthetic-other-key-12345",True,True)
        self.finish(p,"failed");self.assertEqual(self.store().status(),("saved",1))
        with self.assertRaises(Refused):self.store().save(1,KEY,True,True)
        p=self.start("remove","remove_ready")
        self.store().remove(1,True);self.store().save(2,"gsk_synthetic-third-key-12345",True,True)
        self.finish(p,"failed");self.assertEqual(self.store().status(),("saved",3))
    def test_stop_late_native_submit_and_cancel(self):
        entered=threading.Event();release=threading.Event()
        def dialog(purpose,active,submit):
            entered.set();release.wait(3);self.assertFalse(submit(KEY,confirmed=True,free_review=True))
        self.bridge.dialog=dialog;p=self.start();self.op(p,"finish",confirmed=True)
        try:self.assertTrue(entered.wait(2));self.call({},path="/api/stop")
        finally:release.set();self.bridge.worker.join(3)
        self.assertEqual(self.store().status(),("empty",0));self.assertFalse(self.op(p,"status")["ok"])
    def test_scope_auth_and_default_refusal(self):
        with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",profile=1,model=MODEL,purpose="save"),auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.call(dict(op="prepare",profile=2,model=MODEL,purpose="save"))["ok"])
        p=self.prepare();self.op(p,"cancel");self.assertFalse(self.op(p,"begin",confirmed=True)["ok"]);self.assertEqual(self.opened,[])
        self.server.siwc_account_ui=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
