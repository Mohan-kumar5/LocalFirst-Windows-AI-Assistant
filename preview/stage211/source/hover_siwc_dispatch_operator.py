"""Isolated explicitly selected enrollment-to-one-text operator pilot."""
import time,sys,re
from localfirst_siwc_dispatch import _SelectedDispatchCandidate,_InjectedResponsesHTTPS,_prompt
from localfirst_siwc_catalog_response import CATALOG_REFUSALS
from localfirst_siwc_issuer import ExactIssuerMetadataTransport
from localfirst_siwc_identity import _dependencies
from localfirst_siwc_vault import _ProtectedSlotRecords
from localfirst_siwc_usage import _ProtectedUsagePause

class DispatchOperatorError(ValueError):pass

class SelectedOperatorDispatch:
    """One fixed slot, exact protected revision; no switch or automatic fallback."""
    def __init__(self,vault,usage,transport,issuer,slot,*,fixture_only,clock=time.monotonic,wall_clock=time.time):
        if (type(slot) is not int or not 1<=slot<=5 or type(fixture_only) is not bool
                or type(vault) is not _ProtectedSlotRecords or type(usage) is not _ProtectedUsagePause):
            raise DispatchOperatorError('Selected account unavailable')
        import http.client
        native=(getattr(transport,'_factory',None) is http.client.HTTPSConnection)
        native_issuer=(getattr(issuer,'_connection_factory',None) is http.client.HTTPSConnection)
        if native==fixture_only or native_issuer!=native:raise DispatchOperatorError('Native and fixture transport mismatch')
        if native:
            from localfirst_windows_vault import _NativeExistingReadStore,_NativeStore
            from localfirst_dpapi_fixture import _DPAPICandidate
            if (type(vault._store) is not _NativeExistingReadStore or type(usage._store) is not _NativeStore
                    or type(vault._protector) is not _DPAPICandidate or type(usage._protector) is not _DPAPICandidate):
                raise DispatchOperatorError('Actual native protected stores required')
        self.slot=slot;self.fixture_only=fixture_only;self._vault=vault;self._usage=usage;self._clock=clock
        self._flow=_SelectedDispatchCandidate(vault,confirmed=True,transport=transport,usage_pause=usage,issuer=issuer,
                                             clock=clock,wall_clock=wall_clock)
        self._record=vault.load_registration(slot)
        if self._record is None or not self._record.signed_in or usage.status().state!='ready':
            raise DispatchOperatorError('Selected saved account or usage permission unavailable')
        self._flow.select(slot,self._record.client_id,self._record.revision,confirmed=True)
        # Check selected scope, expiry and exact protected revision before catalog.
        self._flow._current(self._flow._selection)
        self._catalog_used=False;self._send_used=False;self._catalog=()
    def catalog(self):
        if self._catalog_used:raise DispatchOperatorError('Catalog already requested')
        self._catalog_used=True
        status,models=self._flow.catalog(confirmed=True)
        if status=='catalog_fixture' and isinstance(models,tuple):self._catalog=models
        return status,models
    def send_one(self,model,prompt):
        if self._send_used or model not in self._catalog:raise DispatchOperatorError('One selected listed model required')
        self._send_used=True
        ticket=self._flow.prepare(model,prompt,confirmed=True,plan_permission_confirmed=True)
        return self._flow.dispatch(ticket,confirmed=True)
    def diagnostic(self):return self._flow.diagnostic()
    def cancel(self):self._flow.cancel()

