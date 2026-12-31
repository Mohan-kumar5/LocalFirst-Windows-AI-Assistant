"""Actual authenticated selected existing-only status; dummy stores, no native or provider."""
import unittest,tempfile,threading,time,json
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import Mock,patch
from hover_claude_account_ui import ClaudeAccountUIBridge,ClaudeOnlyProfiles,inspect_existing_claude_store,MODEL
from hover_provider_store import ProtectedAPIProfiles,CONTEXT
from localfirst_siwc_vault import _encode
from test_hover_provider_store import LocalFileCAS,SyntheticProtector
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class ReadStore:
    def __init__(self,raw):self.raw=raw;self.lock=threading.Lock();self.calls=0
    @contextmanager
    def read_set_lease(self):
        if not self.lock.acquire(False):raise ValueError("busy")
        def read():self.calls+=1;return (self.raw.read(),)
        try:yield read
        finally:self.lock.release()

class ExistingClaudeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
        self.path=p/"dummy-existing.bin";self.raw=LocalFileCAS(self.path);self.protector=SyntheticProtector()
        self.reader=ReadStore(self.raw)
        self.backend=Mock(side_effect=AssertionError("No storage creation"))
        self.opener=Mock(side_effect=AssertionError("No external launch"))
        self.dialog=Mock(side_effect=AssertionError("No key entry"))
        self.inspect=Mock(side_effect=lambda slot,active:inspect_existing_claude_store(self.reader,self.protector,slot,active))
        self.bridge=ClaudeAccountUIBridge(self.backend,self.opener,self.dialog,fixture_only=True,existing_reader=self.inspect,existing_only=True)
        workspace=p/"workspace";workspace.mkdir();self.models=FakeModels()
        self.server=LocalServer(0,LocalFirst(workspace,models=self.models),siwc_account_ui=self.bridge)
        self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.t.join(2)
        if self.bridge._worker:self.bridge._worker.join(3)
        for check in (self.backend,self.opener,self.dialog):check.assert_not_called()
        self.assertEqual(self.models.calls,[])
    def call(self,d=None,path="/api/siwc-account-ui",auth=True,origin=True):
        h={"Content-Type":"application/json"}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        if origin:h["Origin"]=self.server.origin
        with build_opener(ProxyHandler({})).open(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=5) as r:return json.load(r)
    def prepare(self,slot=1,purpose="inspect"):
        return self.call(dict(op="prepare",provider="claude",slot=slot,model=MODEL,purpose=purpose))
    def op(self,p,op,**kw):return self.call(dict(op=op,slot=p["slot"],ticket=p["ticket"],**kw))
    def run_inspect(self,slot=1,target="record_saved"):
        p=self.prepare(slot);self.assertEqual(p["state"],"prepared")
        self.op(p,"begin",confirmed=True,plan_consent=True)
        end=time.monotonic()+4
        while time.monotonic()<end:
            r=self.op(p,"status")
            if r["state"]==target:
                self.bridge._worker.join(2);return r
            if r["state"] not in ("prepared","preparing"):self.fail(str(r))
            time.sleep(.02)
        self.fail("inspection timeout")
    def seed(self):
        s=ClaudeOnlyProfiles(self.raw,self.protector)
        for slot in (2,4):s.save_selected("claude",slot,MODEL,"synthetic-existing-key-"+str(slot),expected_revision=0,authorized=True)
        return self.path.read_bytes()
    def test_persistent_existing_slots_no_creation_or_activation(self):
        cap=self.call(path="/api/provider-connections")["claude_account_ui"]
        self.assertEqual(cap,{"fixture_only":True,"inspect_existing":True,"existing_only":True})
        self.assertFalse(self.path.exists());self.inspect.assert_not_called()
        self.run_inspect(target="failed");self.assertFalse(self.path.exists())
        before=self.seed()
        # Fresh isolated adapter reads the same dummy record without enrollment.
        self.bridge=ClaudeAccountUIBridge(self.backend,self.opener,self.dialog,fixture_only=True,existing_reader=self.inspect,existing_only=True)
        self.server.siwc_account_ui=self.bridge
        for slot in range(1,6):
            p=self.run_inspect(slot,"record_saved" if slot in (2,4) else "no_local_key")
            self.assertFalse(p["identity_verified"] or p["billing_verified"] or p["models_verified"] or p["inference_enabled"])
            self.assertIsNone(p["active_model"]);self.assertNotIn("synthetic-existing-key",json.dumps(p))
        self.assertEqual(self.path.read_bytes(),before)
        for purpose in ("save","remove"):self.assertFalse(self.prepare(2,purpose)["ok"])
        for route in ("/api/chat","/api/chat-stream","/api/native-composer-launch"):
            with self.assertRaises(HTTPError) as e:self.call({},route)
            self.assertEqual(e.exception.code,403)
        print(json.dumps({"actual_authenticated_existing_review":True,"five_slots":True,"dummy_present":[2,4],"no_creation":True,"read_only":True,"provider_requests":0}))
    def test_wrong_role_and_empty_and_changed_snapshot_fail_closed(self):
        before=self.seed()
        for value in (b"invalid", self.protector.protect(_encode({"version":1,"serial":0,"slots":{}}),CONTEXT)):
            self.path.write_bytes(value);self.run_inspect(2,"failed");self.assertEqual(self.path.read_bytes(),value)
        self.path.write_bytes(before)
        ProtectedAPIProfiles(self.raw,self.protector).save_selected("gemini",1,"gemini-helium","synthetic-other-provider",expected_revision=0,authorized=True)
        mixed=self.path.read_bytes();self.run_inspect(2,"failed");self.assertEqual(self.path.read_bytes(),mixed)
        self.path.write_bytes(before)
        with self.reader.lock:self.run_inspect(2,"failed")
        self.assertEqual(self.path.read_bytes(),before)
    def test_native_gate_pins_exact_root_without_creation_injected(self):
        from types import SimpleNamespace
        from hover_claude_account_ui import native_claude_account_ui
        before=self.seed()
        self.reader._pinned_root=(11,0,1)
        root=Path(self.tmp.name)/"hover-siwc-isolated-claude-demo"
        with patch("hover_claude_account_ui.sys",SimpleNamespace(platform="win32")),patch("hover_account_record_review._RootBoundReadStore",return_value=self.reader) as reader,patch("localfirst_dpapi_fixture._DPAPICandidate",return_value=self.protector):
            adapter=native_claude_account_ui(root,existing_only=True)
            self.assertEqual(adapter.purposes,("inspect",));reader.assert_not_called()
            self.assertTrue(adapter._existing_reader(2,lambda:True))
            self.assertFalse(adapter._existing_reader(1,lambda:True))
            self.assertEqual(reader.call_args_list[0].kwargs,{"role":"claude","root_identity":None})
            self.assertEqual(reader.call_args_list[1].kwargs,{"role":"claude","root_identity":(11,0,1)})
            self.assertEqual(reader.call_args_list[0].args,(str(root/"protected-claude-store"),"api-profiles.bin"))
        self.assertEqual(self.path.read_bytes(),before);self.assertFalse(root.exists())
    def test_stop_resume_and_wrong_ticket_never_return_late_status(self):
        before=self.seed()
        for auth,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",provider="claude",slot=2,model=MODEL,purpose="inspect"),auth=auth,origin=origin)
            self.assertEqual(e.exception.code,403)
        p=self.prepare(2)
        self.assertFalse(self.op(p,"begin",confirmed=True,plan_consent=False)["ok"]);self.inspect.assert_not_called()
        entered=threading.Event();release=threading.Event()
        def blocked(slot,active):
            entered.set();release.wait(3);return inspect_existing_claude_store(self.reader,self.protector,slot,active)
        self.inspect.side_effect=blocked
        self.op(p,"begin",confirmed=True,plan_consent=True)
        try:
            self.assertTrue(entered.wait(2));self.call({},path="/api/stop");self.call({},path="/api/resume")
        finally:release.set();self.bridge._worker.join(3)
        self.assertFalse(self.op(p,"status")["ok"]);self.assertEqual(self.path.read_bytes(),before)
        self.inspect.side_effect=lambda slot,active:inspect_existing_claude_store(self.reader,self.protector,slot,active)
        self.run_inspect(2)

if __name__=="__main__":unittest.main()
