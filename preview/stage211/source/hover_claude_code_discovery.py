"""Claude Code native command plan and synthetic five-slot status review only.

No Claude.ai login in Hover, credentials, model proxy, actual binary launch or
modification. Commercial agreement, native containment and actual authorization
are separate prerequisites. No auth method is removed from the real binary.
"""
from pathlib import Path
from dataclasses import dataclass
import hashlib,hmac,secrets,re,threading,time,queue,os
from localfirst_siwc_vault import _json
from hover_acp_discovery import _path_stable

class Refused(ValueError):pass
def fail():raise Refused("Claude Code status unavailable or ambiguous.") from None
def valid_slot(slot):return type(slot) is int and 1<=slot<=5
VERSION=re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,6})\Z")
MAX_STATUS=16384

@dataclass(frozen=True)
class ClaudeNativePlan:
    executable:Path
    config:Path
    cwd:Path
    digest:str
    expected_version:str
    @property
    def version_probe(self):return (str(self.executable),"--version")
    @property
    def login_argv(self):return (str(self.executable),"auth","login")
    @property
    def status_argv(self):return (str(self.executable),"auth","status")
    @property
    def environment_delta(self):return {"CLAUDE_CONFIG_DIR":str(self.config)}
    def launch(self):fail() # native publisher/actual version, ACL/OS containment, commercial and user approval not verified

def native_plan(executable,root,slot,*,expected_sha256,expected_version):
    """Review fixed argv only; no PATH lookup, version run, or inherited secret env."""
    try:
        e=Path(executable);root=Path(root)
        v=VERSION.fullmatch(expected_version)
        if not valid_slot(slot) or not v or tuple(map(int,v.groups()))<(2,1,268) or e.name.lower()!="claude.exe" or not root.name.startswith("hover-claude-isolated-") or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256):fail()
        _path_stable(root,True);cwd=root/"empty-workspace";_path_stable(cwd,True)
        if any(cwd.iterdir()):fail()
        configs=[root/f"profile-{i}" for i in range(1,6)]
        identities=[]
        for d in configs:
            s=_path_stable(d,True)
            if not s.st_ino:fail()
            identities.append((s.st_dev,s.st_ino))
        if len(set(identities))!=5:fail()
        before=_path_stable(e,False)
        if not 0<before.st_size<=512*1024*1024:fail()
        with e.open("rb") as f:
            opened=os.fstat(f.fileno());actual=hashlib.file_digest(f,"sha256").hexdigest();after=os.fstat(f.fileno())
        final=_path_stable(e,False)
        k=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns)
        if not before.st_ino or actual!=expected_sha256 or not k(before)==k(opened)==k(after)==k(final):fail()
        return ClaudeNativePlan(e,configs[slot-1],cwd,actual,expected_version)
    except Exception:fail()

def parse_status(raw,exit_code,expected_config,salt):
    """Trust only the documented exit code, method and exact configDirectory.
    Optional email is used solely as transient duplicate hint (salted HMAC).
    Never display/store raw identity, config path, token or JSON.
    No status result establishes independent account identity or live access.
    """
    try:
        d=_json(raw,MAX_STATUS)
        if type(exit_code) is not int or type(d.get("configDirectory")) is not str or d["configDirectory"]!=str(expected_config):fail()
        method=d.get("authMethod")
        if "loggedIn" in d and (type(d["loggedIn"]) is not bool or d["loggedIn"]!=(exit_code==0)):fail()
        if exit_code==1 and method=="none":return "not_signed_in",None
        if exit_code!=0 or method!="claude.ai":return "ambiguous",None
        email=d.get("email")
        if type(email) is not str or not 3<=len(email)<=254 or not re.fullmatch(r"[^\s@]+@[^\s@]+",email):return "ambiguous",None
        return "reported",hmac.digest(salt,email.casefold().encode("utf-8"),"sha256")
    except Exception:fail()

