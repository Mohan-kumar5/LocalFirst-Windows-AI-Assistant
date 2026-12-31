"""Actual local subprocess pipes & authenticated HTTP, fake provider only."""
import hashlib,json,os,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_acp_discovery import ACPDiscoveryBridge,ACPError,PipeRPC,native_launch_plan
from test_core import FakeModels

# Exact trusted test program. No provider/network, workspace reads/writes or prompts.
PEER=r'''
import json,sys,time
mode=sys.argv[1]; authenticated=mode in ("cached","grouped")
def send(m):
 print(json.dumps({"jsonrpc":"2.0",**m}),flush=True)
def option(current):
 values=[{"value":"synthetic-one","name":"Dummy one"},{"value":"synthetic-two","name":"Dummy two"}]
 if mode=="grouped":values=[{"group":"first","name":"First","options":values[:1]},{"group":"second","name":"Second","options":values[1:]}]
 return {"configOptions":[{"id":"mode","type":"select","currentValue":"default","options":[{"value":"default","name":"Ask"}]},
 {"id":"model","category":"model","type":"select","currentValue":current,"options":values}]}
for line in sys.stdin:
 m=json.loads(line);i=m.get("id");op=m.get("method");p=m.get("params")
 if op=="initialize":
  assert p["protocolVersion"]==1 and p["clientCapabilities"]=={}
  if mode=="timeout":time.sleep(20);break
  if mode=="oversize":sys.stdout.write("x"*17000+"\n");sys.stdout.flush();break
  if mode=="malformed":print('{"jsonrpc":"2.0","id":0,"id":0}',flush=True);break
  auth=[{"id":"oauth-personal","name":"Continue with Google","type":"terminal" if mode=="terminal" else "agent"}]
  send({"id":i,"result":{"protocolVersion":2 if mode=="wrong_version" else 1,"agentCapabilities":{},"agentInfo":{"title":"Antigravity ACP Server","version":"1.2.3"},"authMethods":auth}})
 elif op=="session/new":
  assert set(p)=={"cwd","mcpServers"} and p["mcpServers"]==[] and p["cwd"].endswith("hover-acp-empty")
  if mode=="callback":
   send({"id":999,"method":"session/request_permission","params":{"description":"safe"}})
   ans=json.loads(sys.stdin.readline())
   assert ans["result"]["outcome"]["outcome"]=="cancelled";break
  if not authenticated:
   send({"id":i,"error":{"code":-32000,"message":"synthetic authentication required"}});continue
  opts=option("synthetic-one")
  if mode=="duplicate":opts["configOptions"][1]["options"].append({"value":"synthetic-one"})
  if mode=="wrong_id":i+=1
  send({"id":i,"result":{"sessionId":"synthetic-session",**opts}})
 elif op=="authenticate":
  assert p=={"methodId":"oauth-personal"}
  authenticated=True;send({"id":i,"result":{}})
 elif op=="session/set_config_option":
  assert p=={"sessionId":"synthetic-session","configId":"model","value":"synthetic-two"}
  send({"id":i,"result":option("synthetic-one" if mode=="wrong_select" else "synthetic-two")})
 else:raise AssertionError("Unexpected command")
'''

class ACPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.cwd=self.root/"hover-acp-empty";self.cwd.mkdir()
        workspace=self.root/"workspace";workspace.mkdir();self.models=FakeModels();self.app=LocalFirst(workspace,models=self.models)
        self.mode="auth";self.processes=[];self.sent=[]
        def factory():
            env={"SystemRoot":os.environ["SystemRoot"]} if sys.platform=="win32" and "SystemRoot" in os.environ else {}
            p=subprocess.Popen([sys.executable,"-I","-B","-u","-c",PEER,self.mode],cwd=self.cwd,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,shell=False)
            self.processes.append(p);rpc=PipeRPC(p);send=rpc.send
            def capture(raw):self.sent.append(json.loads(raw));return send(raw)
            rpc.send=capture
            return rpc,self.cwd
        self.bridge=ACPDiscoveryBridge(factory)
        self.server=LocalServer(0,self.app,acp_discovery=self.bridge)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        if self.bridge._worker:self.bridge._worker.join(5)
        self.assertEqual(self.models.calls,[])
        for p in self.processes:self.assertIsNotNone(p.poll())
    def call(self,d=None,path="/api/acp-discovery",auth=True):
        h={"Content-Type":"application/json","Origin":self.server.origin}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        with urlopen(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=6) as r:return json.loads(r.read())
    def prepare(self):return self.call({"op":"prepare","profile":1})
    def op(self,p,op,**kwargs):return self.call(dict(op=op,ticket=p["ticket"],**kwargs))
    def wait(self,p,state):
        end=time.monotonic()+6
        while time.monotonic()<end:
            r=self.op(p,"status")
            if r["state"]==state:return r
            if r["state"] in ("failed","refused"):self.fail(str(r))
            time.sleep(.03)
        self.fail("state not reached: "+state)
    def start(self,desired):
        p=self.prepare();self.op(p,"begin",confirmed=True);return p,self.wait(p,desired)
    def test_actual_pipes_explicit_oauth_and_reported_model_selection(self):
        v=self.call(path="/api/provider-connections")
        self.assertEqual(v["acp_discovery"],{"fixture_only":True,"live_enabled":False,"profile":1});self.assertFalse(v["authorization_enabled"])
        p=self.prepare();self.assertEqual(self.processes,[])
        self.assertFalse(self.op(p,"begin",confirmed=False)["ok"]);self.assertEqual(self.processes,[])
        self.op(p,"begin",confirmed=True);self.wait(p,"auth_required")
        self.assertEqual([m["method"] for m in self.sent],["initialize","session/new"])
        self.assertFalse(self.op(p,"authenticate",confirmed=True,token="invented")["ok"])
        self.assertFalse(self.op(p,"authenticate",confirmed=False)["ok"])
        self.op(p,"authenticate",confirmed=True);v=self.wait(p,"catalog_ready")
        self.assertEqual(v["models"],["synthetic-one","synthetic-two"]);self.assertFalse(v["live_enabled"]);self.assertFalse(v["inference_enabled"])
        self.assertFalse(self.op(p,"select",confirmed=True,model="unlisted")["ok"])
        self.op(p,"select",confirmed=True,model="synthetic-two");v=self.wait(p,"model_selected")
        self.assertEqual(v["current"],"synthetic-two");self.assertFalse(v["independent_profiles_verified"])
        self.assertNotIn("synthetic-session",json.dumps(v))
        self.assertEqual([m["method"] for m in self.sent],["initialize","session/new","authenticate","session/new","session/set_config_option"])
        self.op(p,"cancel");self.assertIsNotNone(self.processes[0].poll());self.assertFalse(self.op(p,"status")["ok"])
    def test_cached_session_no_automatic_auth(self):
        self.mode="cached";p,v=self.start("catalog_ready");self.assertEqual(v["current"],"synthetic-one")
        self.assertFalse(self.op(p,"authenticate",confirmed=True)["ok"])
        self.assertEqual([m["method"] for m in self.sent],["initialize","session/new"])
    def test_grouped_official_catalog_shape_and_selection(self):
        self.mode="grouped";p,v=self.start("catalog_ready")
        self.assertEqual(v["models"],["synthetic-one","synthetic-two"])
        self.op(p,"select",confirmed=True,model="synthetic-two")
        self.assertEqual(self.wait(p,"model_selected")["current"],"synthetic-two")
    def test_catalog_group_mixed_nested_duplicate_rejected(self):
        from hover_acp_discovery import Discovery
        v={"value":"synthetic-one"}
        g={"group":"g","name":"Group","options":[v]}
        for items in ([g,v],[dict(g,options=[g])],[g,dict(g,group="h")],[g,g]):
            with self.subTest(items=items),self.assertRaises(ACPError):
                Discovery._catalog({"configOptions":[{"id":"model","type":"select","currentValue":"synthetic-one","options":items}]})
    def test_malformed_wrong_version_terminal_and_permission_refusal(self):
        for mode in ("malformed","oversize","wrong_version","terminal","callback"):
            with self.subTest(mode=mode):
                self.mode=mode;self.sent.clear();p,_=self.start("failed")
                if self.bridge._worker:self.bridge._worker.join(3)
                self.assertIsNotNone(self.processes[-1].poll())
                self.assertFalse(any(m.get("method")=="authenticate" for m in self.sent))
                if mode=="callback":
                    self.assertEqual(self.sent[-1]["result"]["outcome"]["outcome"],"cancelled")
                self.op(p,"cancel")
    def test_cancel_timeout_and_stale_selection(self):
        self.mode="timeout";p=self.prepare();self.op(p,"begin",confirmed=True)
        end=time.monotonic()+2
        while not self.processes and time.monotonic()<end:time.sleep(.01)
        self.call({},path="/api/stop")
        if self.bridge._worker:self.bridge._worker.join(5)
        self.assertFalse(self.op(p,"status")["ok"])
        self.call({},path="/api/resume")
        self.mode="timeout";p,_=self.start("failed");self.bridge._worker.join(3);self.assertIsNotNone(self.processes[-1].poll())
        self.op(p,"cancel")
        self.mode="wrong_select";p,_=self.start("auth_required");self.op(p,"authenticate",confirmed=True);self.wait(p,"catalog_ready")
        self.op(p,"select",confirmed=True,model="synthetic-two");self.wait(p,"failed")
    def test_auth_scope_and_native_launch_gate(self):
        with self.assertRaises(HTTPError) as e:self.call({"op":"prepare","profile":1},auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.call({"op":"prepare","profile":2})["ok"])
        self.assertFalse(self.call({"op":"prepare","profile":1,"cwd":"outside"})["ok"])
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403)
        self.assertEqual(self.processes,[])
        exe=self.root/"agy.exe";exe.write_bytes(b"synthetic file only")
        digest=hashlib.sha256(exe.read_bytes()).hexdigest()
        plan=native_launch_plan(exe,self.cwd,expected_sha256=digest,expected_version="1.2.3")
        self.assertEqual(plan.version_probe,(str(exe),"--version"))
        self.assertEqual(plan.argv,(str(exe),"acp","--sandbox","--process-per-session","--disable-telemetry"))
        with self.assertRaises(ACPError):plan.launch()
        for kwargs in (dict(expected_sha256="0"*64,expected_version="1.2.3"),dict(expected_sha256=digest,expected_version="anything")):
            with self.assertRaises(ACPError):native_launch_plan(exe,self.cwd,**kwargs)
        (self.cwd/"not-empty").write_text("synthetic")
        with self.assertRaises(ACPError):native_launch_plan(exe,self.cwd,expected_sha256=digest,expected_version="1.2.3")
        with self.assertRaises(ACPError):ACPDiscoveryBridge(lambda:None,fixture_only=False)
        self.server.acp_discovery=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
