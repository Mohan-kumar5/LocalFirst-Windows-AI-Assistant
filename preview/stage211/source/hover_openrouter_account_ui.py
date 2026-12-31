"""One-profile OpenRouter PKCE candidate. No model dispatch or paid fallback."""
import base64,hashlib,http.client,ssl,socket,threading,time,secrets,re,sys
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qsl
from localfirst_siwc_callback import _Server,_Handler
from localfirst_siwc_response import read_bounded_response
from localfirst_siwc_vault import _json,_encode

AUTH="https://openrouter.ai/auth"
HOST="openrouter.ai"
PATH="/api/v1/auth/keys"
CONTEXT=b"Hover|OpenRouter|isolated-single-profile|v1"
MODEL=re.compile(r"[a-z0-9][a-z0-9._-]{0,63}/[a-z0-9][a-z0-9._-]{0,95}:free\Z")
SAFE=re.compile(r"[A-Za-z0-9._~-]{16,1024}\Z")

class Refused(ValueError):pass
def fail():raise Refused("OpenRouter connection unavailable or uncertain.") from None
def valid_key(k):return type(k) is str and re.fullmatch(r"sk-or-v1-[A-Za-z0-9_-]{16,512}",k) is not None
def valid_model(m):return type(m) is str and MODEL.fullmatch(m) is not None

class ProtectedRouterProfile:
    def __init__(self,store,protector):self.store=store;self.protector=protector;self.lock=threading.RLock()
    def _read(self):
        raw=self.store.read()
        if raw is None:return None,{"version":1,"revision":0,"state":"empty"}
        if type(raw) is not bytes or not 0<len(raw)<=32768:fail()
        d=_json(self.protector.unprotect(raw,CONTEXT),8192)
        if type(d.get("version")) is not int or d["version"]!=1 or type(d.get("revision")) is not int or not 1<=d["revision"]<2**53:fail()
        state=d.get("state")
        fields={"version","revision","state"}
        if state in ("pending","saved"):
            fields.add("model")
            if not valid_model(d.get("model")):fail()
        if state=="saved":
            fields.add("key")
            if not valid_key(d.get("key")):fail()
        if state not in ("empty","pending","saved") or set(d)!=fields:fail()
        return raw,d
    def status(self):
        with self.lock:
            _,d=self._read();return d["state"],d.get("model"),d["revision"]
    def _commit(self,raw,d):
        data=_encode(d);sealed=self.protector.protect(data,CONTEXT)
        if type(sealed) is not bytes or sealed==data or self.protector.unprotect(sealed,CONTEXT)!=data:fail()
        if self.store.compare_exchange(raw,sealed) is not True:fail()
        new,v=self._read()
        if new!=sealed or v!=d:fail()
    def reserve(self,model,revision):
        with self.lock:
            raw,d=self._read()
            if d["state"]!="empty" or d["revision"]!=revision or not valid_model(model):fail()
            n={"version":1,"revision":revision+1,"state":"pending","model":model};self._commit(raw,n);return n["revision"]
    def save(self,model,revision,key):
        with self.lock:
            raw,d=self._read()
            if d!={"version":1,"revision":revision,"state":"pending","model":model} or not valid_key(key):fail()
            self._commit(raw,{**d,"revision":revision+1,"state":"saved","key":key})
    # Pending requires explicit provider review/recovery implemented in future.
    # No reset, retry, replacement or inference here.

class CallbackHandler(_Handler):
    def do_GET(self):
        owner=self.server.owner
        if (self.client_address[0]!="127.0.0.1" or self.headers.get_all("Host")!=[f"localhost:{self.server.server_port}"]
            or self.headers.get_all("Content-Length") not in (None,["0"]) or self.headers.get("Transfer-Encoding") is not None
            or not isinstance(self.path,str) or len(self.path)>4096):self._reply(400);return
        self._reply(owner.accept(self.path))