class ClaudeCodeStatusBridge:
    """Injected owned dummy child only. Never enables real login or tools."""
    def __init__(self,root,factory,*,fixture_only=True):
        if fixture_only is not True or not callable(factory):fail()
        self.root=Path(root);self.factory=factory;self._fixture=True
        self.lock=threading.RLock();self.epoch=0;self.ticket=None;self.slot=None;self.state="idle"
        self.worker=None;self.process=None;self.deadline=0;self.timer=None;self.salt=secrets.token_bytes(32);self.hints={}
        _path_stable(self.root,True)
        self.cwd=self.root/"empty-workspace";_path_stable(self.cwd,True)
        for i in range(1,6):_path_stable(self.root/f"profile-{i}",True)
        self._check_dirs()
    def _check_dirs(self):
        paths=[self.cwd]+[self.root/f"profile-{i}" for i in range(1,6)]
        ids=[]
        for p in paths:
            s=_path_stable(p,True)
            if not s.st_ino:fail()
            ids.append((s.st_dev,s.st_ino))
        if len(set(ids))!=6 or any(self.cwd.iterdir()):fail()
    def view(self,ok=True):
        return dict(schema=1,ok=ok,state=self.state if ok else "refused",ticket=self.ticket if ok else None,
                    fixture_only=True,slot=self.slot if ok else None,connected=False,identity_verified=False,inference_enabled=False)
    def cancel(self):
        with self.lock:
            self.epoch+=1;self.ticket=None;self.state="cancelled";p=self.process;self.process=None
            if self.timer:self.timer.cancel();self.timer=None
            if p and p.poll() is None:
                try:p.kill()
                except OSError:pass
    def active(self,e,stopped):return e==self.epoch and not stopped() and time.monotonic()<self.deadline
    def expire(self,e):
        with self.lock:
            if self.epoch==e:self.cancel()
    def run(self,operation,e,stopped):
        p=None;reader=None
        try:
            with self.lock:
                if not self.active(e,stopped):return
                self._check_dirs();slot=self.slot;config=self.root/f"profile-{slot}"
                # Only fixed operation and trusted selected directory; factory is test-only.
                p=self.factory(operation,config,self.cwd);self.process=p
            out=queue.Queue(1)
            def read():
                try:out.put(p.stdout.read(MAX_STATUS+1))
                except Exception:out.put(None)
            reader=threading.Thread(target=read,daemon=True);reader.start();deadline=time.monotonic()+5
            while self.active(e,stopped) and time.monotonic()<deadline:
                try:raw=out.get(timeout=.05);break
                except queue.Empty:pass
            else:fail()
            if type(raw) is not bytes or len(raw)>MAX_STATUS:fail()
            code=p.wait(timeout=max(.01,deadline-time.monotonic()))
            with self.lock:
                if not self.active(e,stopped):return
                if operation=="login":
                    # Exit zero only means dummy command returned success. Never
                    # parse or deliver dummy login output, authorize account or infer.
                    if code!=0:fail()
                    self.state="login_command_returned"
                else:
                    state,hint=parse_status(raw,code,config,self.salt)
                    self.hints.pop(slot,None)
                    if hint is not None:
                        if any(hmac.compare_digest(hint,x) for x in self.hints.values()):state="duplicate_or_ambiguous"
                        self.hints[slot]=hint
                    self.state=state
        except Exception:
            with self.lock:
                if self.epoch==e:self.state="failed"
        finally:
            if p:
                try:
                    if p.poll() is None:p.kill()
                    p.wait(timeout=2)
                except Exception:pass
                try:p.stdout.close()
                except Exception:pass
                if reader:reader.join(1)
            with self.lock:
                if self.process is p:self.process=None
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self.view(False)
        with self.lock:
            if stopped():self.cancel();return self.view(False)
            op=d.get("op")
            if op=="prepare" and set(d)=={"op","slot"}:
                if not valid_slot(d["slot"]) or self.worker and self.worker.is_alive():return self.view(False)
                self.cancel();self.epoch+=1;self.slot=d["slot"];self.ticket=secrets.token_urlsafe(24);self.state="prepared";self.deadline=time.monotonic()+120
                self.timer=threading.Timer(120,self.expire,args=(self.epoch,));self.timer.daemon=True;self.timer.start();return self.view()
            if type(d.get("ticket")) is not str or d["ticket"]!=self.ticket or type(d.get("slot")) is not int or d["slot"]!=self.slot or time.monotonic()>=self.deadline:return self.view(False)
            if op=="cancel" and set(d)=={"op","ticket","slot"}:self.cancel();return self.view()
            if op=="status" and set(d)=={"op","ticket","slot"}:return self.view()
            if op in ("login","inspect") and set(d)=={"op","ticket","slot","confirmed","terms_reviewed"} and d["confirmed"] is True and d["terms_reviewed"] is True:
                if self.state not in (("prepared",) if op=="login" else ("prepared","login_command_returned")) or self.worker and self.worker.is_alive():return self.view(False)
                self.state="working";self.worker=threading.Thread(target=self.run,args=(op,self.epoch,stopped),daemon=True);self.worker.start();return self.view()
            return self.view(False)
