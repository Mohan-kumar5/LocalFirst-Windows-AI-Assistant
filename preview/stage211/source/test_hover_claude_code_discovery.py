"""Actual authenticated local app and fixed owned dummy process; no Claude binary."""
import hashlib,json,os,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from hover_claude_code_discovery import ClaudeCodeStatusBridge,native_plan,Refused
PEER=r'''
import os,sys,json,time
op,config,mode=sys.argv[1:]
assert os.environ["CLAUDE_CONFIG_DIR"]==config
if mode=="timeout":time.sleep(20);sys.exit(1)
if op=="login":print("synthetic command only");sys.exit(0 if mode!="fail" else 1)
assert op=="inspect"
if mode=="malformed":print('{"authMethod":"none","authMethod":"claude.ai"}');sys.exit(0)
if mode=="oversize":print("x"*17000);sys.exit(0)
if mode=="none":print(json.dumps({"authMethod":"none","configDirectory":config,"loggedIn":False}));sys.exit(1)
d={"authMethod":"claude.ai","configDirectory":config,"loggedIn":True,"email":"dummy@example.invalid","private":"synthetic-only-not-a-token"}
if mode=="wrongdir":d["configDirectory"]+="-wrong"
if mode=="nomail":del d["email"]
if mode=="keyless":d["authMethod"]="oauth_token"
if mode=="wrongexit":d["loggedIn"]=False
print(json.dumps(d))
'''
class ClaudeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"hover-claude-isolated-fixture";self.root.mkdir();(self.root/"empty-workspace").mkdir()
        for i in range(1,6):(self.root/f"profile-{i}").mkdir()
        self.processes=[];self.calls=[];self.mode="normal"
        def factory(op,config,cwd):
            self.calls.append((op,config,cwd))
            env={"CLAUDE_CONFIG_DIR":str(config)}
            if sys.platform=="win32" and "SystemRoot" in os.environ:env["SystemRoot"]=os.environ["SystemRoot"]
            p=subprocess.Popen([sys.executable,"-I","-B","-u","-c",PEER,op,str(config),self.mode],cwd=cwd,env=env,
                               stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,shell=False)
            self.processes.append(p);return p
        self.bridge=ClaudeCodeStatusBridge(self.root,factory)
        self.models=FakeModels();w=self.root/"workspace";w.mkdir();self.app=LocalFirst(w,models=self.models)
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
    def prepare(self,slot=1):return self.call(dict(op="prepare",slot=slot))
    def op(self,p,op,**kw):return self.call(dict(op=op,ticket=p["ticket"],slot=p["slot"],**kw))
    def wait(self,p,state):
        for _ in range(250):
            r=self.op(p,"status")
            if r["state"]==state:return r
            if r["state"] in ("failed","refused","ambiguous","duplicate_or_ambiguous","not_signed_in"):self.fail(str(r))
            time.sleep(.03)
        self.fail("timeout")
    def inspect(self,slot,state):
        p=self.prepare(slot);self.op(p,"inspect",confirmed=True,terms_reviewed=True);return p,self.wait(p,state)
    def test_explicit_login_status_duplicate_redaction_and_five_slots(self):
        self.assertTrue(self.call(path="/api/provider-connections")["claude_code_review"]["fixture_only"])
        p=self.prepare(1);self.assertFalse(self.op(p,"login",confirmed=True,terms_reviewed=False)["ok"]);self.assertEqual(self.calls,[])
        self.op(p,"login",confirmed=True,terms_reviewed=True);r=self.wait(p,"login_command_returned");self.assertFalse(r["connected"])
        self.op(p,"inspect",confirmed=True,terms_reviewed=True);r=self.wait(p,"reported")
        for secret in ("dummy@example.invalid","synthetic-only-not-a-token","profile-1",str(self.root)):
            self.assertNotIn(secret,json.dumps(r))
        self.assertFalse(r["identity_verified"]);self.assertFalse(r["inference_enabled"])
        self.assertFalse(self.op(p,"inspect",confirmed=True,terms_reviewed=True)["ok"])
        for slot in range(2,6):
            p,r=self.inspect(slot,"duplicate_or_ambiguous");self.assertFalse(r["connected"])
        self.assertEqual([x[1].name for x in self.calls],["profile-1","profile-1","profile-2","profile-3","profile-4","profile-5"])
    def test_malformed_status_unknown_method_and_missing_identity(self):
        for mode,state in (("malformed","failed"),("oversize","failed"),("wrongdir","failed"),("wrongexit","failed"),("keyless","ambiguous"),("nomail","ambiguous"),("none","not_signed_in")):
            with self.subTest(mode=mode):
                self.mode=mode;p,r=self.inspect(2,state);self.assertFalse(r["connected"]);self.bridge.worker.join(2);self.op(p,"cancel")
    def test_stop_timeout_and_wrong_slot(self):
        self.mode="timeout";p=self.prepare(5)
        self.assertFalse(self.call(dict(op="inspect",ticket=p["ticket"],slot=4,confirmed=True,terms_reviewed=True))["ok"])
        self.op(p,"inspect",confirmed=True,terms_reviewed=True)
        for _ in range(50):
            if self.processes:break
            time.sleep(.01)
        self.call({},path="/api/stop");self.bridge.worker.join(6);self.assertFalse(self.op(p,"status")["ok"])
        self.assertTrue(all(x.poll() is not None for x in self.processes))
        self.call({},path="/api/resume");p,r=self.inspect(3,"failed");self.bridge.worker.join(6);self.assertTrue(all(x.poll() is not None for x in self.processes))
    def test_native_plan_and_no_real_route(self):
        f=self.root/"claude.exe";f.write_bytes(b"synthetic file only");h=hashlib.sha256(f.read_bytes()).hexdigest()
        plan=native_plan(f,self.root,5,expected_sha256=h,expected_version="2.1.318")
        self.assertEqual(plan.login_argv,(str(f),"auth","login"));self.assertEqual(plan.status_argv,(str(f),"auth","status"))
        self.assertEqual(plan.environment_delta,{"CLAUDE_CONFIG_DIR":str(self.root/"profile-5")})
        with self.assertRaises(Refused):plan.launch()
        for v in ("2.1.267","bad"):
            with self.assertRaises(Refused):native_plan(f,self.root,1,expected_sha256=h,expected_version=v)
        with self.assertRaises(Refused):native_plan(f,self.root,1,expected_sha256="0"*64,expected_version="2.1.318")
        with self.assertRaises(Refused):ClaudeCodeStatusBridge(self.root,lambda:None,fixture_only=False)
        with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",slot=1),auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.prepare(6)["ok"])
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403);self.assertEqual(self.calls,[])
        self.server.siwc_account_ui=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
