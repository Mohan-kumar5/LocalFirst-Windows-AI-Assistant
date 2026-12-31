"""Bounded Antigravity ACP v1 connection discovery; live process launch disabled.

No prompt, tool execution, model proxy, token, credential import or raw auth URL.
The actual UI adapter is fixture-only until verified OS containment exists.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib,queue,re,secrets,stat,threading,time
from localfirst_acp_fixture import ACPError,decode,req,response,MAX_LINE,valid_id

AGENT_TITLE="Antigravity ACP Server"
MODEL_ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z")
VERSION=re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]{1,48})?\Z")
SHA=re.compile(r"[a-f0-9]{64}\Z")

def _fail():raise ACPError("ACP discovery refused") from None

@dataclass(frozen=True)
class NativeLaunchPlan:
    executable:Path
    cwd:Path
    digest:str
    expected_version:str
    @property
    def version_probe(self):return (str(self.executable),"--version")
    @property
    def argv(self):return (str(self.executable),"acp","--sandbox","--process-per-session","--disable-telemetry")
    def launch(self):
        # A hash, version expectation and CLI --sandbox flag are NOT evidence
        # that Windows has an independently verified containment boundary.
        _fail()

def _path_stable(path,directory):
    if not path.is_absolute():_fail()
    for p in reversed(path.parents):
        st=p.lstat()
        if not stat.S_ISDIR(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:_fail()
    st=path.lstat()
    if getattr(st,"st_file_attributes",0)&0x400:_fail()
    if directory:
        if not stat.S_ISDIR(st.st_mode):_fail()
    elif not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:_fail()
    return st

def native_launch_plan(executable,cwd,*,expected_sha256,expected_version):
    """Trusted developer pin only; no PATH search or execution/version result claim."""
    exe=Path(executable);work=Path(cwd)
    try:
        if exe.name.lower()!="agy.exe" or work.name!="hover-acp-empty" or not SHA.fullmatch(expected_sha256) or not VERSION.fullmatch(expected_version):_fail()
        _path_stable(work,True)
        if any(work.iterdir()):_fail()
        before=_path_stable(exe,False)
        if not 0<before.st_size<=512*1024*1024:_fail()
        with exe.open("rb") as f:
            import os
            opened=os.fstat(f.fileno())
            if not opened.st_ino or (opened.st_dev,opened.st_ino,opened.st_size)!=(before.st_dev,before.st_ino,before.st_size):_fail()
            h=hashlib.file_digest(f,"sha256").hexdigest()
            after=os.fstat(f.fileno())
        final=_path_stable(exe,False)
        key=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns)
        if h!=expected_sha256 or key(before)!=key(opened) or key(opened)!=key(after) or key(after)!=key(final) or any(work.iterdir()):_fail()
        return NativeLaunchPlan(exe,work,h,expected_version)
    except (OSError,TypeError,ValueError):_fail()

class PipeRPC:
    """Owned synthetic subprocess only. Never a production process launcher."""
    def __init__(self,process):
        self.process=process;self._inbox=queue.Queue(4);self._closed=threading.Event()
        self._reader=threading.Thread(target=self._read,daemon=True);self._reader.start()
    def _offer(self,value):
        while not self._closed.is_set():
            try:self._inbox.put(value,timeout=.05);return
            except queue.Full:pass
    def _read(self):
        try:
            while not self._closed.is_set():
                line=self.process.stdout.readline(MAX_LINE+1)
                if not line or len(line)>MAX_LINE or not line.endswith(b"\n"):
                    self._offer(None);return
                self._offer(line)
        except (OSError,ValueError):self._offer(None)
    def send(self,raw):
        if self._closed.is_set() or type(raw) is not bytes or len(raw)>2048:_fail()
        try:
            # Only one tiny request outstanding; no attacker-provided payload.
            self.process.stdin.write(raw);self.process.stdin.flush()
        except (OSError,ValueError):_fail()
    def receive(self,active,deadline):
        while active() and not self._closed.is_set():
            left=deadline-time.monotonic()
            if left<=0:_fail()
            try:
                v=self._inbox.get(timeout=min(left,.05))
                if v is None:_fail()
                return decode(v)
            except queue.Empty:pass
        _fail()
    def close(self):
        if self._closed.is_set():return
        self._closed.set()
        try:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=2)
        finally:
            for f in (self.process.stdin,self.process.stdout):
                try:f.close()
                except (OSError,ValueError):pass
            self._reader.join(1)

class Discovery:
    def __init__(self,transport,cwd,active,timeout=4):
        self.transport=transport;self.cwd=Path(cwd);self.active=active;self.timeout=timeout
        self.id=0;self.session=None;self.auth=False;self.models=();self.current=None
        _path_stable(self.cwd,True)
        if self.cwd.name!="hover-acp-empty" or any(self.cwd.iterdir()):_fail()
    def call(self,method,params,allow_auth_error=False):
        if not self.active():_fail()
        i=self.id;self.id+=1;deadline=time.monotonic()+self.timeout
        self.transport.send(req(i,method,params))
        for _ in range(8):
            m=self.transport.receive(self.active,deadline)
            if "method" in m:
                # Never grant any callback, even if described as safe.
                ident=m.get("id")
                if type(ident) is int and 0<=ident<2**31 or valid_id(ident):
                    if m["method"]=="session/request_permission":
                        self.transport.send(response(ident,result={"outcome":{"outcome":"cancelled"}}))
                    else:self.transport.send(response(ident,error={"code":-32601,"message":"Discovery exposes no tools"}))
                _fail()
            if type(m.get("id")) is not int or m["id"]!=i:_fail()
            if set(m)=={"jsonrpc","id","error"} and allow_auth_error:
                e=m["error"]
                if type(e) is dict and type(e.get("code")) is int and e["code"]==-32000:return None
            if set(m)!={"jsonrpc","id","result"} or type(m["result"]) is not dict:_fail()
            return m["result"]
        _fail()
    def initialize(self):
        r=self.call("initialize",{"protocolVersion":1,"clientCapabilities":{},"clientInfo":{"name":"hover-acp-discovery","version":"0.1.0"}})
        if type(r.get("protocolVersion")) is not int or r["protocolVersion"]!=1:_fail()
        info=r.get("agentInfo");caps=r.get("agentCapabilities",{})
        if type(info) is not dict or info.get("title",info.get("name"))!=AGENT_TITLE or not VERSION.fullmatch(info.get("version","")) or type(caps) is not dict:_fail()
        methods=r.get("authMethods",[])
        if type(methods) is not list or len(methods)>16 or any(type(m) is not dict or not valid_id(m.get("id")) for m in methods):_fail()
        ids=[m["id"] for m in methods]
        if len(ids)!=len(set(ids)):_fail()
        self.auth=any(m["id"]=="oauth-personal" and m.get("type","agent")=="agent" for m in methods)
        return self.catalog()
    def catalog(self):
        if self.session is not None:_fail()
        _path_stable(self.cwd,True)
        if any(self.cwd.iterdir()):_fail()
        r=self.call("session/new",{"cwd":str(self.cwd),"mcpServers":[]},allow_auth_error=True)
        if r is None:
            if not self.auth:_fail()
            return "auth_required"
        session=r.get("sessionId")
        if not valid_id(session):_fail()
        self.models,self.current=self._catalog(r)
        self.session=session
        return "catalog_ready"
    @staticmethod
    def _catalog(r):
        opts=r.get("configOptions")
        if type(opts) is not list or not 1<=len(opts)<=32 or any(type(o) is not dict for o in opts):_fail()
        found=[o for o in opts if o.get("id")=="model"]
        if len(found)!=1:_fail()
        o=found[0]
        if o.get("category","model")!="model" or o.get("type")!="select":_fail()
        items=o.get("options")
        if type(items) is not list or not 1<=len(items)<=32 or any(type(v) is not dict for v in items):_fail()
        # ACP permits flat OR grouped values, not mixed. Preserve group order,
        # never forward arbitrary labels/descriptions, reject nested/duplicate.
        if all("group" in v for v in items):
            groups=set();flat=[]
            for group in items:
                gid=group["group"];values=group.get("options")
                if (type(gid) is not str or not MODEL_ID.fullmatch(gid) or gid in groups or "value" in group
                    or type(group.get("name")) is not str or not 1<=len(group["name"])<=120
                    or type(values) is not list or not 1<=len(values)<=32):_fail()
                groups.add(gid);flat.extend(values)
                if len(flat)>32:_fail()
            items=flat
        elif any("group" in v for v in items):_fail()
        if any(type(v) is not dict or "group" in v or "options" in v or type(v.get("value")) is not str or not MODEL_ID.fullmatch(v["value"]) for v in items):_fail()
        names=tuple(v["value"] for v in items)
        if len(set(names))!=len(names) or o.get("currentValue") not in names:_fail()
        # Display only bounded model IDs; never agent descriptions/auth fields.
        return names,o["currentValue"]
    def authenticate(self):
        if not self.auth or self.session is not None:_fail()
        self.auth=False # one explicit attempt only, no replay or fallback
        if self.call("authenticate",{"methodId":"oauth-personal"})!={}:_fail()
        return self.catalog()
    def select(self,model):
        if self.session is None or type(model) is not str or model not in self.models:_fail()
        r=self.call("session/set_config_option",{"sessionId":self.session,"configId":"model","value":model})
        models,current=self._catalog(r)
        if current!=model:_fail()
        self.models,self.current=models,current
        return "model_selected"

class ACPDiscoveryBridge:
    """Session-bound synthetic discovery only. No real ACP launch path."""
    def __init__(self,factory,*,fixture_only=True,clock=time.monotonic):
        if fixture_only is not True or not callable(factory):_fail()
        self._factory=factory;self._clock=clock;self._lock=threading.RLock()
        self._epoch=0;self._state="idle";self._ticket=None;self._deadline=0
        self._discovery=None;self._transport=None;self._worker=None;self._timer=None
    def _view(self,ok=True):
        d=self._discovery
        return dict(schema=1,ok=ok,state=self._state,ticket=self._ticket,fixture_only=True,
                    profile=1,independent_profiles_verified=False,live_enabled=False,inference_enabled=False,
                    models=list(d.models) if d and self._state in ("catalog_ready","model_selected") else [],
                    current=d.current if d and self._state in ("catalog_ready","model_selected") else None)
    def _refuse(self):return dict(schema=1,ok=False,state="refused",ticket=None,fixture_only=True,profile=1,independent_profiles_verified=False,live_enabled=False,inference_enabled=False,models=[],current=None)
    def cancel(self):
        with self._lock:
            self._epoch+=1;self._ticket=None;self._state="cancelled";transport=self._transport
            if self._timer:self._timer.cancel();self._timer=None
            self._discovery=None;self._transport=None
            if transport:transport.close()
    def _expire(self,epoch):
        with self._lock:
            if self._epoch==epoch:self.cancel()
    def _active(self,epoch,stopped):
        return self._epoch==epoch and not stopped() and self._clock()<self._deadline
    def _run(self,operation,epoch,stopped,model=None):
        transport=None
        try:
            active=lambda:self._active(epoch,stopped)
            if not active():return
            if operation=="begin":
                transport,cwd=self._factory()
                if type(transport) is not PipeRPC:_fail()
                with self._lock:
                    if not active():return
                    self._transport=transport
                    d=Discovery(transport,cwd,active);self._discovery=d
                state=d.initialize()
            else:
                with self._lock:
                    d=self._discovery;transport=self._transport
                if not d or not active():return
                d.active=active
                state=d.authenticate() if operation=="authenticate" else d.select(model)
            with self._lock:
                if active():self._state=state
        except Exception:
            with self._lock:
                if self._epoch==epoch:self._state="failed";self._discovery=None;self._transport=None
            if transport:transport.close()
        finally:
            if transport and not self._active(epoch,stopped):transport.close()
    def dispatch(self,body,stopped):
        if type(body) is not dict:return self._refuse()
        op=body.get("op")
        with self._lock:
            if stopped():self.cancel();return self._refuse()
            if op=="prepare" and set(body)=={"op","profile"}:
                if type(body["profile"]) is not int or body["profile"]!=1 or self._transport is not None or self._worker and self._worker.is_alive():return self._refuse()
                self._epoch+=1;self._ticket=secrets.token_urlsafe(24);self._deadline=self._clock()+120;self._state="prepared"
                if self._timer:self._timer.cancel()
                self._timer=threading.Timer(120,self._expire,args=(self._epoch,));self._timer.daemon=True;self._timer.start()
                return self._view()
            if type(body.get("ticket")) is not str or body["ticket"]!=self._ticket:return self._refuse()
            if op=="cancel" and set(body)=={"op","ticket"}:self.cancel();return self._view()
            if self._clock()>=self._deadline:
                self.cancel();return self._refuse()
            if op=="status" and set(body)=={"op","ticket"}:return self._view()
            if op in ("begin","authenticate","select"):
                allowed={"begin":("prepared",),"authenticate":("auth_required",),"select":("catalog_ready","model_selected")}[op]
                fields={"op","ticket","confirmed"}|({"model"} if op=="select" else set())
                if set(body)!=fields or body["confirmed"] is not True or self._state not in allowed or self._worker and self._worker.is_alive():return self._refuse()
                if op=="select" and (self._discovery is None or body["model"] not in self._discovery.models):return self._refuse()
                self._state="working"
                self._worker=threading.Thread(target=self._run,args=(op,self._epoch,stopped,body.get("model")),daemon=True)
                self._worker.start();return self._view()
            return self._refuse()
