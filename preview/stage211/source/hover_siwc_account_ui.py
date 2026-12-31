"""Isolated selected-slot account UI; no default production activation."""
import secrets,threading,time,sys,re
from pathlib import Path
from localfirst_siwc_coordinator import _ReviewedManualFlowCandidate

class SIWCAccountUIBridge:
    def __init__(self,backend,*,fixture_only,handoff=None,clock=time.monotonic):
        if (not callable(backend) or type(fixture_only) is not bool or fixture_only!=callable(handoff)):
            raise ValueError('Exact trusted account UI backend required')
        self._backend=backend;self._fixture=fixture_only;self._handoff=handoff;self._clock=clock
        self._lock=threading.RLock();self._epoch=0;self._ticket=None;self._slot=None;self._state='idle'
        self._deadline=0;self._flow=None;self._worker=None;self._review_required=False
    def _view(self,ok=True):
        return dict(schema=1,ok=ok,fixture_only=self._fixture,state=self._state,slot=self._slot,ticket=self._ticket,
                    inference_enabled=False,active_model=None)
    def _refuse(self):
        return dict(schema=1,ok=False,fixture_only=self._fixture,state='refused',slot=None,ticket=None,
                    inference_enabled=False,active_model=None)
    def _active(self,epoch,stopped):
        return self._epoch==epoch and not stopped() and self._clock()<self._deadline
    def capability(self):
        with self._lock:
            return {"fixture_only":self._fixture,**({"cleanup_unconfirmed":True} if self._review_required else {})}
    def _cleanup_flow(self,flow):
        if flow is None:return True
        try:
            flow.cancel()
            return True
        except Exception:
            # Never erase a cleanup uncertainty after Stop, expiry, another
            # slot or a late worker. Details may contain private data.
            with self._lock:self._review_required=True
            return False
    def cancel(self):
        with self._lock:
            self._epoch+=1;epoch=self._epoch;flow=self._flow;self._flow=None;self._ticket=None;self._slot=None;self._state='cancelled'
        self._cleanup_flow(flow)
        with self._lock:
            if self._epoch==epoch and self._review_required:self._state='cleanup_unconfirmed'
    def _launch(self,slot,epoch,stopped):
        flow=None;handed_off=False
        try:
            active=lambda:self._active(epoch,stopped)
            if not active():return
            flow=self._backend(slot,active)
            if (type(flow) is not _ReviewedManualFlowCandidate or flow._fixture_transport!=self._fixture
                    or (not self._fixture and not getattr(flow,'_native_operator_prepared',False))):
                raise ValueError('Trusted backend mismatch')
            with self._lock:
                if not active():return
                self._flow=flow
                start=flow.begin(slot,confirmed=True,plan_permission_confirmed=True)
            def fixture_open(url):
                if url!=start.authorization_url:return False
                self._handoff(start);return True
            flow.request_browser_handoff(start,confirmed=True,plan_permission_confirmed=True,
                _fixture_opener=fixture_open if self._fixture else None,active=active)
            with self._lock:
                if active():self._state='browser_requested';handed_off=True
        except Exception:pass
        finally:
            if not handed_off:
                cleaned=self._cleanup_flow(flow)
                with self._lock:
                    if self._epoch==epoch:
                        self._state='failed' if cleaned and not self._review_required else 'cleanup_unconfirmed'
                        self._flow=None
    def _finish(self,flow,epoch,stopped):
        result=None
        try:
            if not self._active(epoch,stopped):return
            result=flow.finish()
        except Exception:pass
        finally:
            # Publishing saved/failed before this cleanup returned could
            # falsely signal terminal readiness or permit cross-provider
            # replacement after a cleanup exception killed this worker.
            if result=='fixture_record_saved_enrollment_cleanup_pending':
                with self._lock:self._review_required=True
            self._cleanup_flow(flow)
            with self._lock:
                if self._epoch==epoch:
                    self._flow=None
                    if self._active(epoch,stopped):
                        if result in ('fixture_record_saved','fixture_record_saved_enrollment_cleanup_pending'):
                            self._state='saved_review_required' if self._review_required else 'saved'
                        else:self._state='cleanup_unconfirmed' if self._review_required else 'failed'
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self._refuse()
        op=d.get('op')
        with self._lock:
            if stopped():self.cancel();return self._refuse()
            if op=='prepare' and set(d)=={'op','provider','slot'}:
                slot=d['slot']
                if (self._review_required or d['provider']!='gpt' or type(slot) is not int or not 1<=slot<=5
                        or (self._worker is not None and self._worker.is_alive())
                        or self._state in ('preparing','browser_requested','callback_ready','verifying')):return self._refuse()
                self._epoch+=1;self._ticket=secrets.token_urlsafe(24);self._slot=slot;self._deadline=self._clock()+60;self._state='prepared'
                return self._view()
            if (type(d.get('ticket')) is not str or d['ticket']!=self._ticket
                    or type(d.get('slot')) is not int or d['slot']!=self._slot):return self._refuse()
            if op=='cancel' and set(d)=={'op','slot','ticket'}:
                self.cancel();return self._view()
            if self._state not in ('saved','saved_review_required','cleanup_unconfirmed','failed','cancelled','expired') and self._clock()>=self._deadline:
                # Bound terminal receipt to the matched slot; invalidate first.
                slot,ticket=self._slot,self._ticket
                self.cancel();self._state='cleanup_unconfirmed' if self._review_required else 'expired'
                return dict(self._view(),slot=slot,ticket=ticket)
            if op=='begin' and set(d)=={'op','slot','ticket','confirmed','plan_consent'}:
                if self._state!='prepared' or d['confirmed'] is not True or d['plan_consent'] is not True:return self._refuse()
                self._state='preparing';self._deadline=self._clock()+300
                self._worker=threading.Thread(target=self._launch,args=(self._slot,self._epoch,stopped),daemon=True)
                self._worker.start();return self._view()
            if op=='status' and set(d)=={'op','slot','ticket'}:
                if self._state=='browser_requested' and self._flow is not None:
                    pending=self._flow.pending_status()
                    if pending=='callback_received':self._state='callback_ready'
                    elif pending!='waiting':
                        self._cleanup_flow(self._flow);self._flow=None
                        self._state='cleanup_unconfirmed' if self._review_required else 'failed'
                return self._view()
            if op=='finish' and set(d)=={'op','slot','ticket','confirmed'}:
                if (self._state!='callback_ready' or d['confirmed'] is not True or self._flow is None
                        or self._flow.pending_status()!='callback_received'):return self._refuse()
                self._state='verifying'
                self._worker=threading.Thread(target=self._finish,args=(self._flow,self._epoch,stopped),daemon=True)
                self._worker.start();return self._view()
            return self._refuse()

