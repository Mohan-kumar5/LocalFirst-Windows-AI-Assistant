"""Actual authenticated local app and owned fixed Python dummy process."""
import hashlib,json,os,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from hover_copilot_account_review import CopilotAccountReview,native_plan,Refused
PEER=r'''
import json,sys,time
op,mode=sys.argv[1:]
if mode=="timeout":time.sleep(20);sys.exit(1)
if op=="login":print("synthetic login only");sys.exit(1 if mode=="fail" else 0)
if op=="inventory":
 row=lambda n:{"accountId":"dummy-id-"+str(n),"host":"https://github.com","kind":"gitHub","login":"dummy-user-"+str(n),"supportsInference":True,"health":"available","statusMessage":"synthetic-only-private-hint"}
 a,b=row(1),row(2)
 active=dict(b);rows=[a,b]
 if mode=="other":active=dict(a)
 if mode=="none-active":active=None
 if mode=="missing-bound":rows=[a]
 if mode=="duplicate":rows.append(dict(b))
 if mode=="unavailable":b["health"]="warning"
 if mode=="identity-only":b["supportsInference"]=False
 if mode=="ambient":active["authSource"]="GITHUB_TOKEN"
 if mode=="wrong-host":active["host"]="https://other.example"
 if mode=="wrong-login":active["login"]="another-dummy-user"
 if mode=="extra":b["token"]="synthetic-only"
 if mode=="wrong-kind":b["kind"]="microsoft365Copilot"
 if mode=="oversize":print("x"*17000);sys.exit(0)
 print(json.dumps({"accounts":rows,"active":active}));sys.exit(0)
assert op=="inspect"
if mode=="malformed":print('{"isAuthenticated":true,"isAuthenticated":false}');sys.exit(0)
if mode=="oversize":print("x"*17000);sys.exit(0)
d={"isAuthenticated":True,"authType":"user","host":"https://github.com","login":"dummy-user","statusMessage":"synthetic-secret-not-a-token"}
if mode=="none":d={"isAuthenticated":False}
if mode=="wrong-host":d["host"]="https://other.example"
if mode=="missing-login":del d["login"]
if mode=="invalid":d["isAuthenticated"]="true"
if mode in ("gh-cli","env","token","api-key","account"):d["authType"]=mode
print(json.dumps(d));sys.exit(1 if mode=="wrong-exit" else 0)
'''
class CopilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.cwd=self.root/"hover-copilot-empty";self.cwd.mkdir()
        self.mode="normal";self.calls=[];self.processes=[]
        def factory(op,cwd,profile):
            self.calls.append((op,cwd,profile))
            env={"SystemRoot":os.environ["SystemRoot"]} if sys.platform=="win32" and "SystemRoot" in os.environ else {}
            p=subprocess.Popen([sys.executable,"-I","-B","-u","-c",PEER,op,self.mode],cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,shell=False)
            self.processes.append(p);return p
        self.bridge=CopilotAccountReview(self.cwd,factory)
        w=self.root/"workspace";w.mkdir();self.models=FakeModels();self.app=LocalFirst(w,models=self.models)
        self.server=LocalServer(0,self.app,siwc_account_ui=self.bridge);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        if self.bridge.worker:self.bridge.worker.join(6)
        self.assertEqual(self.models.calls,[])
        for p in self.processes:self.assertIsNotNone(p.poll())
    def call(self,d=None,path="/api/siwc-account-ui",auth=True):
        h={"Content-Type":"application/json","Origin":self.server.origin}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        with urlopen(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=7) as r:return json.loads(r.read())
    def prepare(self,profile=1):return self.call(dict(op="prepare",profile=profile))
    def op(self,p,op,**kw):return self.call(dict(op=op,ticket=p["ticket"],profile=p["profile"],**kw))
    def wait(self,p,state):
        for _ in range(250):
            r=self.op(p,"status")
            if r["state"]==state:return r
            if r["state"] in ("failed","ambiguous","not_signed_in","refused","selected_reported","saved_not_selected","saved_unavailable"):self.fail(str(r))
            time.sleep(.03)
        self.fail("timeout")
    def inspect(self,state):
        p=self.prepare();self.op(p,"inspect",confirmed=True,plan_reviewed=True);return p,self.wait(p,state)
    def test_explicit_login_then_redacted_status_not_eligibility(self):
        self.assertTrue(self.call(path="/api/provider-connections")["copilot_account_review"]["fixture_only"])
        p=self.prepare();self.assertFalse(self.op(p,"login",confirmed=True,plan_reviewed=False)["ok"]);self.assertEqual(self.calls,[])
        self.op(p,"login",confirmed=True,plan_reviewed=True);r=self.wait(p,"login_command_returned");self.assertFalse(r["connected"])
        self.op(p,"inspect",confirmed=True,plan_reviewed=True);r=self.wait(p,"reported")
        for k in ("connected","identity_verified","entitlement_verified","billing_verified","inference_enabled"):self.assertFalse(r[k])
        for secret in ("dummy-user","synthetic-secret-not-a-token","https://github.com",str(self.cwd)):self.assertNotIn(secret,json.dumps(r))
        self.assertEqual(self.calls,[("login",self.cwd,1),("inspect",self.cwd,1)]);self.assertFalse(self.op(p,"inspect",confirmed=True,plan_reviewed=True)["ok"])
    def test_ambiguous_credential_sources_and_status_refusal(self):
        for mode,state in (("gh-cli","ambiguous"),("env","ambiguous"),("token","ambiguous"),("api-key","ambiguous"),("account","ambiguous"),("wrong-host","ambiguous"),("missing-login","ambiguous"),("invalid","failed"),("malformed","failed"),("oversize","failed"),("wrong-exit","failed"),("none","not_signed_in")):
            with self.subTest(mode=mode):
                self.mode=mode;p,r=self.inspect(state);self.assertFalse(r["connected"]);self.bridge.worker.join(2);self.op(p,"cancel")
    def test_exact_three_slot_ticket_binding_and_no_ambient_fallback(self):
        one=self.prepare(1);two=self.prepare(2)
        self.assertFalse(self.op(one,"status")["ok"])
        self.assertFalse(self.call(dict(op="inspect",ticket=two["ticket"],profile=3,confirmed=True,plan_reviewed=True))["ok"])
        self.assertFalse(self.call(dict(op="inspect",ticket=two["ticket"],confirmed=True,plan_reviewed=True))["ok"])
        self.assertEqual(self.calls,[])
        self.op(two,"inspect",confirmed=True,plan_reviewed=True);result=self.wait(two,"reported")
        self.assertEqual(result["profile"],2);self.assertFalse(result["connected"] or result["inference_enabled"])
        self.bridge.worker.join(2);three=self.prepare(3);self.assertEqual(three["profile"],3)
        self.assertFalse(self.op(two,"status")["ok"]);self.assertEqual(self.calls,[("inspect",self.cwd,2)])
        self.op(three,"cancel");print(json.dumps({"actual_authenticated_http":True,"exact_three_slots":True,"stale_and_cross_slot_ticket_refused":True,"dummy_only":True,"provider_requests":0}))
    def test_explicit_inventory_exact_selected_session_and_credential_free_receipt(self):
        self.bridge=CopilotAccountReview(self.cwd,self.bridge.factory,inventory_bindings={1:"dummy-id-1",2:"dummy-id-2"})
        self.server.siwc_account_ui=self.bridge
        results=[]
        for mode,state in (("normal","selected_reported"),("other","saved_not_selected"),("none-active","saved_not_selected"),("missing-bound","not_signed_in"),("duplicate","ambiguous"),("unavailable","saved_unavailable"),("identity-only","saved_unavailable"),("ambient","ambiguous"),("wrong-host","ambiguous"),("wrong-login","ambiguous"),("extra","failed"),("wrong-kind","saved_unavailable"),("oversize","failed")):
            with self.subTest(mode=mode):
                self.mode=mode;p=self.prepare(2)
                self.assertFalse(self.call(dict(op="inspect",ticket=p["ticket"],profile=1,confirmed=True,plan_reviewed=True))["ok"])
                self.op(p,"inspect",confirmed=True,plan_reviewed=True);r=self.wait(p,state)
                self.assertEqual(r["profile"],2)
                for k in ("connected","identity_verified","entitlement_verified","billing_verified","inference_enabled"):self.assertFalse(r[k])
                for secret in ("dummy-id-","dummy-user-","synthetic-only-private-hint","GITHUB_TOKEN","https://github.com"):self.assertNotIn(secret,json.dumps(r))
                self.bridge.worker.join(2);self.op(p,"cancel");results.append({"mode":mode,"state":state})
        before=len(self.calls);p=self.prepare(3);self.op(p,"inspect",confirmed=True,plan_reviewed=True);self.wait(p,"not_signed_in");self.bridge.worker.join(2)
        self.assertEqual(len(self.calls),before);self.assertTrue(all(op=="inventory" and profile==2 for op,_,profile in self.calls))
        self.assertFalse(self.op(p,"inspect",confirmed=True,plan_reviewed=True)["ok"]);self.op(p,"cancel")
        print(json.dumps({"actual_authenticated_http":True,"injected_owned_inventory_process":True,"outcomes":results,"unbound_no_process":True,"provider_requests":0}))
    def test_inventory_binding_construction_refuses_duplicate_and_unscoped(self):
        for bad in ({1:"id",2:"id"},{4:"id"},{True:"id"},{1:" bad"},{1:None}):
            with self.subTest(bad=bad),self.assertRaises(Refused):CopilotAccountReview(self.cwd,lambda *_:None,inventory_bindings=bad)
    def test_timeout_stop_and_stale(self):
        self.mode="timeout";p=self.prepare();self.op(p,"inspect",confirmed=True,plan_reviewed=True)
        for _ in range(50):
            if self.processes:break
            time.sleep(.01)
        self.call({},path="/api/stop");self.bridge.worker.join(6);self.assertFalse(self.op(p,"status")["ok"]);self.assertTrue(all(x.poll() is not None for x in self.processes))
        self.call({},path="/api/resume");p,r=self.inspect("failed");self.bridge.worker.join(6);self.assertTrue(all(x.poll() is not None for x in self.processes))
    def _delayed_cleanup(self, *, close_fails=False):
        entered=threading.Event();release=threading.Event()
        original=self.bridge.factory
        self.addCleanup(release.set)
        class DelayedPipe:
            def __init__(self,pipe):self.pipe=pipe
            def read(self,*args):return self.pipe.read(*args)
            def close(self):
                entered.set()
                if not release.wait(4):raise RuntimeError("synthetic close timeout")
                self.pipe.close()
                if close_fails:raise OSError("synthetic cleanup uncertain")
        def factory(*args):
            p=original(*args);p.stdout=DelayedPipe(p.stdout);return p
        self.bridge=CopilotAccountReview(self.cwd,factory,inventory_bindings={1:"dummy-id-1",2:"dummy-id-2"})
        self.server.siwc_account_ui=self.bridge
        return entered,release

    def test_terminal_account_receipt_waits_for_actual_owned_pipe_cleanup(self):
        entered,release=self._delayed_cleanup();p=self.prepare(2)
        self.op(p,"inspect",confirmed=True,plan_reviewed=True)
        try:
            self.assertTrue(entered.wait(3))
            r=self.op(p,"status")
            self.assertEqual(r["state"],"working")
            self.assertFalse(r["connected"])
            self.assertFalse(self.prepare(1)["ok"])
        finally:release.set()
        r=self.wait(p,"selected_reported");self.assertFalse(r["inference_enabled"])
        self.assertFalse(self.bridge.worker.is_alive())
        self.assertTrue(self.prepare(1)["ok"]);self.assertEqual(len(self.calls),1)

    def test_stop_during_owned_pipe_cleanup_drops_late_account_receipt(self):
        entered,release=self._delayed_cleanup();p=self.prepare(2)
        self.op(p,"inspect",confirmed=True,plan_reviewed=True)
        try:
            self.assertTrue(entered.wait(3))
            self.call({},path="/api/stop")
            self.call({},path="/api/resume")
            self.assertFalse(self.op(p,"status")["ok"])
            self.assertFalse(self.prepare(1)["ok"])
        finally:release.set()
        self.bridge.worker.join(2)
        self.assertFalse(self.op(p,"status")["ok"])
        self.assertTrue(self.prepare(1)["ok"])
        self.assertEqual(len(self.calls),1)

    def test_cleanup_exception_latches_no_next_account_operation(self):
        entered,release=self._delayed_cleanup(close_fails=True);p=self.prepare(2)
        self.op(p,"inspect",confirmed=True,plan_reviewed=True)
        try:self.assertTrue(entered.wait(3))
        finally:release.set()
        r=self.wait(p,"failed");self.assertFalse(r["connected"])
        self.bridge.worker.join(2)
        self.op(p,"cancel")
        self.assertFalse(self.prepare(1)["ok"])
        self.assertEqual(len(self.calls),1)

    def test_native_pinned_plan_no_arbitrary_cli_or_workspace(self):
        exe=self.root/"copilot.exe";exe.write_bytes(b"synthetic file only");h=hashlib.sha256(exe.read_bytes()).hexdigest()
        plan=native_plan(exe,self.cwd,expected_sha256=h,expected_cli_version="1.2.3",expected_sdk_version="2.3.4")
        self.assertEqual(plan.login_argv,(str(exe),"login"));self.assertEqual(plan.version_probe,(str(exe),"--version"))
        self.assertEqual(plan.sdk_options,{"cli_path":str(exe),"cwd":str(self.cwd),"use_logged_in_user":False});self.assertEqual(plan.status_operation,"getAuthStatus")
        with self.assertRaises(Refused):plan.launch()
        with self.assertRaises(Refused):native_plan(exe,self.cwd,expected_sha256="0"*64,expected_cli_version="1.2.3",expected_sdk_version="2.3.4")
        (self.cwd/"dummy.txt").write_text("synthetic")
        with self.assertRaises(Refused):native_plan(exe,self.cwd,expected_sha256=h,expected_cli_version="1.2.3",expected_sdk_version="2.3.4")
        p,r=self.inspect("failed");self.assertEqual(self.calls,[])
    def test_auth_scope_default_and_no_model_route(self):
        with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",profile=1),auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.call(dict(op="prepare",profile=4))["ok"]);self.assertFalse(self.call(dict(op="prepare",profile=1,path="other"))["ok"])
        p=self.prepare();self.assertFalse(self.op(p,"inspect",confirmed=True,plan_reviewed=True,token="dummy")["ok"]);self.assertEqual(self.calls,[])
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403)
        self.server.siwc_account_ui=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
        with self.assertRaises(Refused):CopilotAccountReview(self.cwd,lambda:None,fixture_only=False)
