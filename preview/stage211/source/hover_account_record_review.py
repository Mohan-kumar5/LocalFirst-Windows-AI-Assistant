"""Explicit existing-root, read-only paired or explicitly triple account record review.

No login, account selection/activation, model catalog, inference, recovery,
usage reset, provider network or writes. Renderer supplies no root or key.
Native candidate requires owner-confirmed exact existing roots and separate
Windows verification; cloud fixtures use invented ciphertext only.
"""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from pathlib import PureWindowsPath
import re
import sys
import threading
import time

from localfirst_windows_vault import _NativeExistingReadStore,_InstallationRecords,_root_path
from localfirst_siwc_vault import _ProtectedSlotRecords,SlotStatus,VaultError
from localfirst_siwc_usage import _ProtectedUsagePause
from hover_provider_store import ProtectedAPIProfiles,SlotMetadata

FILES=('installation.bin','profiles.bin','siwc-usage.bin','api-profiles.bin')
USAGE={'ready','pending','limit','unavailable','uncertain'}
LIMIT=3_000_000
PAIR_PROVIDERS=('gpt','gemini')
TRIPLE_PROVIDERS=('gpt','gemini','claude')
ROLES={'gpt':('protected-account-store',r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',FILES[:3]),
       'gemini':('protected-gemini-store',r'hover-siwc-isolated-gemini-[A-Za-z0-9-]{1,64}',(FILES[3],)),
       'claude':('protected-claude-store',r'hover-siwc-isolated-claude-[A-Za-z0-9-]{1,64}',(FILES[3],))}


def _refuse():
    raise VaultError('Existing protected account review unavailable.')


def _role_path(folder,role):
    p=_root_path(folder)
    if role not in ROLES:_refuse()
    name,pattern,_=ROLES[role]
    if p.name!=name or not re.fullmatch(pattern,p.parent.name):_refuse()
    return p


def _distinct_paths(paths):
    parts=[tuple(x.casefold() for x in p.parts) for p in paths]
    for i,a in enumerate(parts):
        for b in parts[i+1:]:
            if a==b[:len(a)] or b==a[:len(b)]:_refuse()


def _valid_root_identity(identity):
    return (type(identity) is tuple and len(identity)==3
            and all(type(x) is int and 0<=x<=0xffffffff for x in identity)
            and identity[0]>0 and bool(identity[1] or identity[2]))


class _RootBoundReadStore(_NativeExistingReadStore):
    """Existing-only native store with handle-verified pinned directory ID."""
    def __init__(self,folder,filename,*,root_identity=None,role=None):
        if filename not in FILES:_refuse()
        if role is not None:
            if role not in ROLES or filename not in ROLES[role][2]:_refuse()
            _role_path(folder,role)
            if root_identity is not None and not _valid_root_identity(root_identity):_refuse()
        self._role=role
        super().__init__(folder,filename)
        self._pinned_folder=self.folder
        # No creation; prove current exact owner-only directory, existing storage
        # lock and named file on the existing native handle. The file may later
        # be legitimately atomically replaced; only root identity is pinned.
        self._pinned_root=root_identity
        with self._locked(existing_only=True) as (api,root):
            identity=api.info(root,directory=True)[0]
            if not _valid_root_identity(identity):_refuse()
            if self._pinned_root is not None and self._pinned_root!=identity:_refuse()
            self._pinned_root=identity
            with api.open(self.folder/self.filename,existing_only=True) as handle:
                if not 0<api.info(handle)[1]<=LIMIT:_refuse()
    @contextmanager
    def _locked(self,lock_name='storage.lock',*,existing_only=True):
        if existing_only is not True or self.folder!=self._pinned_folder:_refuse()
        with super()._locked(lock_name,existing_only=True) as (api,root):
            current=api.info(root,directory=True)[0]
            if self._pinned_root is not None and current!=self._pinned_root:_refuse()
            yield api,root
            if api.info(root,directory=True)[0]!=self._pinned_root:_refuse()
    def read(self):
        with self._locked(existing_only=True) as (api,root):
            raw=self._read(api,self.folder/self.filename)
            if type(raw) is not bytes or not 0<len(raw)<=LIMIT:_refuse()
            return raw
    @contextmanager
    def read_set_lease(self,*others):
        """Hold one exact existing storage lock while reading one role's files.

        GPT's three files share one root and lock; do not recursively acquire
        that non-reentrant cross-process lock. No API key or path is returned.
        The trusted callback is valid only inside this context.
        """
        members=(self,*others);role=self._role
        if role not in ROLES or tuple(m.filename for m in members)!=ROLES[role][2]:_refuse()
        if any(type(m) is not _RootBoundReadStore or m._role!=role or m.folder!=self.folder
               or m._pinned_root!=self._pinned_root for m in members):_refuse()
        if not _valid_root_identity(self._pinned_root):_refuse()
        with self._locked(existing_only=True) as (api,root):
            active=True
            def read():
                if not active or api.info(root,directory=True)[0]!=self._pinned_root:_refuse()
                out=[]
                for member in members:
                    path=self.folder/member.filename
                    # OPEN_EXISTING, exact owner-only file, one link. The
                    # native API checks identity/ACL on each opened handle.
                    with api.open(path,existing_only=True) as handle:
                        before=api.info(handle)
                        if not 0<before[1]<=LIMIT:_refuse()
                        data=api.read(handle)
                        with api.open(path,existing_only=True) as check:
                            if api.info(handle)!=before or api.info(check)!=before:_refuse()
                        if type(data) is not bytes or len(data)!=before[1]:_refuse()
                        out.append(data)
                if api.info(root,directory=True)[0]!=self._pinned_root:_refuse()
                return tuple(out)
            try:yield read
            finally:active=False
    def compare_exchange(self,*args,**kwargs):_refuse()
    @contextmanager
    def refresh_lease(self,slot):
        if self.filename!='profiles.bin' or type(slot) is not int or not 1<=slot<=5:_refuse()
        with self._locked('refresh-'+str(slot)+'.lock',existing_only=True):yield
    @contextmanager
    def usage_lease(self):
        if self.filename!='siwc-usage.bin':_refuse()
        # Acquire existing provider-wide exclusion without creating, writing or
        # resetting anything. A busy or absent lock is unavailable, not ready.
        with self._locked('siwc-usage.lock',existing_only=True):yield


def _exact_paths(gpt_folder,gemini_folder):
    """Strict raw Windows path parsing, no renderer-controlled paths or aliases."""
    if type(gpt_folder) is not str or type(gemini_folder) is not str:_refuse()
    gpt,gemini=_root_path(gpt_folder),_root_path(gemini_folder)
    if (gpt.name!='protected-account-store' or not re.fullmatch(r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',gpt.parent.name)
        or gemini.name!='protected-gemini-store' or not re.fullmatch(r'hover-siwc-isolated-gemini-[A-Za-z0-9-]{1,64}',gemini.parent.name)):_refuse()
    # Refuse same/nested roots lexically as well as requiring independently
    # verified distinct native directory identities.
    a,b=tuple(x.casefold() for x in gpt.parts),tuple(x.casefold() for x in gemini.parts)
    if a==b[:len(a)] or b==a[:len(b)]:_refuse()
    return gpt,gemini


def _exact_triple_paths(gpt_folder,gemini_folder,claude_folder):
    if any(type(value) is not str for value in (gpt_folder,gemini_folder,claude_folder)):_refuse()
    paths=tuple(_role_path(p,role) for p,role in zip((gpt_folder,gemini_folder,claude_folder),TRIPLE_PROVIDERS))
    _distinct_paths(paths)
    return paths


@dataclass(frozen=True)
class _ReviewSources:
    installation:object
    profiles:object
    usage:object
    gemini:object
    gpt_protector:object
    gemini_protector:object


@dataclass(frozen=True)
class _TripleReviewSources:
    installation:object
    profiles:object
    usage:object
    gemini:object
    claude:object
    gpt_protector:object
    gemini_protector:object
    claude_protector:object


class _FrozenSnapshot:
    """In-memory exact ciphertext from one bounded read, no mutation method."""
    def __init__(self,raw):
        if type(raw) is not bytes or not 0<len(raw)<=LIMIT:_refuse()
        self._raw=raw
    def read(self):return self._raw
    def compare_exchange(self,*args,**kwargs):_refuse()


def _capture(sources):
    # Never treat missing files as an empty/ready installation.
    result=tuple(store.read() for store in (sources.installation,sources.profiles,sources.usage,sources.gemini))
    if len(result)!=4 or any(type(raw) is not bytes or not 0<len(raw)<=LIMIT for raw in result):_refuse()
    return result


def _summarize_gpt(raw,protector,now):
    install,profile,usage=map(_FrozenSnapshot,raw)
    enrollment=_InstallationRecords(install,protector)
    _,data=enrollment._read()
    if data is None:_refuse()
    host=data['host']
    vault=_ProtectedSlotRecords(host,protector,profile)
    pause=_ProtectedUsagePause(host,usage,protector).status()
    if pause.state not in USAGE:_refuse()
    gpt=[];registered=[]
    states=vault.status(now)
    if len(states)!=5:_refuse()
    for slot,row in enumerate(states,1):
        if type(row) is not SlotStatus or row.slot!=slot:_refuse()
        binding=vault.load_registration(slot);pending=enrollment.get_pending(slot)
        if row.registered!=(binding is not None) or (pending is not None and binding is not None and pending!=binding.client_id):_refuse()
        if row.registered:registered.append(slot)
        if row.revocation_pending:state='revocation_pending'
        elif row.renewal_quarantined:state='renewal_quarantined'
        elif row.saved:state='access_expired' if row.access_expired else 'local_record_saved'
        elif row.registered:state='registered_signed_out'
        elif pending:state='registration_pending'
        else:state='empty'
        gpt.append({'slot':slot,'record_state':state,'stored_plan_scope':row.saved and row.plan_scope_granted})
    return registered,{'provider':'gpt','usage_state':pause.state,'slots':gpt}


def _summarize_api(raw,protector,role,*,require_role=False):
    if role not in ('gemini','claude'):_refuse()
    api=ProtectedAPIProfiles(_FrozenSnapshot(raw),protector)
    _,record=api._read()
    slots=record["slots"]
    # The v1 API envelope has no authenticated root-role field. A nonempty
    # validated provider-specific slot/tombstone is required in triple mode;
    # an empty envelope or copied other-provider record cannot prove its role.
    if (require_role and not slots) or any(not key.startswith(role+':') for key in slots):_refuse()
    rows=[]
    for slot in range(1,6):
        # One validated frozen envelope is sufficient; do not repeatedly
        # decrypt the same key records merely for redacted metadata.
        m=api._meta(role,slot,slots.get(role+':'+str(slot),{}))
        if type(m) is not SlotMetadata or (m.provider,m.slot)!=(role,slot):_refuse()
        rows.append({'slot':slot,'record_state':'local_key_saved' if m.saved else 'no_local_key','stored_plan_scope':False})
    # Internal equality checks only. Never expose keys, bindings or revisions.
    keys={r['key'] for r in slots.values() if 'key' in r} if require_role else set()
    bindings={r['binding'] for r in slots.values() if 'binding' in r} if require_role else set()
    return {'provider':role,'usage_state':'unverified','slots':rows},keys,bindings


def _summarize(raw,sources,now):
    registered,gpt=_summarize_gpt(raw[:3],sources.gpt_protector,now)
    gemini,_,_=_summarize_api(raw[3],sources.gemini_protector,'gemini')
    return registered,[gpt,gemini]


def _checked_set(read,count,stopped):
    if stopped():_refuse()
    result=read()
    if (stopped() or type(result) is not tuple or len(result)!=count or
        any(type(raw) is not bytes or not 0<len(raw)<=LIMIT for raw in result)):_refuse()
    return result


def _triple_rows(sources,stopped,clock):
    """One coherent read-only snapshot holding all three role storage locks."""
    # Shared usage before refresh, as in dispatch. First identify registered
    # slots under a short exact GPT storage snapshot; never create a lease.
    with ExitStack() as stack:
        stack.enter_context(sources.usage.usage_lease())
        with sources.installation.read_set_lease(sources.profiles,sources.usage) as read:
            initial=_checked_set(read,3,stopped)
            registered,_=_summarize_gpt(initial,sources.gpt_protector,int(clock()))
        for slot in registered:
            if stopped():_refuse()
            stack.enter_context(sources.profiles.refresh_lease(slot))
        if stopped():_refuse()
        gpt_read=stack.enter_context(sources.installation.read_set_lease(sources.profiles,sources.usage))
        if stopped():_refuse()
        gemini_read=stack.enter_context(sources.gemini.read_set_lease())
        if stopped():_refuse()
        claude_read=stack.enter_context(sources.claude.read_set_lease())
        gpt_raw=_checked_set(gpt_read,3,stopped)
        if gpt_raw!=initial:_refuse()
        gemini_raw=_checked_set(gemini_read,1,stopped)
        claude_raw=_checked_set(claude_read,1,stopped)
        reg,gpt=_summarize_gpt(gpt_raw,sources.gpt_protector,int(clock()))
        if reg!=registered or stopped():_refuse()
        gemini,gkeys,gbind=_summarize_api(gemini_raw[0],sources.gemini_protector,'gemini',require_role=True)
        if stopped():_refuse()
        claude,ckeys,cbind=_summarize_api(claude_raw[0],sources.claude_protector,'claude',require_role=True)
        if gkeys&ckeys or gbind&cbind or stopped():_refuse()
        # Re-read exact ciphertext with the same three storage locks still
        # held. A changed snapshot or inability to release/verify any handle
        # produces whole-review unavailability, not a partial table or retry.
        if (_checked_set(gpt_read,3,stopped)!=gpt_raw or
            _checked_set(gemini_read,1,stopped)!=gemini_raw or
            _checked_set(claude_read,1,stopped)!=claude_raw):_refuse()
        _,gpt=_summarize_gpt(gpt_raw,sources.gpt_protector,int(clock()))
        if stopped():_refuse()
        rows=[gpt,gemini,claude]
    if stopped():_refuse()
    return rows


def _check_native_triple(sources):
    from localfirst_dpapi_fixture import _DPAPICandidate
    stores=(sources.installation,sources.profiles,sources.usage,sources.gemini,sources.claude)
    if any(type(s) is not _RootBoundReadStore for s in stores):_refuse()
    if tuple(s.filename for s in stores)!=(*FILES,FILES[-1]):_refuse()
    if tuple(s._role for s in stores)!=('gpt','gpt','gpt','gemini','claude'):_refuse()
    if any(not _valid_root_identity(s._pinned_root) or s.folder!=s._pinned_folder for s in stores):_refuse()
    if any(s._pinned_root!=stores[0]._pinned_root or s.folder!=stores[0].folder for s in stores[1:3]):_refuse()
    if len({stores[i]._pinned_root for i in (0,3,4)})!=3:_refuse()
    _distinct_paths(tuple(_role_path(stores[i].folder,stores[i]._role) for i in (0,3,4)))
    if any(type(p) is not _DPAPICandidate for p in (sources.gpt_protector,sources.gemini_protector,sources.claude_protector)):_refuse()


class ProtectedAccountRecordReview:
    """One exact read-only review; no partially available result or active route."""
    def __init__(self,reader,*,fixture_only,clock=time.time,providers=PAIR_PROVIDERS):
        if not callable(reader) or type(fixture_only) is not bool or providers not in (PAIR_PROVIDERS,TRIPLE_PROVIDERS):_refuse()
        self._reader=reader;self._fixture=fixture_only;self._clock=clock;self._lock=threading.Lock();self._providers=providers
    def capability(self):
        result={'fixture_only':self._fixture}
        if self._providers==TRIPLE_PROVIDERS:result['providers']=list(TRIPLE_PROVIDERS)
        return result
    def _result(self,rows=None):
        return dict(schema=1,state='available' if rows is not None else 'unavailable',
                   fixture_only=self._fixture,live_enabled=False,inference_verified=False,
                   active=False,provider_requests=0,providers=rows if rows is not None else [])
    def inspect(self,data,stopped):
        # Single exact explicit operation; no root/name/slot/credential fields.
        if type(data) is not dict or set(data)!={'inspect'} or data['inspect'] is not True or stopped():return self._result()
        if not self._lock.acquire(False):return self._result()
        try:
            sources=self._reader()
            if self._providers==TRIPLE_PROVIDERS:
                if type(sources) is not _TripleReviewSources or stopped():return self._result()
                if not self._fixture:_check_native_triple(sources)
                rows=_triple_rows(sources,stopped,self._clock)
                if stopped():return self._result()
                return self._result(rows)
            if type(sources) is not _ReviewSources or stopped():return self._result()
            if not self._fixture:
                stores=(sources.installation,sources.profiles,sources.usage,sources.gemini)
                if any(type(store) is not _RootBoundReadStore for store in stores):return self._result()
                if tuple(store.filename for store in stores)!=FILES:return self._result()
                if not stores[0]._pinned_root or not stores[3]._pinned_root or stores[0]._pinned_root==stores[3]._pinned_root or any(store._pinned_root!=stores[0]._pinned_root for store in stores[:3]):return self._result()
                # Factory's DPAPI objects are trusted backend construction only.
                from localfirst_dpapi_fixture import _DPAPICandidate
                if type(sources.gpt_protector) is not _DPAPICandidate or type(sources.gemini_protector) is not _DPAPICandidate:return self._result()
            # Dispatch takes provider usage lease before selected refresh
            # lease; follow same ordering. Registered slots only, in order.
            # Native opens are non-waiting and existing-only.
            with ExitStack() as stack:
                stack.enter_context(sources.usage.usage_lease())
                raw=_capture(sources)
                now=int(self._clock())
                registered,rows=_summarize(raw,sources,now)
                for slot in registered:
                    if stopped():return self._result()
                    stack.enter_context(sources.profiles.refresh_lease(slot))
                if stopped() or _capture(sources)!=raw:return self._result()
                # Re-evaluate expiration using current time, same exact bytes.
                _,rows=_summarize(raw,sources,int(self._clock()))
                if stopped() or _capture(sources)!=raw:return self._result()
            if stopped():return self._result()
            return self._result(rows)
        except Exception:return self._result()
        finally:self._lock.release()


def native_existing_account_review(gpt_folder,gemini_folder,*,operator_confirmed=False):
    """Candidate for a separately authorized exact native read-only review.

    No discovery/default paths or new root. Requires existing native DPAPI
    owner-only files/locks and independently distinct verified folder IDs.
    Never invoke this function as a live account activation path.
    """
    if sys.platform!='win32' or operator_confirmed is not True:_refuse()
    gpt,gemini=_exact_paths(gpt_folder,gemini_folder)
    from localfirst_dpapi_fixture import _DPAPICandidate
    a=_RootBoundReadStore(gpt,'installation.bin')
    b=_RootBoundReadStore(gpt,'profiles.bin',root_identity=a._pinned_root)
    c=_RootBoundReadStore(gpt,'siwc-usage.bin',root_identity=a._pinned_root)
    d=_RootBoundReadStore(gemini,'api-profiles.bin')
    if a._pinned_root==d._pinned_root:_refuse()
    sources=_ReviewSources(a,b,c,d,_DPAPICandidate(),_DPAPICandidate())
    return ProtectedAccountRecordReview(lambda:sources,fixture_only=False)

def native_existing_triple_account_review(gpt_folder,gemini_folder,claude_folder,*,operator_confirmed=False):
    """Explicit three existing role-named stores. No creation or enrollment.

    No known actual Claude root is assumed. If the owner has no separately
    supported existing developer-key store in this exact format, refuse.
    """
    if sys.platform!='win32' or operator_confirmed is not True:_refuse()
    gpt,gemini,claude=_exact_triple_paths(gpt_folder,gemini_folder,claude_folder)
    from localfirst_dpapi_fixture import _DPAPICandidate
    a=_RootBoundReadStore(gpt,'installation.bin',role='gpt')
    b=_RootBoundReadStore(gpt,'profiles.bin',root_identity=a._pinned_root,role='gpt')
    c=_RootBoundReadStore(gpt,'siwc-usage.bin',root_identity=a._pinned_root,role='gpt')
    d=_RootBoundReadStore(gemini,'api-profiles.bin',role='gemini')
    e=_RootBoundReadStore(claude,'api-profiles.bin',role='claude')
    sources=_TripleReviewSources(a,b,c,d,e,_DPAPICandidate(),_DPAPICandidate(),_DPAPICandidate())
    _check_native_triple(sources)
    return ProtectedAccountRecordReview(lambda:sources,fixture_only=False,providers=TRIPLE_PROVIDERS)
