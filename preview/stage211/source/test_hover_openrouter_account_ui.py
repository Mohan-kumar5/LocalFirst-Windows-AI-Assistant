"""Actual localhost callback and authenticated UI, fake exchange & keys only."""
import json,tempfile,threading,time,unittest,http.client,hashlib,base64
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit,parse_qs,urlencode
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from test_hover_provider_store import LocalFileCAS,SyntheticProtector
from hover_openrouter_account_ui import OpenRouterAccountUIBridge,ProtectedRouterProfile,ExactRouterExchange,Refused,AUTH,HOST,PATH

MODEL="dummy/model:free"
KEY="sk-or-v1-synthetic-only-key-123456789"
CODE="dummy-code-1234567890"

class RouterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name);self.path=p/"fake.bin"
        self.urls=[];self.exchanges=[];self.bad=False
        def exchanger(code,verifier,active):
            self.exchanges.append((code,verifier));self.assertTrue(active())
            if self.bad:raise Refused()
            return KEY
        self.bridge=OpenRouterAccountUIBridge(self.store,lambda u:self.urls.append(u) is None,exchanger,fixture_only=True)
        self.models=FakeModels();(p/"workspace").mkdir();self.app=LocalFirst(p/"workspace",models=self.models)
        self.server=LocalServer(0,self.app,siwc_account_ui=self.bridge);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        if self.bridge.worker:self.bridge.worker.join(3)
        self.assertEqual(self.models.calls,[])
    def store(self):return ProtectedRouterProfile(LocalFileCAS(self.path),SyntheticProtector())
    def call(self,d=None,path="/api/siwc-account-ui",auth=True):
        h={"Content-Type":"application/json","Origin":self.server.origin}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        with urlopen(Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h),timeout=6) as r:return json.loads(r.read())
    def prepare(self,model=MODEL):return self.call(dict(op="prepare",profile=1,model=model))
    def op(self,p,op,**kw):return self.call(dict(op=op,ticket=p["ticket"],**kw))
    def wait(self,p,state):
        for _ in range(100):
            r=self.op(p,"status")
            if r["state"]==state:return r
            if r["state"] in ("failed","paused","already_saved","refused"):self.fail(str(r))
            time.sleep(.03)
        self.fail("timeout")
    def start(self):
        p=self.prepare();self.op(p,"begin",confirmed=True);self.wait(p,"browser_requested")
        return p
    def callback(self,state=None,extra=None):
        u=urlsplit(self.urls[-1]);q=parse_qs(u.query);self.assertEqual(u.scheme+"://"+u.netloc+u.path,AUTH)
        callback=urlsplit(q["callback_url"][0]);path=callback.path+"?"+urlencode({"state":state or q["state"][0],"code":CODE,**(extra or {})})
        conn=http.client.HTTPConnection("127.0.0.1",callback.port,timeout=3)
        try:
            conn.request("GET",path,headers={"Host":f"localhost:{callback.port}"})
            r=conn.getresponse();body=r.read();self.assertNotIn(CODE.encode(),body);return r.status
        finally:conn.close()
    def test_real_callback_pkce_protected_save_no_inference(self):
        view=self.call(path="/api/provider-connections");self.assertTrue(view["openrouter_account_ui"]["fixture_only"])
        p=self.prepare();self.assertEqual(self.urls,[]);self.assertFalse(self.op(p,"begin",confirmed=False)["ok"])
        self.op(p,"begin",confirmed=True);self.wait(p,"browser_requested")
        self.assertEqual(self.callback(state="wrong"),400);self.assertEqual(self.callback(extra={"unexpected":"x"}),400)
        self.assertEqual(self.callback(),200);self.wait(p,"callback_ready")
        self.assertEqual(self.exchanges,[]);self.assertFalse(self.op(p,"finish",confirmed=True,code=CODE)["ok"])
        self.op(p,"finish",confirmed=True);r=self.wait(p,"saved")
        code,verifier=self.exchanges[0];q=parse_qs(urlsplit(self.urls[0]).query)
        self.assertEqual(code,CODE);self.assertEqual(q["code_challenge"][0],base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode())
        self.assertNotIn(verifier,self.urls[0]);self.assertNotIn(KEY,json.dumps(r));self.assertNotIn(CODE,json.dumps(r))
        self.assertEqual(self.store().status(),("saved",MODEL,2));self.assertNotIn(KEY.encode(),self.path.read_bytes())
        self.assertFalse(r["billing_verified"]);self.assertFalse(r["inference_enabled"]);self.assertFalse(self.op(p,"finish",confirmed=True)["ok"])
        p=self.prepare();self.op(p,"begin",confirmed=True);self.wait(p,"already_saved");self.assertEqual(len(self.urls),1)
    def test_uncertain_exchange_persists_pending_refuses_repeat(self):
        self.bad=True;p=self.start();self.callback();self.wait(p,"callback_ready");self.op(p,"finish",confirmed=True);self.wait(p,"failed")
        self.assertEqual(self.store().status(),("pending",MODEL,1));self.assertEqual(len(self.exchanges),1)
        p=self.prepare();self.op(p,"begin",confirmed=True);self.wait(p,"paused")
        self.assertEqual(len(self.urls),1);self.assertEqual(len(self.exchanges),1)
    def test_stop_and_candidate_scope(self):
        for model in ("openrouter/free","dummy/model","dummy/model:paid","https://dummy/model:free"):
            self.assertFalse(self.prepare(model)["ok"])
        with self.assertRaises(HTTPError) as e:self.call(dict(op="prepare",profile=1,model=MODEL),auth=False)
        self.assertEqual(e.exception.code,403)
        self.assertFalse(self.call(dict(op="prepare",profile=2,model=MODEL))["ok"])
        with self.assertRaises(HTTPError) as e:self.call({"prompt":"dummy"},path="/api/chat")
        self.assertEqual(e.exception.code,403)
        p=self.start();self.callback();self.wait(p,"callback_ready");self.call({},path="/api/stop")
        self.assertFalse(self.op(p,"finish",confirmed=True)["ok"]);self.assertEqual(self.exchanges,[]);self.assertEqual(self.store().status()[0],"empty")
    def test_cancel_after_reservation_discards_late_key(self):
        entered=threading.Event();release=threading.Event()
        def exchange(code,verifier,active):entered.set();release.wait(3);return KEY
        self.bridge.exchange=exchange;p=self.start();self.callback();self.wait(p,"callback_ready");self.op(p,"finish",confirmed=True)
        try:self.assertTrue(entered.wait(2));self.op(p,"cancel")
        finally:release.set();self.bridge.worker.join(3)
        self.assertEqual(self.store().status()[0],"pending")
    def test_exact_https_redirect_no_follow(self):
        class Peer:
            def settimeout(self,t):pass
        class Resp:
            status=302
            def close(self):pass
        calls=[]
        class Conn:
            sock=Peer()
            def connect(self):pass
            def request(self,method,path,**kw):calls.append((method,path))
            def getresponse(self):return Resp()
            def close(self):pass
        def factory(host,port,**kw):self.assertEqual((host,port),(HOST,443));self.assertTrue(kw["context"].check_hostname);return Conn()
        with self.assertRaises(Refused):ExactRouterExchange(factory)(CODE,"a"*43,lambda:True)
        self.assertEqual(calls,[("POST",PATH)])
    def test_exact_https_bounded_result_and_malformed_refusal(self):
        from email.message import Message
        import io
        for body,status,length,ok in (
            (json.dumps({"key":KEY}).encode(),201,None,True),
            (json.dumps({"key":KEY}).encode(),200,999,False),
            (b'{"key":"fake","key":"duplicate"}',200,None,False),
            (b"x"*16385,200,None,False),
            (b'{"key":"invalid"}',200,None,False)):
            with self.subTest(status=status,length=length,ok=ok):
                calls=[]
                class Peer:
                    def settimeout(self,t):pass
                class Resp:
                    headers=Message()
                    def __init__(self):self.status=status;self.buf=io.BytesIO(body);self.closed=False
                    def isclosed(self):return self.closed
                    def read1(self,n):
                        b=self.buf.read(n)
                        if self.buf.tell()==len(body):self.closed=True
                        return b
                    def close(self):self.closed=True
                class Conn:
                    sock=Peer()
                    def connect(self):pass
                    def request(self,method,path,**kw):calls.append((method,path,json.loads(kw["body"])))
                    def getresponse(self):
                        r=Resp();r.headers["Content-Type"]="application/json";r.headers["Content-Length"]=str(len(body) if length is None else length);return r
                    def close(self):pass
                transport=ExactRouterExchange(lambda *a,**k:Conn())
                if ok:self.assertEqual(transport(CODE,"a"*43,lambda:True),KEY)
                else:
                    with self.assertRaises(Refused):transport(CODE,"a"*43,lambda:True)
                self.assertEqual(calls,[("POST",PATH,{"code":CODE,"code_verifier":"a"*43,"code_challenge_method":"S256"})])