def native_account_ui(root):
    # Trusted launcher only: no renderer path, isolated UI root distinct from
    # previous terminal test roots. Never open existing pending usage for a
    # new enrollment; do not reset or switch around provider uncertainty.
    p=Path(root)
    if sys.platform!='win32' or not p.is_absolute() or not re.fullmatch(r'hover-siwc-isolated-ui-[A-Za-z0-9-]{1,70}',p.name):
        raise ValueError('Dedicated isolated account UI root required')
    folder=p/'protected-account-store'
    def backend(slot,active):
        from localfirst_siwc_coordinator import _prepare_native_operator_candidate
        if not active():raise ValueError('Cancelled')
        if folder.exists():
            from localfirst_windows_vault import _NativeExistingReadStore,_InstallationRecords
            from localfirst_dpapi_fixture import _DPAPICandidate
            from localfirst_siwc_usage import _ProtectedUsagePause
            protector=_DPAPICandidate()
            _,d=_InstallationRecords(_NativeExistingReadStore(folder,'installation.bin'),protector)._read()
            if d is None or _ProtectedUsagePause(d['host'],_NativeExistingReadStore(folder,'siwc-usage.bin'),protector).status().state!='ready':
                raise ValueError('Protected usage unavailable; no new authorization')
        if not active():raise ValueError('Cancelled')
        return _prepare_native_operator_candidate(folder,slot=slot,operator_confirmed=True,active=active)
    return SIWCAccountUIBridge(backend,fixture_only=False)
