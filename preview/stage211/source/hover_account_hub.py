"""One isolated account-review app, up to three independently selected provider bridges.

Fixture-only by construction: no native account activation, credential access,
provider network, inference, quota reset or automatic switching. The hub
serializes consent sessions and binds every operation to the selected provider,
slot and opaque ticket; existing protected fixture stores remain independent.
"""
from threading import RLock
import time
import re
from hover_siwc_account_ui import SIWCAccountUIBridge
from hover_gemini_account_ui import GeminiAccountUIBridge
from hover_claude_slot_review import ClaudeSlotReview

PROVIDERS={'gpt':(SIWCAccountUIBridge,'siwc_account_ui'),
           'gemini':(GeminiAccountUIBridge,'gemini_account_ui'),
           'claude':(ClaudeSlotReview,'claude_slot_review')}
TERMINAL={'saved','removed','failed','expired','cancelled','record_saved','no_local_key','cleanup_unconfirmed','saved_review_required'}
TTL=360
COMMON={'schema','ok','fixture_only','state','slot','ticket','inference_enabled','active_model'}
STATES={
    'gpt':{'prepared','preparing','browser_requested','callback_ready','verifying','saved','saved_review_required','cleanup_unconfirmed','failed','expired','cancelled'},
    'gemini':{'prepared','preparing','browser_requested','remove_ready','verifying','committing','saved','removed','cleanup_unconfirmed','failed','expired','cancelled'},
    'claude':{'prepared','record_saved','no_local_key','failed','cancelled'},
}
EXTRA={'gpt':{},'gemini':{'billing_verified':False,'model':GeminiAccountUIBridge.model},
       'claude':{'identity_verified':False,'billing_verified':False,'models_verified':False,
                 'usage_state':'unverified','read_only':True}}

