"""Explicit selected-profile GitHub Copilot candidate, synthetic status review only."""
from pathlib import Path
from dataclasses import dataclass
import hashlib,secrets,re,threading,time,queue,os
from localfirst_siwc_vault import _json
from hover_acp_discovery import _path_stable
class Refused(ValueError):pass
def fail():raise Refused("Copilot existing-login review unavailable.") from None
VERSION=re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,6}(?:[-+][A-Za-z0-9.-]{1,48})?\Z")
MAX_STATUS=16384
@dataclass(frozen=True)
class CopilotNativePlan:
    executable:Path
    cwd:Path
    digest:str
    expected_cli_version:str
    expected_sdk_version:str
    @property
    def version_probe(self):return (str(self.executable),"--version")
    @property
    def login_argv(self):return (str(self.executable),"login")
    @property
    def sdk_options(self):
        # Official local CLI setup. No implicit SDK-managed binary or token.
        return {"cli_path":str(self.executable),"cwd":str(self.cwd),"use_logged_in_user":False}
    @property
    def status_operation(self):return "getAuthStatus"
    def launch(self):fail() # actual publisher/version/SDK compatibility/OS containment/keychain/consent unverified

def native_plan(executable,cwd,*,expected_sha256,expected_cli_version,expected_sdk_version):
    try:
        exe=Path(executable);work=Path(cwd)
        if exe.name.lower()!="copilot.exe" or work.name!="hover-copilot-empty" or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256) or not VERSION.fullmatch(expected_cli_version) or not VERSION.fullmatch(expected_sdk_version):fail()
        _path_stable(work,True)
        if any(work.iterdir()):fail()
        before=_path_stable(exe,False)
        if not 0<before.st_size<=512*1024*1024:fail()
        with exe.open("rb") as f:
            opened=os.fstat(f.fileno());h=hashlib.file_digest(f,"sha256").hexdigest();after=os.fstat(f.fileno())
        final=_path_stable(exe,False)
        k=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns)
        if not before.st_ino or h!=expected_sha256 or not k(before)==k(opened)==k(after)==k(final):fail()
        return CopilotNativePlan(exe,work,h,expected_cli_version,expected_sdk_version)
    except Exception:fail()

def parse_status(raw,exit_code):
    """SDK status shape from official GetAuthStatusResponse.
    No raw identity, host, statusMessage, credentials or model list returned.
    Independent eligibility/billing unknown even when authType user is reported.
    """
    try:
        if type(exit_code) is not int or exit_code!=0:fail()
        d=_json(raw,MAX_STATUS)
        if type(d.get("isAuthenticated")) is not bool:fail()
        if not d["isAuthenticated"]:return "not_signed_in"
        # Explicitly reject gh-cli fallback, env/token/BYOK, unknown/enterprise.
        if d.get("authType")!="user" or d.get("host") not in ("https://github.com","https://github.com/"):return "ambiguous"
        login=d.get("login")
        if type(login) is not str or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?",login):return "ambiguous"
        return "reported"
    except Exception:fail()

# Independently authored bounded subset of the experimental credential-free
# Account RPC schema at microsoft/copilot-sdk 0eca029279ab39eaac6c2d8bc77f899a1cc04f1e.
# A trusted test peer combines account.list and session.account.getActive;
# no actual SDK method is called here. No opaque account ID is sent to renderer.
_ACCOUNT_REQUIRED={"accountId","host","kind","login","supportsInference"}
_ACCOUNT_OPTIONAL={"authSource","derivedFrom","health","label","statusMessage"}
_ACCOUNT_KINDS={"entra","entraEmu","gitHub","gitHubEnterpriseCloud","microsoft365Copilot"}
_ACCOUNT_HEALTH={"available","error","unavailable","warning"}
def _opaque(value):
    return type(value) is str and 1<=len(value)<=256 and all(32<ord(c)<127 for c in value)
