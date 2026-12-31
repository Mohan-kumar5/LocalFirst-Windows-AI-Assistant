"""Reviewed selected-account composition candidate, no live UI or public gate.

Composes existing listener, strict exchange, issuer metadata verifier, and
protected profile coordinator. Test with synthetic data only. Native storage
and actual credential transport still require explicit live authorization.
"""
import time
from contextlib import contextmanager
from localfirst_siwc_usage import _ProtectedUsagePause,UsageStatus
from localfirst_siwc_vault import VaultError
from localfirst_siwc_profiles import _ManualProfileFixtureFlow,ProfileFlowError
from localfirst_siwc_identity import _dependencies
from localfirst_siwc_https import ExactHTTPSExchangeTransport
from localfirst_siwc_issuer import ExactIssuerMetadataTransport,SelectedIssuerVerifier

class _ReviewedManualFlowCandidate:
    """One selected manual authorization; never starts a browser or inference.

    Enrollment store and credential vault must be explicitly supplied by
    trusted native backend construction. Cloud tests supply protected dummy
    stores. Do not expose authorization URL/candidate/records to renderer.
    """
    def __init__(self,host_id,vault,enrollment,*,confirmed,wall_clock=time.time,
                 _token_connection_factory=None,_issuer_connection_factory=None):
        if confirmed is not True or enrollment is None or vault is None:
            raise ProfileFlowError('Explicit protected coordinator preparation required.')
        self._fixture_transport=callable(_token_connection_factory) and callable(_issuer_connection_factory)
        self._handoff_epoch=None;self._authorization_usage=None;self._expected_usage=None
        _dependencies()
        token_kwargs={} if _token_connection_factory is None else {'_connection_factory':_token_connection_factory}
        issuer_kwargs={} if _issuer_connection_factory is None else {'_connection_factory':_issuer_connection_factory}
        transport=ExactHTTPSExchangeTransport(**token_kwargs)
        issuer=ExactIssuerMetadataTransport(**issuer_kwargs)
        def verify(candidate,tokens,*,expected_subject):
            verifier=SelectedIssuerVerifier(candidate.slot,candidate.client_id,confirmed=True,transport=issuer)
            return verifier.verify_grant(candidate,tokens,expected_subject=expected_subject,now=int(wall_clock()))
        # Recheck reviewed versions immediately before exchange as well.
        self._flow=_ManualProfileFixtureFlow(host_id,vault,transport,None,wall_clock=wall_clock,verify_grant=verify,
                    enrollment=enrollment,pre_exchange=self._pre_exchange)
    def _bind_authorization_usage(self,usage,expected):
        # Trusted backend preparation only; never a renderer claim or reset.
        if (self._authorization_usage is not None or type(usage) is not _ProtectedUsagePause
                or usage._host!=self._flow._vault._host or type(expected) is not UsageStatus
                or expected.state!='ready' or not expected.revision):
            raise ProfileFlowError('Protected provider usage preparation refused')
        store=getattr(self._flow._vault,'_store',None)
        if hasattr(store,'folder') and (getattr(usage._store,'folder',None)!=store.folder or getattr(usage._store,'filename',None)!='siwc-usage.bin'):
            raise ProfileFlowError('Protected provider usage preparation refused')
        self._authorization_usage=usage;self._expected_usage=expected
        try:
            with self._authorization_gate():pass
        except Exception:
            self._authorization_usage=None;self._expected_usage=None
            raise

    def _assert_usage_current(self):
        if self._authorization_usage is None:
            if self._fixture_transport:return
            raise ProfileFlowError('Protected provider usage preparation required')
        try:
            current=self._authorization_usage.status()
            if current!=self._expected_usage or current.state!='ready':raise VaultError('Usage changed')
        except Exception:
            raise ProfileFlowError('Provider usage paused, changed or unavailable; no retry') from None

    @contextmanager
    def _authorization_gate(self):
        if self._authorization_usage is None:
            self._assert_usage_current();yield;return
        # Same provider-wide lease order as dispatch, before per-slot lease.
        # Released during human browser/callback wait, reacquired for exchange.
        try:
            with self._authorization_usage.lease():
                self._assert_usage_current()
                yield
        except VaultError:raise ProfileFlowError('Protected provider usage unavailable; no retry') from None

    def _pre_exchange(self,candidate):
        _dependencies()
        self._assert_usage_current()

    def begin(self,slot,*,confirmed,plan_permission_confirmed):
        # Current authorization builder requests plan-use scopes. Never
        # initiate that request without separate explicit permission.
        if confirmed is not True or plan_permission_confirmed is not True:
            raise ProfileFlowError('Explicit selected sign-in and plan-permission request consent required.')
        if not self._fixture_transport and not getattr(self,'_native_operator_prepared',False):
            raise ProfileFlowError('Live authorization unavailable')
        _dependencies()
        if self._fixture_transport and self._authorization_usage is None:return self._flow.begin(slot,confirmed=True)
        try:
            with self._authorization_gate():return self._flow.begin(slot,confirmed=True)
        except Exception:
            self.cancel();raise
    def finish(self):
        if self._fixture_transport and self._authorization_usage is None:return self._flow.finish()
        # No direct live exchange without a prepared native candidate and
        # consumed selected browser handoff. Serialize against renewal/signout.
        with self._flow._lock:
            pending=self._flow._pending
            if ((not self._fixture_transport and not getattr(self,'_native_operator_prepared',False)) or pending is None
                    or self._handoff_epoch!=pending[-1]):
                raise ProfileFlowError('Selected browser handoff required')
            slot=pending[0];epoch=pending[-1]
        try:
            with self._authorization_gate(),self._flow._vault.refresh_lease(slot):
                with self._flow._lock:
                    if self._flow._pending is None or self._flow._epoch!=epoch:
                        raise ProfileFlowError('Selected authorization cancelled')
                return self._flow.finish()
        except Exception:
            self.cancel();raise
    def cancel(self):
        return self._flow.cancel()
    def select(self,slot,*,confirmed):
        return self._flow.select(slot,confirmed=confirmed)
    def status(self):
        # Existing redacted status only: no credentials, issued ID or subject.
        return self._flow.status()
    def pending_status(self):
        return self._flow.pending_status()

    def _fixture_preflight(self,slot):
        if not self._fixture_transport:raise ProfileFlowError('Synthetic transport required')
        with self._flow._lock:
            if self._flow._pending or self._flow._busy:raise ProfileFlowError('Pending authorization')
            _dependencies()
            if not self._flow.status()['storage_ready']:raise ProfileFlowError('Protected storage unavailable')
            return (self._flow._vault.load_registration(slot),self._flow._issued(slot))
    def _fixture_begin(self,slot,binding):
        with self._flow._lock:
            if self._fixture_preflight(slot)!=binding:raise ProfileFlowError('Selected registration changed')
            return self.begin(slot,confirmed=True,plan_permission_confirmed=True)

    def request_browser_handoff(self,start,*,confirmed,plan_permission_confirmed,_fixture_opener=None,active=lambda:True):
        from localfirst_siwc_browser import handoff_selected,_windows_system_open
        # An injected coordinator must NEVER select a real OS browser. A
        # native candidate must NEVER select a renderer-controlled opener.
        if self._fixture_transport:
            if not callable(_fixture_opener):raise ProfileFlowError('Synthetic opener required')
            opener=_fixture_opener
        else:
            # Only a backend-only native composition candidate may request
            # the system browser; the app does not expose this gate.
            if not getattr(self,'_native_operator_prepared',False) or _fixture_opener is not None:
                raise ProfileFlowError('Live browser handoff unavailable')
            opener=_windows_system_open
        if self._authorization_usage is None and self._fixture_transport:
            return handoff_selected(self,start,confirmed=confirmed,plan_permission_confirmed=plan_permission_confirmed,opener=opener,active=active)
        def checked_open(url):
            self._assert_usage_current()
            return opener(url)
        try:
            with self._authorization_gate():
                return handoff_selected(self,start,confirmed=confirmed,plan_permission_confirmed=plan_permission_confirmed,opener=checked_open,active=active)
        except Exception:
            self.cancel();raise


