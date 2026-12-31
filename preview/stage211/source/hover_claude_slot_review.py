"""Selected Claude developer-key record review, injected synthetic store only.

No CLI launch, consumer sign-in, credential entry/output, inference, usage
reset, network, account mutation or real native vault access.
"""
import secrets
import time
from threading import RLock
from hover_provider_store import ProtectedAPIProfiles

class ClaudeSlotReview:
    """Existing dummy store, one explicit selected-slot read, no writes."""
    def __init__(self,store,*,fixture_only=True,clock=time.monotonic):
        from localfirst_windows_vault import _NativeStore
        from localfirst_dpapi_fixture import _DPAPICandidate
        if (fixture_only is not True or type(store) is not ProtectedAPIProfiles
            or isinstance(store._store,_NativeStore) or isinstance(store._protector,_DPAPICandidate)):
            raise ValueError("Only isolated synthetic Claude record review is enabled.")
        self._store=store;self._fixture=True;self._clock=clock
        self._lock=RLock();self._worker=None
        self._ticket=None;self._slot=None;self._state="idle";self._deadline=0

    def _view(self,ok=True):
        return dict(schema=1,ok=ok,fixture_only=True,state=self._state if ok else "refused",
                    slot=self._slot if ok else None,ticket=self._ticket if ok else None,
                    identity_verified=False,billing_verified=False,models_verified=False,
                    usage_state="unverified",inference_enabled=False,active_model=None,
                    read_only=True)

    def cancel(self):
        with self._lock:
            self._ticket=None;self._slot=None;self._state="cancelled";self._deadline=0

    def dispatch(self,data,stopped):
        if type(data) is not dict or not callable(stopped):return self._view(False)
        with self._lock:
            if stopped():self.cancel();return self._view(False)
            op=data.get("op")
            if op=="prepare" and set(data)=={"op","provider","slot"}:
                slot=data["slot"]
                if (data["provider"]!="claude" or type(slot) is not int or not 1<=slot<=5
                    or self._state=="prepared"):return self._view(False)
                self._slot=slot;self._ticket=secrets.token_urlsafe(24)
                self._state="prepared";self._deadline=self._clock()+120
                return self._view()
            if (type(data.get("slot")) is not int or data["slot"]!=self._slot
                or type(data.get("ticket")) is not str or data["ticket"]!=self._ticket
                or self._state!="prepared"):return self._view(False)
            if self._clock()>=self._deadline:self.cancel();return self._view(False)
            if op=="cancel" and set(data)=={"op","slot","ticket"}:
                self.cancel();return self._view()
            if op=="status" and set(data)=={"op","slot","ticket"}:return self._view()
            if op!="inspect" or set(data)!={"op","slot","ticket","confirmed"} or data["confirmed"] is not True:return self._view(False)
            # A dedicated store is required. No user path, no remote identity
            # inference, no creation of empty storage, no key in output.
            try:
                with self._store._lock:
                    raw,records=self._store._read()
                    if raw is None or any(not k.startswith("claude:") for k in records["slots"]):
                        raise ValueError()
                    saved="key" in records["slots"].get("claude:"+str(self._slot),{})
                    if stopped() or self._clock()>=self._deadline:raise ValueError()
                    if self._store._read()[0]!=raw:raise ValueError()
                if stopped() or self._clock()>=self._deadline:raise ValueError()
                self._state="record_saved" if saved else "no_local_key"
            except Exception:self._state="failed"
            return self._view()
