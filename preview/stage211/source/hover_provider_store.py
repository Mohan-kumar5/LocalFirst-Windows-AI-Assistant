"""Native/backend-only API credential profile candidate; never a consumer login.
No UI/HTTP route, browser bridge, live session factory, or plaintext fallback.
All actual native secret entry and inference remain disabled pending Windows
synthetic acceptance and explicit user authorization.
"""
from dataclasses import dataclass
from threading import RLock
import re
import secrets
from hover_provider_adapters import Profile, Credential, ProviderError, MODELS, _key
from localfirst_siwc_vault import AtomicSnapshotStore, Protector, _json, _encode

CONTEXT=b"Hover|Claude-Gemini|API-key-profiles|v1"
MAX_CLEAR=32768
MAX_SEALED=131072
MAX_REV=2**53-1

def _fail():
    raise ProviderError("Protected API credential state unavailable or changed.") from None

def _slot(provider,slot):
    if type(provider) is not str or provider not in MODELS or type(slot) is not int or not 1<=slot<=5:
        _fail()
    return f"{provider}:{slot}"

def _revision(value):
    return type(value) is int and 0<=value<=MAX_REV

@dataclass(frozen=True)
class SlotMetadata:
    provider:str
    slot:int
    saved:bool
    selected_model:str|None
    revision:int
    # No binding, user label, account name, key, hash, or claim of authentication.
    verification:str="not-verified"
    destination:str="native backend only"

class ProtectedAPIProfiles:
    """Opaque CAS storage, strict per-slot revision, distinct DPAPI context.
    Native API keys identify developer project/workspace credentials, not verified
    human account identities. Duplicate key/binding storage is refused.
    """
    def __init__(self,store:AtomicSnapshotStore,protector:Protector):
        self._store=store;self._protector=protector;self._lock=RLock()
        self._uncertain=False

    def _read(self):
        if self._uncertain:_fail()
        try:
            raw=self._store.read()
            if raw is None:return None,{"version":1,"serial":0,"slots":{}}
            if type(raw) is not bytes or not 0<len(raw)<=MAX_SEALED:_fail()
            d=_json(self._protector.unprotect(raw,CONTEXT),MAX_CLEAR)
            if set(d)!={"version","serial","slots"} or type(d["version"]) is not int or d["version"]!=1 or not _revision(d["serial"]):_fail()
            slots=d["slots"]
            if type(slots) is not dict or len(slots)>10:_fail()
            bindings=set();keys=set();revisions=set()
            for name,r in slots.items():
                if type(name) is not str or not re.fullmatch(r"(claude|gemini):[1-5]",name) or type(r) is not dict:_fail()
                provider,slot=name.split(":");slot=int(slot)
                if "revision" not in r or not _revision(r["revision"]) or not 1<=r["revision"]<=d["serial"] or r["revision"] in revisions:_fail()
                revisions.add(r["revision"])
                if set(r)=={"revision"}:continue  # token-free tombstone
                if set(r)!={"revision","model","binding","key"}:_fail()
                p=Profile(provider,slot,r["model"],r["binding"],r["revision"])
                c=Credential(provider,slot,p.binding,p.revision,r["key"])
                _key(c,p)
                if p.binding in bindings or c.key in keys:_fail()
                bindings.add(p.binding);keys.add(c.key)
            if bool(slots)!=bool(d["serial"]) or (revisions and max(revisions)!=d["serial"]):_fail()
            return raw,d
        except Exception:_fail()

    def _commit(self,raw,d):
        try:
            data=_encode(d);sealed=self._protector.protect(data,CONTEXT)
            if not 0<len(data)<=MAX_CLEAR or type(sealed) is not bytes or not 0<len(sealed)<=MAX_SEALED or sealed==data or self._protector.unprotect(sealed,CONTEXT)!=data:_fail()
        except Exception:_fail()
        try:
            result=self._store.compare_exchange(raw,sealed)
            if result is False:_fail()
            if result is not True:_fail()
            new_raw,new_d=self._read()
            if new_raw!=sealed or new_d!=d:_fail()
        except Exception:
            # CAS conflict and uncertain publication both require reopen, not retry.
            self._uncertain=True;_fail()

    @staticmethod
    def _meta(provider,slot,record):
        return SlotMetadata(provider,slot,"key" in record,record.get("model"),record.get("revision",0))

    def metadata(self,provider,slot):
        name=_slot(provider,slot)
        with self._lock:
            _,d=self._read()
            return self._meta(provider,slot,d["slots"].get(name,{}))

    def save_selected(self,provider,slot,model,key,*,expected_revision,authorized):
        """Explicit selected slot only. No retries, auto-rotation, or verification claim.
        A distinct binding on replace invalidates every old profile and session.
        """
        name=_slot(provider,slot)
        if authorized is not True or not _revision(expected_revision):_fail()
        with self._lock:
            raw,d=self._read()
            old=d["slots"].get(name,{})
            if old.get("revision",0)!=expected_revision or d["serial"]>=MAX_REV:_fail()
            revision=d["serial"]+1;binding=secrets.token_hex(16)
            p=Profile(provider,slot,model,binding,revision)
            _key(Credential(provider,slot,binding,revision,key),p)
            if any(r.get("key")==key for r in d["slots"].values()):_fail()
            if any(r.get("binding")==binding for r in d["slots"].values()):_fail()
            record={"revision":revision,"model":model,"binding":binding,"key":key}
            d["slots"][name]=record;d["serial"]=revision
            self._commit(raw,d)
            return self._meta(provider,slot,record)

    def selected_profile(self,provider,slot,*,expected_revision):
        name=_slot(provider,slot)
        if not _revision(expected_revision):_fail()
        with self._lock:
            _,d=self._read();r=d["slots"].get(name,{})
            if "key" not in r or r["revision"]!=expected_revision:_fail()
            return Profile(provider,slot,r["model"],r["binding"],r["revision"])

    def __call__(self,profile):
        if type(profile) is not Profile:_fail()
        name=_slot(profile.provider,profile.slot)
        with self._lock:
            _,d=self._read();r=d["slots"].get(name,{})
            if ("key" not in r or (r["model"],r["binding"],r["revision"])!=
                    (profile.model,profile.binding,profile.revision)):_fail()
            return Credential(profile.provider,profile.slot,profile.binding,profile.revision,r["key"])

    def sign_out_selected(self,provider,slot,*,expected_revision,authorized):
        """Remove selected key; no remote revoke or secure erasure claim."""
        name=_slot(provider,slot)
        if authorized is not True or not _revision(expected_revision):_fail()
        with self._lock:
            raw,d=self._read();old=d["slots"].get(name,{})
            if "key" not in old or old["revision"]!=expected_revision or d["serial"]>=MAX_REV:_fail()
            r={"revision":d["serial"]+1}
            d["serial"]=r["revision"];d["slots"][name]=r
            self._commit(raw,d)
            return self._meta(provider,slot,r)

