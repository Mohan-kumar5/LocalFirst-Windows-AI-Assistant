"""Selected registration renewal candidate; live login/inference still disabled."""
from dataclasses import dataclass,field
import time,threading,re
from urllib.parse import urlencode
from localfirst_siwc import RESOURCE,TOKEN_ENDPOINT,SCOPES
from localfirst_siwc_exchange import ExchangeRequest,ExchangeResponse,_json,_token
from localfirst_siwc_https import ExactHTTPSExchangeTransport
from localfirst_siwc_issuer import ExactIssuerMetadataTransport
from localfirst_siwc_identity import ISSUER,IdentityError,_dependencies,_scopes,verify_access_binding
from localfirst_siwc_vault import TokenBundle,VaultError

_TERMINAL={'invalid_grant','invalid_refresh_token','token_expired','refresh_token_expired','refresh_token_invalidated','refresh_token_reused'}
@dataclass(frozen=True)
class VerifiedAccessRenewal:
    slot:int
    client_id:str=field(repr=False)
    subject:str=field(repr=False)
    tokens:TokenBundle=field(repr=False)

def _validate_refresh(record,data,now,jwks):
    """Bind signed replacement access JWT to original verified client/subject."""
    if ('error' in data or data.get('token_type')!='Bearer' or not _token(data.get('access_token'))
            or not _token(data.get('refresh_token')) or data['refresh_token']==record.tokens.refresh_token
            or data.get('id_token',record.tokens.id_token)!=record.tokens.id_token):
        raise IdentityError('Refresh replacement fields refused')
    # The retained ID token may be expired; it is only a historical account
    # hint, never renewed authentication proof. An unexpected new ID token
    # requires a separately reviewed validation protocol, not blind storage.
    scope=data.get('scope')
    scopes=_scopes(scope)
    if (len(scope.split())!=len(scopes) or not scopes.issubset(set(record.tokens.granted_scope.split())) or not scopes.issubset(set(SCOPES.split()))
            or 'offline_access' not in scopes):
        raise IdentityError('Refresh grant mismatch')
    duration=data.get('expires_in')
    if type(duration) is not int or not 1<=duration<=3600:raise IdentityError('Refresh expiry refused')
    expiry=verify_access_binding(data['access_token'],jwks,client_id=record.client_id,
        subject=record.subject,granted_scope=scope,saved_at=now,expires_at=now+duration,now=now)
    tokens=TokenBundle(record.tokens.id_token,data['access_token'],data['refresh_token'],
        expiry,now,scope)
    return VerifiedAccessRenewal(record.slot,record.client_id,record.subject,tokens)

class _SelectedRefreshCandidate:
    """Explicit backend candidate for one selected registration, no automatic calls.

    Caller must use the same protected store lease across all renewal workers.
    The native per-slot lock candidate is not yet verified on target Windows.
    Real account/inference entry points remain disabled.
    """
    def __init__(self,vault,*,confirmed,transport=None,issuer=None,wall_clock=time.time):
        if confirmed is not True:raise VaultError('Explicit renewal preparation required')
        self._vault=vault;self._transport=transport if transport is not None else ExactHTTPSExchangeTransport()
        self._issuer=issuer if issuer is not None else ExactIssuerMetadataTransport()
        self._clock=wall_clock;self._lock=threading.RLock();self._slot=None;self._epoch=0;self._busy=False;self._blocked=set()
    def select(self,slot,*,confirmed):
        if confirmed is not True or type(slot) is not int or not 1<=slot<=5:raise VaultError('Explicit profile selection required')
        with self._lock:self._epoch+=1;self._slot=slot
    def cancel(self):
        with self._lock:self._epoch+=1;self._slot=None
    def renew(self,slot,*,expected_revision,confirmed):
        # Fixed redacted results; no credentials or provider exception text.
        with self._lock:
            if (confirmed is not True or type(slot) is not int or self._slot!=slot or self._busy
                    or type(expected_revision) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{43}',expected_revision)
                    or (slot,expected_revision) in self._blocked):
                return 'renewal_refused'
            epoch=self._epoch;self._busy=True
        def active():
            return self._epoch==epoch and self._slot==slot
        def current(record,quarantine_revision):
            b=self._vault.load_registration(slot)
            return (b is not None and b.renewal_quarantined and b.revision==quarantine_revision
                    and b.client_id==record.client_id and b.subject==record.subject)
        def block():
            with self._lock:self._blocked.add((slot,expected_revision))
        try:
            _dependencies()
            with self._vault.refresh_lease(slot):
                with self._lock:
                    r=self._vault.load_selected(slot);now=int(self._clock())
                    if (not active() or r is None or r.revision!=expected_revision or not r.tokens.refresh_token
                            or 'offline_access' not in r.tokens.granted_scope.split() or r.tokens.access_expires_at>now+120):
                        return 'renewal_not_due_or_stale'
                    req=ExchangeRequest(TOKEN_ENDPOINT,'POST','application/x-www-form-urlencoded',urlencode({
                        'grant_type':'refresh_token','client_id':r.client_id,'refresh_token':r.tokens.refresh_token,'resource':RESOURCE}).encode('ascii'))
                    quarantine_revision=self._vault.begin_renewal(slot,r.revision,now=now)
                if not active():block();return 'stale_renewal_discarded'
                try:response=self._transport.send(req)
                except Exception:
                    block();return 'transport_uncertain_quarantined'
                with self._lock:
                    if not active() or not current(r,quarantine_revision):
                        block();return 'stale_renewal_discarded'
                if (type(response) is not ExchangeResponse or response.final_url!=TOKEN_ENDPOINT or type(response.redirects) is not int or response.redirects!=0
                        or type(response.status) is not int or not 100<=response.status<=599):
                    block();return 'invalid_response_quarantined'
                if response.status==429 or response.status>=500:
                    block();return 'temporary_failure_quarantined'
                if not isinstance(response.content_type,str) or response.content_type.split(';',1)[0].strip().lower()!='application/json':
                    block();return 'invalid_response_quarantined'
                try:data=_json(response.body)
                except Exception:block();return 'invalid_response_quarantined'
                if response.status in (400,401,403):
                    code=data.get('error')
                    if type(code) is str and code in _TERMINAL:
                        with self._lock:
                            if not active() or not current(r,quarantine_revision):return 'stale_renewal_discarded'
                            self._vault.sign_out_selected(slot,quarantine_revision,now=int(self._clock()))
                        return 'unusable_tokens_cleared_reauthorize'
                    block()
                    return 'client_configuration_blocked_quarantined' if code=='invalid_client' else 'renewal_rejected_quarantined'
                if response.status!=200:
                    block();return 'renewal_rejected_quarantined'
                try:
                    if not active():block();return 'stale_renewal_discarded'
                    renewal=_validate_refresh(r,data,int(self._clock()),self._issuer.fetch())
                except Exception:
                    block();return 'unverified_replacement_quarantined'
                with self._lock:
                    if not active() or not current(r,quarantine_revision):
                        block();return 'stale_renewal_discarded'
                    self._vault.rotate_verified(renewal,expected_revision=quarantine_revision)
                return 'selected_renewal_saved'
        except Exception:
            block();return 'renewal_storage_or_readiness_refused'
        finally:
            with self._lock:self._busy=False
