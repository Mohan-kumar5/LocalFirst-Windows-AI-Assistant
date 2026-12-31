"""Selected-slot protected record inspector: no account activation or credentials."""
import time
from localfirst_siwc_vault import _ProtectedSlotRecords,SlotStatus
from localfirst_windows_vault import _InstallationRecords,_NativeExistingReadStore
from localfirst_siwc_usage import _ProtectedUsagePause
from localfirst_dpapi_fixture import _DPAPICandidate

_STATES={'empty','registration_pending','registered_signed_out','local_record_saved',
         'access_expired','renewal_quarantined','revocation_pending','unavailable'}
_USAGE={'uninitialized','ready','pending','limit','unavailable','uncertain'}

class SIWCEnrollmentStatus:
    def __init__(self,reader,*,fixture_only,clock=time.time):
        if not callable(reader) or type(fixture_only) is not bool:raise ValueError('Trusted reader required')
        self._reader=reader;self._fixture=fixture_only;self._clock=clock
    def _result(self,slot,state='unavailable',scope=False,usage='unavailable'):
        return dict(schema=1,slot=slot,state=state,stored_plan_scope=scope,usage_state=usage,
                  fixture_only=self._fixture,live_enabled=False,inference_verified=False,active=False,provider_requests=0)
    def inspect(self,data,stopped):
        slot=data.get('slot') if type(data) is dict else None
        if (type(data) is not dict or set(data)!={'slot'} or type(slot) is not int or not 1<=slot<=5):
            return self._result(None)
        if stopped():return self._result(slot)
        try:
            enrollment,vault,usage=self._reader()
            if (type(enrollment) is not _InstallationRecords or type(vault) is not _ProtectedSlotRecords
                    or type(usage) is not _ProtectedUsagePause):return self._result(slot)
            # Read only the requested slot's registration flags, revision and
            # pending ID inside backend. Never expose them in JSON.
            def selected():
                row=vault.status(int(self._clock()))[slot-1]
                if type(row) is not SlotStatus or row.slot!=slot:raise ValueError()
                return row,vault.load_registration(slot),enrollment.get_pending(slot)
            before=selected()
            def summarize(current):
                r,binding,pending=current
                if (r.registered!=(binding is not None) or (pending is not None and binding is not None and pending!=binding.client_id)):
                    raise ValueError()
                if r.revocation_pending:state='revocation_pending'
                elif r.renewal_quarantined:state='renewal_quarantined'
                elif r.saved:state='access_expired' if r.access_expired else 'local_record_saved'
                elif r.registered:state='registered_signed_out'
                elif pending:state='registration_pending'
                else:state='empty'
                u=usage.status()
                if u.state not in _USAGE:raise ValueError()
                if stopped() or selected()!=current or usage.status()!=u:return self._result(slot)
                return self._result(slot,state,r.saved and r.plan_scope_granted,u.state)
            # A completed registration must have a selected per-slot lease
            # already created by the actual native exchange. If busy/missing,
            # never present a prior access record as current.
            if before[0].registered:
                with vault.refresh_lease(slot):
                    current=selected()
                    if current!=before:return self._result(slot)
                    return summarize(current)
            return summarize(before)
        except Exception:return self._result(slot)

def _native_existing_reader(folder):
    # Only the trusted isolated launcher creates this closure. No renderer
    # path, no automatic initialization, no provider transport.
    from pathlib import Path
    import re,sys
    p=Path(folder)
    if (sys.platform!='win32' or p.name!='protected-account-store' or not p.is_absolute()
            or not re.fullmatch(r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',p.parent.name)):
        raise ValueError('Isolated existing native reader required')
    def reader():
        protector=_DPAPICandidate()
        enrollment=_InstallationRecords(_NativeExistingReadStore(p,'installation.bin'),protector)
        _,d=enrollment._read()
        if d is None:raise ValueError('No existing installation')
        host=d['host']
        return enrollment,_ProtectedSlotRecords(host,protector,_NativeExistingReadStore(p,'profiles.bin')), _ProtectedUsagePause(host,_NativeExistingReadStore(p,'siwc-usage.bin'),protector)
    return SIWCEnrollmentStatus(reader,fixture_only=False)