class AccountReviewHub:
    def __init__(self,bridges,*,clock=time.monotonic):
        if type(bridges) is not dict or set(bridges) not in ({'gpt','gemini'},set(PROVIDERS)):
            raise ValueError('Both exact isolated GPT/Gemini bridges required; optional Claude read-only fixture.')
        for provider,bridge in bridges.items():
            if type(bridge) is not PROVIDERS[provider][0] or bridge._fixture is not True:
                raise ValueError('Native or substituted account bridge not enabled.')
        self._bridges=dict(bridges)
        self._clock=clock;self._lock=RLock();self._owner=None;self._terminal=False;self._deadline=0;self._receipt_uncertain=False;self._purpose=None
    def _cleanup_blocked(self):
        return self._receipt_uncertain or any(getattr(b,"_cleanup_uncertain",False) or getattr(b,"_review_required",False)
                   for b in self._bridges.values())
    def capabilities(self):
        with self._lock:
            blocked=self._cleanup_blocked()
        return {'account_hub':{'fixture_only':True,'providers':[p for p in PROVIDERS if p in self._bridges],'one_operation':True,
                               **({'cleanup_unconfirmed':True} if blocked else {})},
                **{PROVIDERS[p][1]:{'fixture_only':True} for p in self._bridges}}
    @staticmethod
    def _refuse():
        return dict(schema=1,ok=False,fixture_only=True,state='refused',slot=None,ticket=None,
                    inference_enabled=False,active_model=None)
    @staticmethod
    def _record_receipt_valid(receipt,provider,slot,purpose):
        return (type(receipt) is dict and set(receipt)=={'provider','slot','purpose','outcome','inference_enabled'}
                and receipt['provider']==provider=='gemini' and type(receipt['slot']) is int and receipt['slot']==slot
                and receipt['purpose']==purpose and purpose in ('save','remove')
                and receipt['inference_enabled'] is False
                and receipt['outcome'] in ('cancelled_before_commit','commit_outcome_unconfirmed',
                    'saved_commit_confirmed' if purpose=='save' else 'removed_commit_confirmed'))

    @classmethod
    def _receipt_valid(cls, reply, provider, slot, op, ticket=None, purpose=None):
        if type(reply) is not dict:return False
        extras=EXTRA[provider]
        fields=COMMON|set(extras)
        if 'local_record_receipt' in reply:
            if (op!='cancel' or not cls._record_receipt_valid(reply['local_record_receipt'],provider,slot,purpose)):
                return False
            fields.add('local_record_receipt')
        if (set(reply)!=fields or type(reply['schema']) is not int or reply['schema']!=1
            or type(reply['ok']) is not bool or reply['fixture_only'] is not True
            or reply['inference_enabled'] is not False or reply['active_model'] is not None):
            return False
        if any(type(reply[k]) is not type(v) or reply[k]!=v for k,v in extras.items()):return False
        state=reply['state'];rs,rt=reply['slot'],reply['ticket']
        if type(state) is not str:return False
        if not reply['ok']:
            return state=='refused' and rs is None and rt is None and 'local_record_receipt' not in reply
        if state not in STATES[provider]:return False
        if op=='prepare':
            return state=='prepared' and type(rs) is int and rs==slot and type(rt) is str and re.fullmatch(r'[A-Za-z0-9_-]{32}',rt) is not None
        if op=='cancel':
            return state in ('cancelled','cleanup_unconfirmed') and rs is None and rt is None
        # Child expiry may clear its local binding before returning a
        # terminal receipt. No other unbound positive response is allowed.
        if state in ('expired','cleanup_unconfirmed') and rs is None and rt is None and provider=="gemini":
            return True
        return type(rs) is int and rs==slot and type(rt) is str and rt==ticket

    def _quarantine(self,provider):
        # A malformed worker response can neither prove success nor safe
        # cleanup. Block all new fixture operations until a new reviewed hub.
        self._receipt_uncertain=True
        try:self._bridges[provider].cancel()
        except Exception:pass
        self._terminal=True
        return self._refuse()

    def _worker_active(self,provider):
        worker=self._bridges[provider]._worker
        return worker is not None and worker.is_alive()
    def _cancel_owner(self):
        if self._owner is not None:
            provider,_,_=self._owner
            try:self._bridges[provider].cancel()
            except Exception:self._receipt_uncertain=True
            self._terminal=True
    def cancel(self):
        # Global Stop/shutdown: invalidate selected bridge and all outstanding
        # fixture workers. Never start a replacement operation.
        with self._lock:
            receipt=None
            for provider,bridge in self._bridges.items():
                try:result=bridge.cancel()
                except Exception:self._receipt_uncertain=True;continue
                if self._owner is not None and self._owner[0]==provider=="gemini" and result is not None:
                    if self._record_receipt_valid(result,provider,self._owner[1],self._purpose):receipt=result
                    else:self._receipt_uncertain=True
            if self._owner is not None:self._terminal=True
            return receipt
    def dispatch(self,data,stopped):
        if type(data) is not dict or not callable(stopped):return self._refuse()
        provider,slot,op=data.get('provider'),data.get('slot'),data.get('op')
        if type(provider) is not str or provider not in self._bridges or type(slot) is not int or not 1<=slot<=5 or type(op) is not str:
            return self._refuse()
        with self._lock:
            # Global Stop cancels the current owner separately. A stale
            # request (old generation after Resume) must not cancel a newer
            # independently selected provider or ticket at dispatch entry.
            if stopped():return self._refuse()
            if op=='prepare':
                # A prior native-dialog cleanup failure is not made safe by
                # changing provider, cancelling its ticket or resuming.
                if self._cleanup_blocked():
                    return self._refuse()
                if self._owner is not None:
                    old_provider,_,_=self._owner
                    if not self._terminal:
                        if self._clock()>=self._deadline:self._cancel_owner()
                        # Do not transparently replace/rotate a prior flow even
                        # after expiry. Refuse this request; user must choose
                        # again when cancellation and worker cleanup are done.
                        return self._refuse()
                    if self._worker_active(old_provider):return self._refuse()
                    self._owner=None
                # Recheck exact provider and selected slot in the child bridge.
                try:reply=self._bridges[provider].dispatch(data,stopped)
                except Exception:return self._quarantine(provider)
                if stopped():self.cancel();return self._refuse()
                if not self._receipt_valid(reply,provider,slot,op):return self._quarantine(provider)
                if reply['ok'] is not True:return self._refuse()
                self._owner=(provider,slot,reply['ticket']);self._purpose=data.get('purpose')
                self._terminal=False;self._deadline=self._clock()+(120 if provider=="claude" else TTL)
                return {'provider':provider,**reply}
            ticket=data.get('ticket')
            if type(ticket) is not str or self._owner!=(provider,slot,ticket):return self._refuse()
            if self._terminal:return self._refuse()
            if self._clock()>=self._deadline:
                self._cancel_owner();return self._refuse()
            # Child contract expects provider only during prepare; hub requires
            # it every time and removes it only after exact owner binding.
            child={k:v for k,v in data.items() if k!='provider'}
            try:reply=self._bridges[provider].dispatch(child,stopped)
            except Exception:return self._quarantine(provider)
            if stopped():self.cancel();return self._refuse()
            if not self._receipt_valid(reply,provider,slot,op,ticket,self._purpose):return self._quarantine(provider)
            if reply['ok'] is True and reply['state'] in TERMINAL:self._terminal=True
            return {'provider':provider,**reply}