def _native_existing_dispatch(root,slot):
    from importlib.metadata import version
    from pathlib import Path
    from localfirst_windows_vault import _NativeExistingReadStore,_NativeStore,_InstallationRecords
    from localfirst_dpapi_fixture import _DPAPICandidate
    import http.client
    p=Path(root)/'protected-account-store'
    if (sys.platform!='win32' or not p.is_absolute() or not re.fullmatch(r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',p.parent.name)):
        raise DispatchOperatorError('Isolated existing native account required')
    _dependencies()
    if version('cffi')!='2.1.1' or version('pycparser')!='3.12':raise DispatchOperatorError('Reviewed dependency stack required')
    protector=_DPAPICandidate()
    reg=_InstallationRecords(_NativeExistingReadStore(p,'installation.bin'),protector)
    _,d=reg._read()
    if d is None:raise DispatchOperatorError('Existing installation required')
    host=d['host']
    vault=_ProtectedSlotRecords(host,protector,_NativeExistingReadStore(p,'profiles.bin'))
    # Probe exact existing per-slot lock and usage state without any writes.
    with vault.refresh_lease(slot):
        if vault.load_selected(slot) is None:raise DispatchOperatorError('Existing selected authorization required')
    existing_usage=_ProtectedUsagePause(host,_NativeExistingReadStore(p,'siwc-usage.bin'),protector)
    if existing_usage.status().state!='ready':raise DispatchOperatorError('Existing initialized usage state required')
    usage=_ProtectedUsagePause(host,_NativeStore(p,'siwc-usage.bin'),protector)
    return SelectedOperatorDispatch(vault,usage,_InjectedResponsesHTTPS(connection_factory=http.client.HTTPSConnection),
                                   ExactIssuerMetadataTransport(),slot,fixture_only=False)

def _safe_terminal(text):
    # Model text is untrusted. Never allow terminal escape, C1 or bidi control.
    return ''.join(c if (c in '\n\t' or 32<=ord(c)<127 or 160<=ord(c)<=0x10FFFF and not (0xD800<=ord(c)<=0xDFFF or 0x202A<=ord(c)<=0x202E or 0x2066<=ord(c)<=0x2069)) else '\\u%04x'%ord(c) for c in text)

def _write_diagnostic(flow,write):
    trace=flow.diagnostic() if type(flow) is SelectedOperatorDispatch else None
    if not isinstance(trace,dict):
        write('Safe diagnostic: phase=operator_preflight; HTTP=not observed; request boundary=not reached; usage reservation=not attempted.')
        return
    phases={'selection','provider_usage_lease','selected_slot_lease','selected_record','usage_readiness',
            'reviewed_dependencies','issuer_metadata','signed_access_binding','pre_reservation_reread',
            'usage_reservation','transport_validation','tls_context','pre_connect_reread','connection_factory','tls_connect',
            'pre_request_recheck','request_boundary','response_headers','response_framing','bounded_body',
            'response_complete','catalog_decode','response_parser','post_response_reread','catalog_parser','usage_commit','prompt_preparation'}
    phase=trace.get('phase')
    if phase not in phases:return
    status=trace.get('http_status')
    http=str(status) if type(status) is int and 100<=status<=599 else 'not observed'
    reservation=trace.get('reservation') if trace.get('reservation') in ('not_attempted','attempted','confirmed') else 'unknown'
    commit=trace.get('usage_commit') if trace.get('usage_commit') in ('not_attempted','attempted','confirmed') else 'unknown'
    check=trace.get('active_check') if trace.get('active_check') in ('not_checked','confirmed','stale_or_cancelled','protected_reread_refused') else 'unknown'
    refusal=trace.get('refusal') if trace.get('refusal') in CATALOG_REFUSALS|{'none','deadline_expired','active_check_refused','phase_refused'} else 'unknown'
    write('Safe diagnostic: phase='+phase+'; HTTP='+http+'; request boundary='+('reached (delivery unknown)' if trace.get('request_boundary') is True else 'not reached')+
          '; bounded body='+('complete' if trace.get('response_body_complete') is True else 'not confirmed')+
          '; usage reservation='+reservation+'; final usage commit='+commit+'; selected reread='+check+'; refusal='+refusal+'.')
    if reservation in ('attempted','confirmed') and commit!='confirmed':
        write('Usage outcome uncertain. Do not reset or retry; review ChatGPT Settings > Usage and explicit recovery first.')
def run_dispatch_operator(*,root,slot,catalog_only,backend,read,write,fixture_only=False):
    if type(slot) is not int or not 1<=slot<=5 or type(catalog_only) is not bool:raise DispatchOperatorError('Select one slot')
    flow=None
    try:
        write('Selected ChatGPT slot '+str(slot)+'. Existing authorization only. No refresh or account switch.')
        write('Catalog uses selected account; plan limits and possible charges apply. No cost ceiling is guaranteed.')
        phrase='LIST CHATGPT SLOT '+str(slot)
        if read('Type '+phrase+' to request the selected model catalog: ')!=phrase:return 2
        flow=backend(root,slot)
        if type(flow) is not SelectedOperatorDispatch or flow.slot!=slot or flow.fixture_only!=fixture_only:
            raise DispatchOperatorError('Selected operator binding refused')
        status,models=flow.catalog()
        if status!='catalog_fixture' or not models:
            write('Catalog unavailable or usage paused. Review ChatGPT Settings > Usage. No retry.');_write_diagnostic(flow,write);return 1
        write(('Synthetic fixture' if fixture_only else 'Selected provider catalog')+' (visible model slugs):')
        for slug in models:write(slug)
        if catalog_only:return 0
        model=read('Enter one exact listed model slug: ')
        if model not in models:return 2
        prompt=_prompt(read('Enter one short test prompt, no private data or credentials: '))
        if len(prompt)>1000:raise DispatchOperatorError('Pilot prompt too long')
        phrase='SEND CHATGPT SLOT '+str(slot)
        write('One text request to selected model '+model+'. Uses selected plan; possible charges or usage consumption. No automatic retry.')
        if read('Type '+phrase+' to send this exact prompt once: ')!=phrase:return 2
        status,result=flow.send_one(model,prompt)
        if status!='completed_fixture' or type(result) is not str or not result.strip():
            write('Response not completed or usage paused. No output released; no retry.');_write_diagnostic(flow,write);return 1
        write(('Synthetic fixture' if fixture_only else 'Provider')+' completed response (answer accuracy unverified):')
        write(_safe_terminal(result));return 0
    except (KeyboardInterrupt,EOFError):
        write('Cancelled. A request already dispatched cannot be recalled; review usage.');_write_diagnostic(flow,write);return 2
    except Exception:
        write('Selected operator request refused or unavailable. No retry or fallback.');_write_diagnostic(flow,write);return 1
    finally:
        if flow is not None:
            try:flow.cancel()
            except Exception:pass
