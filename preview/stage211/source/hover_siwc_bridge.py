"""Actual authenticated app bridge: explicitly injected synthetic coordinator only."""
import secrets,threading,time
from localfirst_siwc_coordinator import _ReviewedManualFlowCandidate

class SIWCFixtureBridge:
    def __init__(self,flow,*,handoff,clock=time.monotonic):
        if type(flow) is not _ReviewedManualFlowCandidate or not flow._fixture_transport or not callable(handoff):
            raise ValueError('Inject both synthetic transports and trusted fixture handoff')
        self._flow=flow;self._handoff=handoff;self._clock=clock
        self._lock=threading.RLock();self._ticket=None;self._pending=None;self._busy=False;self._epoch=0
    def _result(self,ok,state,slot=None,ticket=None):
        return dict(ok=ok,fixture_only=True,live_enabled=False,provider_requests=0,
                    state=state,slot=slot,ticket=ticket)
    def cancel(self):
        with self._lock:
            self._epoch+=1;self._ticket=None;self._pending=None
            self._flow.cancel()
    def dispatch(self,d,stopped):
        no=lambda:self._result(False,'refused')
        if not isinstance(d,dict):return no()
        op=d.get('op')
        try:
            if op=='cancel' and set(d)=={'op'}:
                self.cancel();return self._result(True,'cancelled')
            with self._lock:
                if stopped():self.cancel();return no()
                if op=='prepare' and set(d)=={'op','provider','slot'}:
                    slot=d['slot']
                    if d['provider']!='gpt' or type(slot) is not int or not 1<=slot<=5 or self._pending or self._busy:return no()
                    binding=self._flow._fixture_preflight(slot)
                    t=secrets.token_urlsafe(24);self._ticket=(t,slot,binding,self._clock()+60)
                    return self._result(True,'prepared',slot,t)
                if op=='begin' and set(d)=={'op','slot','ticket','confirmed','synthetic_plan_consent'}:
                    t=self._ticket;self._ticket=None
                    if (not t or self._busy or self._pending or d['confirmed'] is not True or d['synthetic_plan_consent'] is not True
                        or type(d['slot']) is not int or d['slot']!=t[1] or d['ticket']!=t[0] or self._clock()>=t[3]):return no()
                    start=self._flow._fixture_begin(t[1],t[2])
                    self._pending=(t[0],t[1]);epoch=self._epoch;self._busy=True
                    # Handoff remains entirely in trusted fixture backend; URL/nonce/state never renderer.
                elif op=='finish' and set(d)=={'op','slot','ticket'}:
                    if self._busy or self._pending!=(d['ticket'],d['slot']) or type(d['slot']) is not int:return no()
                    if self._flow.pending_status()=='waiting':return self._result(True,'waiting',d['slot'],d['ticket'])
                    self._pending=None;epoch=self._epoch;self._busy=True;start=None
                else:return no()
            # No network-capable browser opener; trusted fixture handoff only.
            try:
                if start is not None:
                    # The fixture opener receives a URI only after the exact
                    # native-handoff validation; it never uses the OS browser.
                    def open_fixture(url):
                        if url!=start.authorization_url:return False
                        self._handoff(start);return True
                    self._flow.request_browser_handoff(start,confirmed=True,plan_permission_confirmed=True,
                        _fixture_opener=open_fixture,active=lambda:epoch==self._epoch and not stopped())
                    state='waiting' 
                else:
                    outcome=self._flow.finish()
                    state='fixture_saved' if outcome=='fixture_record_saved' else (
                         'waiting' if outcome=='callback_not_ready' else 'refused')
                with self._lock:
                    if epoch!=self._epoch or stopped():return no()
                    if state=='waiting' and start is None:self._pending=(d['ticket'],d['slot'])
                    return self._result(state!='refused',state,d['slot'],d['ticket'] if state=='waiting' else None)
            except Exception:
                self.cancel();return no()
            finally:
                with self._lock:self._busy=False
        except Exception:return no()
