"""Isolated user-owned Claude Console developer-key storage candidate only."""
import sys,re
from pathlib import Path
from hover_gemini_account_ui import GeminiAccountUIBridge,_native_dialog
from hover_native_provider_enrollment import EnrollmentController
from hover_provider_store import ProtectedAPIProfiles,ProviderError

MODEL="claude-sonnet-5-6"
KEY_PAGE="https://platform.claude.com/keys/api-keys"

class ClaudeOnlyProfiles(ProtectedAPIProfiles):
    def _read(self):
        raw,record=super()._read()
        if any(not name.startswith("claude:") for name in record["slots"]):
            raise ProviderError("Wrong dedicated Claude store role.")
        return raw,record

class ClaudeAccountUIBridge(GeminiAccountUIBridge):
    provider="claude"
    model=MODEL
    key_page=KEY_PAGE
    def __init__(self,backend,opener,dialog,*,fixture_only,clock=None,existing_reader=None,existing_only=False):
        import time
        super().__init__(backend,opener,dialog,fixture_only=fixture_only,clock=time.monotonic if clock is None else clock)
        if type(existing_only) is not bool or (existing_reader is not None and not callable(existing_reader)) or (existing_only and existing_reader is None):raise ValueError("Invalid existing-only reader")
        self._existing_reader=existing_reader
        self._existing_only=existing_only
        self.purposes=("inspect",) if existing_only else ("save","remove","inspect") if existing_reader is not None else ("save","remove")
    def capability(self):
        result={"fixture_only":self._fixture}
        if self._existing_reader is not None:result["inspect_existing"]=True
        if self._existing_only:result["existing_only"]=True
        return result
    def _begin(self,slot,purpose,epoch,stopped):
        if purpose!="inspect":return super()._begin(slot,purpose,epoch,stopped)
        active=lambda:self._active(epoch,stopped)
        try:
            if not active():return
            saved=self._existing_reader(slot,active)
            if type(saved) is not bool:raise ValueError("Existing record unavailable")
            with self._lock:
                if active():self._state="record_saved" if saved else "no_local_key"
        except Exception:
            with self._lock:
                if active():self._state="failed"
    def _cost_ack(self,free_project,cost_reviewed):
        return free_project is False and cost_reviewed is True
    def _view(self,ok=True):
        return {**super()._view(ok),"identity_verified":False,"models_verified":False}
    def _refuse(self):
        return {**super()._refuse(),"identity_verified":False,"models_verified":False}

def inspect_existing_claude_store(store,protector,slot,active):
    """Read and recheck a bounded role-validated existing snapshot under lease."""
    from hover_account_record_review import _summarize_api
    if type(slot) is not int or not 1<=slot<=5 or not active():raise ValueError("Invalid selected review")
    with store.read_set_lease() as read:
        first=read()
        if type(first) is not tuple or len(first)!=1 or type(first[0]) is not bytes or not active():raise ValueError("Existing record unavailable")
        summary,_,_=_summarize_api(first[0],protector,"claude",require_role=True)
        if not active() or read()!=first or not active():raise ValueError("Changed existing record")
        saved=summary["slots"][slot-1]["record_state"]=="local_key_saved"
    if not active():raise ValueError("Cancelled")
    return saved

def native_claude_account_ui(root,*,existing_only=False):
    p=Path(root)
    if sys.platform!="win32" or not p.is_absolute() or not re.fullmatch(r"hover-siwc-isolated-claude-[A-Za-z0-9-]{1,64}",p.name):
        raise ValueError("Dedicated isolated Claude account root required")
    def backend(active):
        from hover_provider_store import synthetic_storage_self_test,_open_native_candidate
        from uuid import uuid4
        if not active():raise ValueError("Cancelled")
        proof=synthetic_storage_self_test(p/("hover-api-dpapi-synthetic-"+uuid4().hex))
        if proof!={"two_provider_restart":True,"selected_signout_restart":True,"old_binding_refused":True,"live_inference_enabled":False} or not active():
            raise ValueError("Protected storage unavailable")
        candidate=_open_native_candidate(p/"protected-claude-store")
        return EnrollmentController(ClaudeOnlyProfiles(candidate._store,candidate._protector),lambda provider,slot:provider=="claude" and active())
    def opener(url):
        import os
        if url!=KEY_PAGE:raise ValueError("Invalid official destination")
        os.startfile(KEY_PAGE,"open");return True
    pinned=[None]
    def existing_reader(slot,active):
        from hover_account_record_review import _RootBoundReadStore
        from localfirst_dpapi_fixture import _DPAPICandidate
        if not active():raise ValueError("Cancelled")
        store=_RootBoundReadStore(str(p/"protected-claude-store"),"api-profiles.bin",role="claude",root_identity=pinned[0])
        if not active():raise ValueError("Cancelled")
        saved=inspect_existing_claude_store(store,_DPAPICandidate(),slot,active)
        if not active():raise ValueError("Cancelled")
        pinned[0]=store._pinned_root
        return saved
    return ClaudeAccountUIBridge(backend,opener,_native_dialog,fixture_only=False,existing_reader=existing_reader,existing_only=existing_only)