def _existing_usage_snapshot(folder):
    from localfirst_windows_vault import _NativeExistingReadStore,_InstallationRecords
    from localfirst_dpapi_fixture import _DPAPICandidate
    try:
        protector=_DPAPICandidate()
        _,record=_InstallationRecords(_NativeExistingReadStore(folder,'installation.bin'),protector)._read()
        if record is None:raise VaultError('Installation missing')
        usage=_ProtectedUsagePause(record['host'],_NativeExistingReadStore(folder,'siwc-usage.bin'),protector).status()
        if usage.state!='ready' or not usage.revision:raise VaultError('Usage held')
        return record['host'],usage
    except Exception:raise ProfileFlowError('Existing provider usage paused or unavailable; no authorization') from None

def _require_enrollment_cleanup_confirmed(vault,enrollment):
    # A saved binding plus a remaining callback registration is uncertain
    # cleanup, not permission to start another account authorization.
    for slot in range(1,6):
        if vault.load_registration(slot) is not None and enrollment.get_pending(slot) is not None:
            raise ProfileFlowError('Protected enrollment cleanup requires review; no authorization')

def _prepare_native_operator_candidate(folder,*,slot,operator_confirmed=False,active=lambda:True):
    """Backend-only operator composition after actual runtime checks.
    No app/renderer route, no flags asserting native verification.
    """
    import sys,re,secrets
    from pathlib import Path
    from importlib.metadata import version
    from localfirst_siwc_vault import VaultError
    if sys.platform!='win32' or operator_confirmed is not True or type(slot) is not int or not 1<=slot<=5 or not callable(active) or not active():
        raise ProfileFlowError('Explicit reviewed native operator preparation required')
    p=Path(folder)
    if (not p.is_absolute() or p.name!='protected-account-store'
            or not re.fullmatch(r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',p.parent.name)):
        raise ProfileFlowError('Isolated account-store root required')
    initially_exists=p.exists()
    initial=_existing_usage_snapshot(p) if initially_exists else None
    _dependencies()
    if version('cffi')!='2.1.1' or version('pycparser')!='3.12':
        raise ProfileFlowError('Reviewed dependency stack required')
    from localfirst_windows_vault import _open_candidate,synthetic_storage_self_test,_NativeStore
    # New random dummy-only store, never reuse real account folder for probes.
    probe=p.parent/('hover-dpapi-synthetic-'+secrets.token_hex(12))
    checks=synthetic_storage_self_test(probe)
    expected={'host_restart','pending_restart','profile_restart','stale_revision_refused',
              'signed_out_restart','wrong_entropy_and_tamper_refused'}
    if not isinstance(checks,dict) or any(checks.get(k) is not True for k in expected) or checks.get('live_sign_in_enabled') is not False:
        raise ProfileFlowError('Native protected storage proof refused')
    # Exercise actual independent native per-slot lock, reject contention and
    # verify another slot remains accessible. No dummy token leaves this host.
    store=_NativeStore(probe,'profiles.bin');other=_NativeStore(probe,'profiles.bin')
    with store.refresh_lease(slot):
        try:
            with other.refresh_lease(slot):raise ProfileFlowError('Native lease contention accepted')
        except VaultError:pass
        with other.refresh_lease(1 if slot!=1 else 2):other.read()
    with other.refresh_lease(slot):other.read()
    # Actual public TLS discovery/JWKS only after interactive operator
    # authorization; validation must pass before opening real vault/browser.
    if not active():raise ProfileFlowError("Selected preparation cancelled")
    ExactIssuerMetadataTransport().fetch()
    if not active():raise ProfileFlowError("Selected preparation cancelled")
    # Only create a ready usage record on a proven brand-new native directory.
    # Existing/missing/corrupt usage marker is never repaired on sign-in.
    new_installation=not initially_exists
    if p.exists()!=initially_exists or initially_exists and _existing_usage_snapshot(p)!=initial:
        raise ProfileFlowError('Selected provider usage or root changed; no authorization')
    if new_installation:
        from localfirst_windows_vault import _create_new_account_folder
        _create_new_account_folder(p) # fail if another process created it
    if not active():raise ProfileFlowError("Selected preparation cancelled")
    enrollment,vault=_open_candidate(p)
    host=enrollment.host()
    if initial is not None and host!=initial[0]:raise ProfileFlowError('Protected installation host changed')
    from localfirst_siwc_usage import _open_native_usage_candidate
    usage=_open_native_usage_candidate(p,host)
    if new_installation:
        revision=usage.initialize_new_installation(confirmed=True)
        expected=UsageStatus('ready',revision)
    else:expected=initial[1]
    _require_enrollment_cleanup_confirmed(vault,enrollment)
    flow=_ReviewedManualFlowCandidate(host,vault,enrollment,confirmed=True)
    flow._bind_authorization_usage(usage,expected)
    flow._native_operator_prepared=True
    return flow