def _open_native_candidate(folder):
    """Trusted native candidate only, NOT open_native_provider_store/live routes."""
    from localfirst_windows_vault import _NativeStore
    from localfirst_dpapi_fixture import _DPAPICandidate
    return ProtectedAPIProfiles(_NativeStore(folder,"api-profiles.bin"),_DPAPICandidate())

def synthetic_storage_self_test(folder):
    """Only new isolated folder, fixed synthetic keys; no live key input."""
    from pathlib import Path
    p=Path(folder)
    if p.exists() or not p.parent.is_dir() or not p.name.startswith("hover-api-dpapi-synthetic-"):_fail()
    s=_open_native_candidate(folder)
    m=s.save_selected("claude",1,"claude-sonnet-5-6","synthetic-only-key-claude-one",expected_revision=0,authorized=True)
    g=s.save_selected("gemini",1,"gemini-4-neon","synthetic-only-key-gemini-one",expected_revision=0,authorized=True)
    s=_open_native_candidate(folder)
    profile=s.selected_profile("claude",1,expected_revision=m.revision)
    if s(profile).key!="synthetic-only-key-claude-one" or s.metadata("gemini",1)!=g:_fail()
    signed=s.sign_out_selected("claude",1,expected_revision=m.revision,authorized=True)
    s=_open_native_candidate(folder)
    if s.metadata("claude",1)!=signed or signed.saved or s.metadata("gemini",1)!=g:_fail()
    try:s(profile)
    except ProviderError:pass
    else:_fail()
    return {"two_provider_restart":True,"selected_signout_restart":True,
            "old_binding_refused":True,"live_inference_enabled":False}