class RouterCallback:
    def __init__(self,timeout=180):
        self.lock=threading.RLock();self.done=threading.Event();self._deadline=time.monotonic()+timeout
        self.state=secrets.token_urlsafe(32);self.verifier=secrets.token_urlsafe(48);self.code=None
        self._server=_Server(("127.0.0.1",0),CallbackHandler);self._server.owner=self
        self.callback=f"http://localhost:{self._server.server_port}/auth/callback"
        challenge=base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        self.url=AUTH+"?"+urlencode({"callback_url":self.callback,"state":self.state,"code_challenge":challenge,"code_challenge_method":"S256","key_label":"Hover isolated","expiration":"1-day"})
        self.thread=threading.Thread(target=self._serve,daemon=True);self.thread.start()
    def _serve(self):
        try:
            while not self.done.is_set() and time.monotonic()<self._deadline:self._server.handle_request()
        finally:self._server.server_close();self.done.set()
    def accept(self,path):
        with self.lock:
            if self.done.is_set() or time.monotonic()>=self._deadline:return 400
            try:
                u=urlsplit(path)
                if u.path!="/auth/callback" or u.scheme or u.netloc or u.fragment:return 400
                items=parse_qsl(u.query,strict_parsing=True,keep_blank_values=True,max_num_fields=3)
                d=dict(items)
                if len(items)!=2 or set(d)!={"state","code"} or not secrets.compare_digest(d["state"],self.state) or not SAFE.fullmatch(d["code"]):return 400
                self.code=d["code"];self.done.set();return 200
            except (ValueError,TypeError):return 400
    def status(self):
        with self.lock:return "callback_ready" if self.code and time.monotonic()<self._deadline else "expired" if self.done.is_set() else "browser_requested"
    def take(self):
        with self.lock:
            if self.status()!="callback_ready":fail()
            x=(self.code,self.verifier);self.code=None;self.verifier=None;return x
    def close(self):
        with self.lock:self.done.set();self.code=None;self.verifier=None
        self.thread.join(.3)
        if self.thread.is_alive():self._server.interrupt_peer();self.thread.join(3)

class ExactRouterExchange:
    def __init__(self,factory=http.client.HTTPSConnection):self.factory=factory
    def __call__(self,code,verifier,active):
        if not SAFE.fullmatch(code) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",verifier):fail()
        deadline=time.monotonic()+10;conn=peer=response=timer=None
        def remaining():
            t=deadline-time.monotonic()
            if t<=0 or not active():fail()
            return t
        def interrupt():
            try:
                s=peer or conn.sock
                if s:s.shutdown(socket.SHUT_RDWR)
            except (OSError,AttributeError):pass
        try:
            context=ssl.create_default_context()
            if context.verify_mode!=ssl.CERT_REQUIRED or not context.check_hostname:fail()
            conn=self.factory(HOST,443,timeout=remaining(),context=context)
            timer=threading.Timer(remaining(),interrupt);timer.daemon=True;timer.start()
            conn.connect();peer=conn.sock
            if peer is None:fail()
            conn.auto_open=0;peer.settimeout(remaining())
            conn.request("POST",PATH,body=_encode({"code":code,"code_verifier":verifier,"code_challenge_method":"S256"}),headers={"Content-Type":"application/json","Accept":"application/json","Accept-Encoding":"identity","Connection":"close"})
            peer.settimeout(remaining());response=conn.getresponse();remaining()
            if response.status not in (200,201):fail()
            h=response.headers;length=h.get_all("Content-Length") or [];transfer=h.get_all("Transfer-Encoding") or []
            if (transfer and (transfer!=["chunked"] or length)) or (length and (len(length)!=1 or not re.fullmatch(r"[0-9]{1,5}",length[0]) or int(length[0])>16384)):fail()
            if (h.get_all("Content-Encoding") or []) not in ([],["identity"]):fail()
            types=h.get_all("Content-Type") or []
            if len(types)!=1 or types[0].split(";")[0].strip().lower()!="application/json":fail()
            raw=read_bounded_response(response,peer,remaining,16384,length,Refused,"Response refused","Response incomplete")
            d=_json(raw,16384)
            if not valid_key(d.get("key")):fail()
            return d["key"]
        except Exception:fail()
        finally:
            if timer:timer.cancel()
            if response:response.close()
            if conn:conn.close()

