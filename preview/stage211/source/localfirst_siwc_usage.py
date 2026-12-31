"""Protected host-wide SIWC usage pause candidate. No live UI or provider call."""
import re,secrets,threading
from dataclasses import dataclass,field
from localfirst_siwc_vault import VaultError,_host,_json,_encode

_STATES={'ready','pending','limit','unavailable','uncertain'}
@dataclass(frozen=True)
class UsageStatus:
    state:str
    revision:str=field(repr=False)

class _ProtectedUsagePause:
    """One encrypted host-wide record, deliberately not selected-slot scoped.

    All dispatches share the same protected provider-wide lease. Unknown or
    partially published state prevents further requests; no reset on restart.
    Initialization is for explicitly prepared new installation only. No UI
    reset route or automatic billing/limit recovery.
    """
    def __init__(self,host,store,protector):
        self._host=_host(host);self._store=store;self._protector=protector
        self._context=('Hover|SIWC|usage|v1|'+self._host).encode('ascii')
        self._lock=threading.RLock();self._uncertain=False
    def lease(self):
        f=getattr(self._store,'usage_lease',None)
        if not callable(f):raise VaultError('Protected provider usage lease unavailable')
        return f()
    def _read(self):
        if self._uncertain:raise VaultError('Protected provider usage state uncertain')
        try:
            raw=self._store.read()
            if raw is None:return raw,None
            d=_json(self._protector.unprotect(raw,self._context),4096)
            if (set(d)!={'version','host','provider','state','revision'} or type(d['version']) is not int or d['version']!=1
                    or d['host']!=self._host or d['provider']!='openai-siwc' or type(d['state']) is not str or d['state'] not in _STATES
                    or type(d['revision']) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{43}',d['revision'])):
                raise VaultError('Protected provider usage record invalid')
            return raw,UsageStatus(d['state'],d['revision'])
        except Exception:raise VaultError('Protected provider usage state unavailable') from None
    def _commit(self,old,state):
        revision=secrets.token_urlsafe(32)
        d=dict(version=1,host=self._host,provider='openai-siwc',state=state,revision=revision)
        raw=_encode(d)
        try:
            sealed=self._protector.protect(raw,self._context)
            if type(sealed) is not bytes or sealed==raw or self._protector.unprotect(sealed,self._context)!=raw:raise VaultError('Invalid protected usage record')
            result=self._store.compare_exchange(old,sealed)
            if result is False:raise VaultError('Protected provider usage state changed')
            if result is not True:raise VaultError('Protected usage commit uncertain')
            if self._read()!=(sealed,UsageStatus(state,revision)):raise VaultError('Protected usage readback mismatch')
            return revision
        except Exception:
            self._uncertain=True;raise VaultError('Protected provider usage commit unavailable') from None
    def initialize_new_installation(self,*,confirmed):
        if confirmed is not True:raise VaultError('Trusted new installation preparation required')
        with self.lease(),self._lock:
            old,s=self._read()
            if s is not None:raise VaultError('Provider usage state already initialized')
            return self._commit(old,'ready')
    def status(self):
        with self._lock:
            _,s=self._read()
            return s if s is not None else UsageStatus('uninitialized','')
    def begin(self):
        # Caller holds shared provider-wide lease until finish.
        with self._lock:
            raw,s=self._read()
            if s is None or s.state!='ready':raise VaultError('Provider usage paused or unavailable')
            return self._commit(raw,'pending')
    def finish(self,expected,state):
        if state not in ('ready','limit','unavailable','uncertain'):raise VaultError('Invalid provider usage outcome')
        with self._lock:
            raw,s=self._read()
            if s is None or s.state!='pending' or s.revision!=expected:raise VaultError('Stale provider usage outcome')
            return self._commit(raw,state)
    def reset_after_verified_recovery(self,expected,*,confirmed,provider_usage_reviewed,recovery_confirmed):
        # These are trusted backend attestations, not a renderer checkbox.
        # No automatic reset clock; actual provider evidence integration is
        # a future live gate. Tests supply synthetic attestations only.
        if confirmed is not True or provider_usage_reviewed is not True or recovery_confirmed is not True:
            raise VaultError('Explicit verified provider recovery required')
        with self.lease(),self._lock:
            raw,s=self._read()
            if s is None or s.state=='ready' or s.revision!=expected:raise VaultError('Stale or unnecessary provider recovery')
            return self._commit(raw,'ready')

def _open_native_usage_candidate(folder,host):
    """Trusted candidate only; never auto-initialize or enable live usage."""
    from localfirst_windows_vault import _NativeStore
    from localfirst_dpapi_fixture import _DPAPICandidate
    return _ProtectedUsagePause(host,_NativeStore(folder,'siwc-usage.bin'),_DPAPICandidate())