def _account(row):
    if type(row) is not dict or not _ACCOUNT_REQUIRED<=set(row) or set(row)-_ACCOUNT_REQUIRED-_ACCOUNT_OPTIONAL:fail()
    if not _opaque(row["accountId"]) or type(row["host"]) is not str or not 1<=len(row["host"])<=256 or row["kind"] not in _ACCOUNT_KINDS or type(row["login"]) is not str or len(row["login"])>128 or type(row["supportsInference"]) is not bool:fail()
    for k in _ACCOUNT_OPTIONAL:
        v=row.get(k)
        if v is not None and (type(v) is not str or len(v)>1024):fail()
    if row.get("health") is not None and row["health"] not in _ACCOUNT_HEALTH:fail()
    return row
def _eligible(row):
    return (row["kind"]=="gitHub" and row["host"] in ("https://github.com","https://github.com/") and row["supportsInference"] is True
            and row.get("health")=="available" and row.get("authSource") is None and row.get("derivedFrom") is None
            and bool(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?",row["login"])))
def parse_inventory(raw,exit_code,bound):
    """Accept only the exact locally bound saved ID AND matching active account.
    Health is advisory, not eligibility; no raw identity or claims of connection.
    Reject unknown credential sources, including any non-null authSource.
    """
    try:
        if type(exit_code) is not int or exit_code!=0 or not _opaque(bound):fail()
        d=_json(raw,MAX_STATUS)
        if type(d) is not dict or set(d)!={"accounts","active"} or type(d["accounts"]) is not list or len(d["accounts"])>32:fail()
        rows=[_account(row) for row in d["accounts"]]
        ids=[row["accountId"] for row in rows]
        if len(ids)!=len(set(ids)):return "ambiguous"
        selected=next((row for row in rows if row["accountId"]==bound),None)
        if selected is None:return "not_signed_in"
        if not _eligible(selected):return "saved_unavailable"
        if d["active"] is None:return "saved_not_selected"
        active=_account(d["active"])
        if active["accountId"]!=bound:return "saved_not_selected"
        if not _eligible(active) or (active["login"].casefold(),active["kind"],active["host"].rstrip("/"))!=(selected["login"].casefold(),selected["kind"],selected["host"].rstrip("/")):return "ambiguous"
        return "selected_reported"
    except Exception:fail()

class CopilotAccountReview:
    """Synthetic authorized local entry point using an owned dummy process.
    Does not instantiate real SDK, use CLI keychain, collect code or log in.
    """
    def __init__(self,cwd,factory,*,fixture_only=True,inventory_bindings=None):
        if fixture_only is not True or not callable(factory):fail()
        self.cwd=Path(cwd);self.factory=factory;self._fixture=True
        if inventory_bindings is not None and (type(inventory_bindings) is not dict or any(type(k) is not int or not 1<=k<=3 or not _opaque(v) for k,v in inventory_bindings.items()) or len(set(inventory_bindings.values()))!=len(inventory_bindings)):fail()
        self._inventory=None if inventory_bindings is None else dict(inventory_bindings)
        self.lock=threading.RLock();self.epoch=0;self.ticket=None;self.state="idle";self.worker=None
        self.process=None;self.deadline=0;self.timer=None;self.profile=None;self.cleanup_blocked=False
        self._scope()
    def _scope(self):
        _path_stable(self.cwd,True)
        if self.cwd.name!="hover-copilot-empty" or any(self.cwd.iterdir()):fail()
    def view(self,ok=True):
        # The result must not get ahead of the owned worker's last cleanup
        # instruction. Retain the thread handle for joining and diagnostics.
        state=self.state
        if state not in ("idle","cancelled") and self.worker and self.worker.is_alive():state="working"
        return dict(schema=1,ok=ok,state=state if ok else "refused",ticket=self.ticket if ok else None,
                    fixture_only=True,profile=self.profile if ok else None,connected=False,identity_verified=False,entitlement_verified=False,
                    billing_verified=False,inference_enabled=False)
    def cancel(self):
        with self.lock:
            self.epoch+=1;self.ticket=None;self.state="cancelled";p=self.process;self.profile=None
            if self.timer:self.timer.cancel();self.timer=None
            # Keep ownership until the worker confirms termination/cleanup;
            # Stop revokes the ticket immediately, not the cleanup obligation.
            if p:
                try:
                    if p.poll() is None:p.kill()
                except Exception:self.cleanup_blocked=True
    def active(self,e,stopped):return e==self.epoch and not stopped() and time.monotonic()<self.deadline
    def expire(self,e):
        with self.lock:
            if self.epoch==e:self.cancel()
    def run(self,op,e,profile,stopped):
        p=None;reader=None;outcome="failed";cleanup_ok=True;reaped=False
        try:
            with self.lock:
                if not self.active(e,stopped) or self.profile!=profile:return
                self._scope()
                bound=self._inventory.get(profile) if self._inventory is not None and op=="inspect" else None
                if self._inventory is not None and op=="inspect" and bound is None:
                    outcome="not_signed_in";return
                p=self.factory("inventory" if bound is not None else op,self.cwd,profile);self.process=p
            q=queue.Queue(1)
            def read():
                try:q.put(p.stdout.read(MAX_STATUS+1))
                except Exception:q.put(None)
            reader=threading.Thread(target=read,daemon=True);reader.start();deadline=time.monotonic()+5
            while self.active(e,stopped) and time.monotonic()<deadline:
                try:raw=q.get(timeout=.05);break
                except queue.Empty:pass
            else:fail()
            if type(raw) is not bytes or len(raw)>MAX_STATUS:fail()
            code=p.wait(timeout=max(.01,deadline-time.monotonic()))
            with self.lock:
                if not self.active(e,stopped):return
                if op=="login":
                    if code!=0:fail()
                    outcome="login_command_returned" # dummy only; no auth proof
                else:outcome=parse_inventory(raw,code,bound) if bound is not None else parse_status(raw,code)
        except Exception:outcome="failed"
        finally:
            if p:
                # No successful readout before child termination, bounded
                # reader join and pipe cleanup. Unconfirmed cleanup latches
                # this review unavailable, even if the result itself parsed.
                try:
                    if p.poll() is None:p.kill()
                    p.wait(timeout=2);reaped=p.poll() is not None
                except Exception:reaped=False
                if reader:
                    try:reader.join(1);cleanup_ok=not reader.is_alive()
                    except Exception:cleanup_ok=False
                if cleanup_ok:
                    try:p.stdout.close()
                    except Exception:cleanup_ok=False
                cleanup_ok=cleanup_ok and reaped
            with self.lock:
                if not cleanup_ok:self.cleanup_blocked=True
                if self.process is p and (p is None or reaped):self.process=None
                if self.epoch==e:
                    if self.active(e,stopped):
                        self.state="failed" if self.cleanup_blocked else outcome
                    # Else a late/expired result is never published; cancel
                    # or the existing deadline path invalidates its ticket.
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self.view(False)
        with self.lock:
            if stopped():self.cancel();return self.view(False)
            op=d.get("op")
            if op=="prepare" and set(d)=={"op","profile"}:
                if type(d["profile"]) is not int or not 1<=d["profile"]<=3 or self.cleanup_blocked or self.worker and self.worker.is_alive():return self.view(False)
                self.cancel();self.epoch+=1;self.profile=d["profile"];self.ticket=secrets.token_urlsafe(24);self.state="prepared";self.deadline=time.monotonic()+120
                self.timer=threading.Timer(120,self.expire,args=(self.epoch,));self.timer.daemon=True;self.timer.start();return self.view()
            if type(d.get("profile")) is not int or d["profile"]!=self.profile or type(d.get("ticket")) is not str or d["ticket"]!=self.ticket or time.monotonic()>=self.deadline:return self.view(False)
            if op=="cancel" and set(d)=={"op","ticket","profile"}:
                self.cancel();return dict(self.view(),profile=d["profile"])
            if op=="status" and set(d)=={"op","ticket","profile"}:return self.view()
            if op in ("login","inspect") and set(d)=={"op","ticket","profile","confirmed","plan_reviewed"} and d["confirmed"] is True and d["plan_reviewed"] is True:
                if self.cleanup_blocked or self.state not in (("prepared",) if op=="login" else ("prepared","login_command_returned")) or self.worker and self.worker.is_alive():return self.view(False)
                self.state="working";self.worker=threading.Thread(target=self.run,args=(op,self.epoch,self.profile,stopped),daemon=True);self.worker.start();return self.view()
            return self.view(False)