class OpenRouterAccountUIBridge:
    def __init__(self,backend,opener,exchange,*,fixture_only):
        self.backend=backend;self.opener=opener;self.exchange=exchange;self._fixture=fixture_only
        self.lock=threading.RLock();self.epoch=0;self.ticket=None;self.state="idle";self.model=None
        self.callback=None;self.worker=None;self.profile=None;self.revision=None;self.deadline=0;self.timer=None
    def view(self,ok=True):
        return dict(schema=1,ok=ok,state=self.state if ok else "refused",ticket=self.ticket if ok else None,fixture_only=self._fixture,
                    profile=1,model=self.model if ok else None,billing_verified=False,inference_enabled=False)
    def cancel(self):
        with self.lock:
            self.epoch+=1;self.ticket=None;self.state="cancelled";c=self.callback;self.callback=None;self.profile=None
            if self.timer:self.timer.cancel();self.timer=None
        if c:c.close()
    def active(self,e,stopped):return self.epoch==e and not stopped() and time.monotonic()<self.deadline
    def expire(self,e):
        with self.lock:
            if self.epoch==e:self.cancel()
    def run(self,op,e,stopped):
        c=None;active=lambda:self.active(e,stopped)
        try:
            if not active():return
            if op=="begin":
                profile=self.backend()
                if type(profile) is not ProtectedRouterProfile:fail()
                state,_,revision=profile.status()
                if state!="empty":
                    with self.lock:
                        if active():self.state="paused" if state=="pending" else "already_saved"
                    return
                c=RouterCallback()
                with self.lock:
                    if not active():return
                    self.profile=profile;self.revision=revision;self.callback=c
                    if self.opener(c.url) is not True:fail()
                    self.state="browser_requested"
            else:
                with self.lock:
                    if not active() or not self.callback:fail()
                    c=self.callback;code,verifier=c.take();profile=self.profile;model=self.model
                    revision=profile.reserve(model,self.revision)
                # Durable pending persisted before exactly one exchange. Never reset automatically.
                if not active():fail()
                key=self.exchange(code,verifier,active)
                with self.lock:
                    if not active():fail()
                    profile.save(model,revision,key);self.state="saved"
        except Exception:
            with self.lock:
                if self.epoch==e:self.state="failed"
            if c:c.close()
        finally:
            if c and (op=="finish" or not active()):c.close()
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self.view(False)
        with self.lock:
            if stopped():self.cancel();return self.view(False)
            op=d.get("op")
            if op=="prepare" and set(d)=={"op","profile","model"}:
                if type(d["profile"]) is not int or d["profile"]!=1 or not valid_model(d["model"]) or self.worker and self.worker.is_alive() or self.state in ("preparing","browser_requested","callback_ready","exchanging"):return self.view(False)
                self.cancel();self.epoch+=1;self.ticket=secrets.token_urlsafe(24);self.model=d["model"];self.state="prepared";self.deadline=time.monotonic()+180
                self.timer=threading.Timer(180,self.expire,args=(self.epoch,));self.timer.daemon=True;self.timer.start()
                return self.view()
            if type(d.get("ticket")) is not str or d["ticket"]!=self.ticket or time.monotonic()>=self.deadline:return self.view(False)
            if op=="cancel" and set(d)=={"op","ticket"}:self.cancel();return self.view()
            if op=="status" and set(d)=={"op","ticket"}:
                if self.state=="browser_requested" and self.callback:self.state=self.callback.status()
                return self.view()
            if op in ("begin","finish") and set(d)=={"op","ticket","confirmed"} and d["confirmed"] is True:
                if self.state!=("prepared" if op=="begin" else "callback_ready") or self.worker and self.worker.is_alive():return self.view(False)
                self.state="preparing" if op=="begin" else "exchanging";self.worker=threading.Thread(target=self.run,args=(op,self.epoch,stopped),daemon=True);self.worker.start();return self.view()
            return self.view(False)

def native_openrouter_account_ui(root):
    p=Path(root)
    if sys.platform!="win32" or not p.is_absolute() or not re.fullmatch(r"hover-siwc-isolated-openrouter-[A-Za-z0-9-]{1,60}",p.name):fail()
    def backend():
        from hover_provider_store import synthetic_storage_self_test
        from localfirst_windows_vault import _NativeStore
        from localfirst_dpapi_fixture import _DPAPICandidate
        proof=synthetic_storage_self_test(p/("hover-api-dpapi-synthetic-"+secrets.token_hex(12)))
        if not proof.get("two_provider_restart") or proof.get("live_inference_enabled") is not False:fail()
        return ProtectedRouterProfile(_NativeStore(p/"protected-openrouter-store","api-profiles.bin"),_DPAPICandidate())
    def opener(url):
        import os
        if not url.startswith(AUTH+"?"):fail()
        os.startfile(url,"open");return True
    return OpenRouterAccountUIBridge(backend,opener,ExactRouterExchange(),fixture_only=False)
