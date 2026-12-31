"""Manual selected-registration orchestration (fixture only).

Real browser/token use remains disabled. The controller accepts a protected
fixture vault and injected exchange/identity verifier. No model requests,
automatic rotation, consumer cookie/session reuse or account-limit bypass.
"""
from dataclasses import dataclass,field
import threading
import time
from localfirst_siwc import AuthorizationAttempts,AuthorizationError
from localfirst_siwc_callback import LoopbackAuthorization,CallbackError
from localfirst_siwc_exchange import _exchange_fixture
from localfirst_siwc_identity import VerifiedIdentity
from localfirst_siwc_vault import VaultError

class ProfileFlowError(ValueError):pass

@dataclass(frozen=True)
class PendingSelection:
    slot:int
    authorization_url:str=field(repr=False) # only trusted local browser opener
    redirect_uri:str

class _ManualProfileFixtureFlow:
    """Synthetic/readiness-stage orchestration only, not a live sign-in UI."""
    def __init__(self,host_id,vault,transport,verify,*,wall_clock=time.time,enrollment=None,pre_exchange=None,verify_grant=None):
        self._attempts=AuthorizationAttempts(host_id)
        self._vault=vault;self._transport=transport;self._verify=verify;self._clock=wall_clock
        self._lock=threading.RLock();self._pending=None;self._active=None
        self._busy=False;self._epoch=0;self._unbound={};self._enrollment=enrollment;self._pre_exchange=pre_exchange;self._verify_grant=verify_grant
        if enrollment is not None and enrollment.host()!=host_id:
            raise ProfileFlowError('Protected installation host mismatch.')
    def _issued(self,slot):
        return self._enrollment.get_pending(slot) if self._enrollment is not None else self._unbound.get(slot)
    def _remember(self,slot,client):
        if self._enrollment is None:self._unbound[slot]=client
        else:
            previous=self._issued(slot)
            if previous is not None and previous!=client:raise ProfileFlowError('Protected pending registration changed.')
            if previous is None:self._enrollment.remember_pending(slot,client)
    def _clear(self,slot,client):
        if self._enrollment is None:self._unbound.pop(slot,None)
        elif self._issued(slot)==client:self._enrollment.clear_pending(slot,client)
    def status(self):
        with self._lock:
            try:slots=self._vault.status(int(self._clock()))
            except Exception:
                self._active=None;self._epoch+=1;pending=self._pending;self._pending=None
                result={'active_slot':None,'pending_slot':None,'slots':(),
                        'storage_ready':False,'live_enabled':False}
            else:
                pending=None
                # A renewal marker can be written by another trusted worker.
                # Never report an unavailable selected profile as active.
                if self._active is not None and not any(row.slot==self._active and row.saved for row in slots):
                    self._active=None
                result={'active_slot':self._active,'pending_slot':self._pending[0] if self._pending else None,
                        'slots':slots,'storage_ready':True,'live_enabled':False}
        if pending:pending[2].close()
        return result
    def select(self,slot,*,confirmed):
        with self._lock:
            if confirmed is not True or type(slot) is not int or not 1<=slot<=5 or self._pending or self._busy:
                raise ProfileFlowError('Explicit selected-profile request required; finish or cancel pending sign-in.')
            if self._vault.load_selected(slot) is None:raise ProfileFlowError('No verified protected record for selected profile.')
            self._active=slot
    def begin(self,slot,*,confirmed):
        with self._lock:
            if confirmed is not True or type(slot) is not int or not 1<=slot<=5 or self._pending or self._busy:
                raise ProfileFlowError('Explicit selected-profile authorization required.')
            binding=self._vault.load_registration(slot)
            issued=self._issued(slot) if binding is None else None
            if binding is not None and self._issued(slot) not in (None,binding.client_id):
                raise ProfileFlowError("Protected pending registration mismatch.")
            listener=LoopbackAuthorization(self._attempts,slot,confirmed=True,
                saved_client_id=binding.client_id if binding else None,_issued_unbound_client_id=issued)
            self._epoch+=1
            self._pending=(slot,binding,listener,int(self._clock()),self._epoch)
            return PendingSelection(slot,listener.start.authorization_url,listener.start.redirect_uri)
    def pending_status(self):
        with self._lock:return self._pending[2].status() if self._pending else 'none'
    def cancel(self):
        with self._lock:
            self._epoch+=1;pending=self._pending;self._pending=None
        if pending:pending[2].close()
    def finish(self):
        with self._lock:
            if self._pending is None or self._busy:raise ProfileFlowError('No pending selected sign-in.')
            slot,binding,listener,started,epoch=self._pending
            try:candidate=listener.take_candidate()
            except CallbackError:
                status=listener.status()
                if status in ('denied_or_invalid','expired_or_cancelled','closed'):
                    self._pending=None;listener.close()
                    return status
                return 'callback_not_ready'
            listener.close()
            try:
                if self._vault.load_registration(slot)!=binding or candidate.slot!=slot:
                    candidate.discard_exchange();self._pending=None;return 'profile_changed'
                for other in range(1,6):
                    if other==slot:continue
                    other_binding=self._vault.load_registration(other)
                    if (other_binding is not None and other_binding.client_id==candidate.client_id
                            or self._issued(other)==candidate.client_id):
                        candidate.discard_exchange();self._pending=None;return 'duplicate_registration_refused'
                if self._pre_exchange is not None:self._pre_exchange(candidate)
            except Exception:
                candidate.discard_exchange();self._pending=None;return 'protected_registration_or_readiness_refused'
            # Retain a state-validated issued ID before exchange, but never
            # pretend an unverified registration is a connected account.
            # Durable encrypted enrollment is optional for synthetic tests.
            # Native provider sign-in remains disabled.
            if binding is None:
                try:self._remember(slot,candidate.client_id)
                except Exception:
                    candidate.discard_exchange();self._pending=None
                    return 'protected_enrollment_refused' 
            self._busy=True
        try:
            if self._epoch!=epoch:
                candidate.discard_exchange();return 'cancelled'
            outcome=_exchange_fixture(candidate,self._transport,wall_clock=self._clock)
            if outcome.status!='unverified_grant':return outcome.status
            grant=outcome.grant
            if grant is None or grant.slot!=slot or grant.client_id!=candidate.client_id:return 'identity_refused'
            with self._lock:
                if self._epoch!=epoch or self._vault.load_registration(slot)!=binding:return 'profile_changed_or_cancelled'
            tokens=grant.token_bundle
            if self._verify_grant is not None:
                identity,tokens=self._verify_grant(candidate,tokens,expected_subject=binding.subject if binding else None)
            else:
                identity=self._verify(candidate,tokens.id_token,
                    granted_scope=tokens.granted_scope,expected_subject=binding.subject if binding else None)
            if (self._verify_grant is not None and tokens.access_expires_at<=int(self._clock())):
                return "identity_refused"
            if (not isinstance(identity,VerifiedIdentity) or identity.slot!=slot or identity.client_id!=candidate.client_id
                or binding is not None and identity.subject!=binding.subject):
                return 'identity_refused'
            with self._lock:
                if self._epoch!=epoch or self._vault.load_registration(slot)!=binding:return 'profile_changed_or_cancelled'
                if binding is not None and not binding.signed_in:
                    self._vault.reauthorize_selected(identity,tokens,expected_revision=binding.revision,authorization_started_at=started)
                else:self._vault.save(identity,tokens,expected_revision=binding.revision if binding else None)
                self._active=slot
                try:self._clear(slot,candidate.client_id)
                except Exception:return 'fixture_record_saved_enrollment_cleanup_pending'
                return 'fixture_record_saved'
        except Exception:
            # Never echo exception, code, JWT, token or sensitive callback.
            return 'identity_or_storage_refused'
        finally:
            with self._lock:
                if self._pending and self._pending[-1]==epoch:self._pending=None
                self._busy=False

def begin_live_sign_in(*args,**kwargs):
    """No listener/browser/token use until local protected vault, reviewed
    identity dependencies, permissions and native security tests are ready.
    """
    raise ProfileFlowError('Live ChatGPT sign-in unavailable: reviewed protected local storage and identity dependencies required.')
