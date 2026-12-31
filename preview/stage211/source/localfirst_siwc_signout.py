"""Selected sign-out candidate; no live UI, account or inference route."""
import re,threading,time
from urllib.parse import urlencode
from localfirst_siwc_exchange import ExchangeRequest,ExchangeResponse
from localfirst_siwc_https import ExactHTTPSExchangeTransport,REVOCATION_ENDPOINT
from localfirst_siwc_vault import VaultError

class _SelectedSignoutCandidate:
    """One explicit selected sign-out, durable marker before remote request.

    All workers must share the protected native per-slot lease. A remote
    result is never used to erase a newer revision. Actual live gates remain
    disabled; this candidate is tested using injected HTTPS only.
    """
    def __init__(self,vault,*,confirmed,transport=None,wall_clock=time.time):
        if confirmed is not True:raise VaultError('Explicit sign-out preparation required')
        self._vault=vault;self._transport=transport if transport is not None else ExactHTTPSExchangeTransport()
        self._clock=wall_clock;self._lock=threading.RLock();self._slot=None;self._busy=False;self._epoch=0
    def select(self,slot,*,confirmed):
        if confirmed is not True or type(slot) is not int or not 1<=slot<=5:raise VaultError('Explicit selected account required')
        with self._lock:self._slot=slot;self._epoch+=1
    def cancel(self):
        with self._lock:self._slot=None;self._epoch+=1
    def sign_out(self,slot,*,expected_revision,confirmed):
        with self._lock:
            if (confirmed is not True or type(slot) is not int or self._slot!=slot or self._busy
                    or type(expected_revision) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{43}',expected_revision)):
                return 'signout_refused'
            self._busy=True;epoch=self._epoch
        remote='not_attempted'
        try:
            with self._vault.refresh_lease(slot):
                with self._lock:
                    if self._epoch!=epoch or self._slot!=slot:return 'signout_refused'
                    candidate=self._vault.begin_revocation(slot,expected_revision,now=int(self._clock()))
                # Once the durable marker is written, local sign-out is
                # authorized for exactly that revision even if view changes.
                if candidate.refresh_token is None:remote='no_renewable_token'
                elif self._epoch==epoch:
                    remote='unconfirmed'
                    req=ExchangeRequest(REVOCATION_ENDPOINT,'POST','application/x-www-form-urlencoded',
                        urlencode({'token':candidate.refresh_token,'token_type_hint':'refresh_token',
                                   'client_id':candidate.client_id}).encode('ascii'),max_response_bytes=4096)
                    try:
                        r=self._transport.send(req)
                        if (type(r) is ExchangeResponse and type(r.status) is int and r.status==200
                                and r.final_url==REVOCATION_ENDPOINT and type(r.redirects) is int and r.redirects==0
                                and type(r.body) is bytes and r.body==b''):
                            remote='confirmed'
                    except Exception:pass
                b=self._vault.load_registration(slot)
                if (b is None or b.revision!=candidate.revision or not b.revocation_pending or b.client_id!=candidate.client_id):
                    return 'stale_signout_result_discarded'
                try:self._vault.sign_out_selected(slot,candidate.revision,now=int(self._clock()))
                except Exception:
                    # Durable marker remains unavailable, but deletion is
                    # unconfirmed. Do not claim local or remote success.
                    return 'local_signout_unconfirmed_recovery_required'
                return {'confirmed':'local_and_remote_signed_out','no_renewable_token':'local_signed_out_no_renewable_token',
                        'not_attempted':'local_signed_out_remote_unconfirmed','unconfirmed':'local_signed_out_remote_unconfirmed'}[remote]
        except Exception:return 'signout_storage_or_readiness_refused'
        finally:
            with self._lock:self._busy=False
