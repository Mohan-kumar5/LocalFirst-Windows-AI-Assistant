"""Actual fresh-session adapter with deterministic local synthetic WGC and UIA.
No Windows capture, input or native invocation is performed.
"""
import dataclasses
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from hover_capture_types import WindowIdentity,PreviewFrame,CaptureError
from hover_dpi_context import initialize_physical_dpi,require_physical_dpi,PMV2
from hover_fresh_capture import FreshSelectedCapture,FreshPhase
from hover_uia_calculator import Element,Preflight,preview_calculator_fresh
from hover_calculator_action import OneShotCalculator
from test_hover_uia_calculator import PATH,ROOT,CALC_FAMILY

TARGET=WindowIdentity(11,20,100,"Calculator","ApplicationFrameWindow")
RECT=(100,100,300,300)
def ticks():return int(time.monotonic()*10000000)

class DummyControl:
    def __init__(self,blocked=None):self.finished=False;self.blocked=blocked
    def is_finished(self):return self.finished
    def stop(self):
        if self.blocked is not None:self.blocked.wait(2)
        self.finished=True
class FakeWGC:
    def __init__(self,options,*,stamp=ticks,emit=True,blocked=None,content=b"same"):
        self.options=options;self.handlers={};self.control=DummyControl(blocked)
        self.stamp=stamp;self.emit=emit;self.content=content
    def event(self,func):self.handlers[func.__name__]=func;return func
    def start_free_threaded(self):
        if self.emit:
            time.sleep(.005)
            inner=SimpleNamespace(stop=(lambda:None) if self.control.blocked else self.control.stop)
            self.handlers["on_frame_arrived"](SimpleNamespace(timespan=self.stamp(),content=self.content),inner)
        return self.control
    def late(self):
        self.handlers["on_frame_arrived"](SimpleNamespace(timespan=ticks(),content=b"late"),SimpleNamespace(stop=lambda:None))

class NativeSessionTests(unittest.TestCase):
    def setUp(self):
        self.sessions=[];self.live=True;self.target=TARGET;self.rect=RECT;self.g=2;self.options={}
        def factory(**kwargs):
            cap=FakeWGC(kwargs,**self.options);self.sessions.append(cap);return cap
        self.encode=lambda frame:(b"png",frame.content,329,540)
        self.service=FreshSelectedCapture(factory,lambda frame:self.encode(frame),lambda h:self.target,
            lambda h:self.rect,lambda t,g:self.live and t==self.target and g==self.g,native_clock=ticks)
    def observe(self,seconds=.5):
        return self.service.capture(TARGET,self.g,RECT,lambda:self.live,time.monotonic()+seconds)
    def test_static_content_two_real_session_callbacks_and_no_stream_reuse(self):
        a=self.observe();self.assertIsNotNone(a);time.sleep(.045);b=self.observe();self.assertIsNotNone(b)
        self.assertEqual(len(self.sessions),2)
        self.assertTrue(all(c.control.is_finished() and c.options["window_hwnd"]==11 and c.options["draw_border"] and
                            c.options["monitor_index"] is None and c.options["window_name"] is None for c in self.sessions))
        self.assertEqual((a[1].jpeg,b[1].jpeg),(b"same",b"same"))
        self.assertEqual((a[1].session_id,b[1].session_id),(1,2));self.assertGreater(b[1].native_stamp,a[1].native_stamp)
        self.assertEqual(b[1].source,"fresh-session");self.assertEqual(self.service.latest(TARGET,self.g),b)
        self.sessions[0].late();self.assertEqual(self.service.latest(TARGET,self.g),b)
    def test_lease_lost_during_latest_geometry_read_returns_no_frame(self):
        self.assertIsNotNone(self.observe())
        def geometry(_):
            self.live=False
            return self.rect
        self.service.geometry=geometry
        self.assertIsNone(self.service.latest(TARGET,2))

    def test_explicit_revoke_during_latest_read_discards_published_frame(self):
        self.assertIsNotNone(self.observe())
        def geometry(_):
            self.service.revoke()
            return self.rect
        self.service.geometry=geometry
        self.assertIsNone(self.service.latest(TARGET,2))

    def test_no_callback_never_returns_previous_frame(self):
        self.assertIsNotNone(self.observe())
        self.options["emit"]=False
        self.assertIsNone(self.observe(.06));self.assertIsNone(self.service.latest(TARGET,self.g))
        time.sleep(.03);self.sessions[-1].late();self.assertIsNone(self.service.latest(TARGET,self.g))
    def test_stale_native_timestamp_and_moved_geometry_refuse(self):
        first=self.observe();self.assertIsNotNone(first)
        self.options["stamp"]=lambda:first[1].native_stamp
        self.assertIsNone(self.observe());self.assertIsNone(self.service.latest(TARGET,self.g))
        self.options={};self.encode=lambda frame:(setattr(self,"rect",(101,100,301,300)) or b"png",frame.content,329,540)
        self.assertIsNone(self.observe());self.assertIsNone(self.service.latest(TARGET,self.g))
    def test_revocation_after_callback_before_cleanup_refuses_late(self):
        blocked=threading.Event();self.options["blocked"]=blocked;out=[]
        t=threading.Thread(target=lambda:out.append(self.observe(.2)));t.start()
        for _ in range(100):
            if self.sessions:break
            time.sleep(.001)
        time.sleep(.02);self.service.revoke();t.join(.4)
        self.assertEqual(out,[None]);self.assertFalse(self.service.ready())
        # No second capture may begin while native termination is uncertain.
        self.assertIsNone(self.observe(.07));self.assertEqual(len(self.sessions),1)
        blocked.set()
        for _ in range(100):
            if self.service.ready():break
            time.sleep(.005)
        self.assertIsNone(self.service.latest(TARGET,self.g))
    def test_scope_change_during_encode_returns_no_frame(self):
        def changed(frame):self.g+=1;return b"png",frame.content,329,540
        self.encode=changed
        self.assertIsNone(self.service.capture(TARGET,2,RECT,lambda:True,time.monotonic()+.3))
        self.assertIsNone(self.service.latest(TARGET,2))
    def test_unconfirmed_native_cleanup_latches_no_new_capture(self):
        # Stop returns but runtime never confirms is_finished.
        with patch.object(DummyControl,"is_finished",return_value=False):
            self.assertIsNone(self.observe(.08));time.sleep(.04)
            self.assertFalse(self.service.ready());self.assertIsNone(self.observe(.05))
            self.assertEqual(len(self.sessions),1)

class DpiTests(unittest.TestCase):
    def test_set_then_read_exact_pm_v2_even_already_set(self):
        u=Mock();u.SetProcessDpiAwarenessContext.return_value=1;u.GetThreadDpiAwarenessContext.return_value=-4
        u.AreDpiAwarenessContextsEqual.return_value=1
        self.assertTrue(initialize_physical_dpi(u))
        self.assertEqual(u.SetProcessDpiAwarenessContext.call_args.args[0].value,PMV2.value)
        u.SetProcessDpiAwarenessContext.return_value=0
        self.assertTrue(initialize_physical_dpi(u))
        u.AreDpiAwarenessContextsEqual.return_value=0
        with self.assertRaises(CaptureError):initialize_physical_dpi(u)
        with self.assertRaises(CaptureError):require_physical_dpi(u)
    def test_startup_refuses_before_native_imports(self):
        import seyvi_native_capture as native
        with patch.object(native.sys,"platform","win32"),patch.object(native,"initialize_physical_dpi",side_effect=CaptureError("synthetic")):
            self.assertEqual(native.main([]),2)

class PhasedActionTests(unittest.TestCase):
    def setUp(self):
        self.now=100.;self.rect=RECT;self.focus=11;self.input=42;self.g=2;self.seq=0;self.frame=None
        self.jpeg=b"before";self.result=Element("CalculatorResults","Text",21,(4,5,6),(105,110,190,140),"Display is 0",True,True)
        self.button=Element("num7Button","Button",21,(1,2,3),(120,220,150,250),"Seven",True,True)
        self.adapter=Mock();self.adapter.preflight.return_value=Preflight("unique scoped metadata found; values not inspected",2,1,1)
        self.adapter.read.side_effect=self.read;self.adapter.process.return_value=(PATH,101,CALC_FAMILY,ROOT)
        self.adapter.invoke7.side_effect=self.invoke
        self.gate=OneShotCalculator(clock=lambda:self.now,sleep=self.sleep)
        self.cancelled=False;self.observe_hook=None
    def sleep(self,n):self.now+=n
    def read(self,h):
        # Simulate the independently observed native ~462ms UIA read.
        self.now+=.462;return self.button,self.result
    def observe(self,deadline,guard):
        self.now+=.31;self.seq+=1
        if self.observe_hook:self.observe_hook()
        if not guard() or self.now>=deadline:return None
        self.frame=PreviewFrame(b"png",self.jpeg,self.seq,self.now,329,540,self.rect,"fresh-session",self.seq,int(self.now*10000000))
        return self.g,self.frame
    def latest(self):return (self.g,self.frame) if self.frame else None
    def scope(self):return not self.cancelled and self.focus==11 and self.rect==RECT and self.g==2
    def phase(self):return FreshPhase(2,RECT,self.observe,self.latest,self.scope,self.now+6,clock=lambda:self.now,sleep=self.sleep)
    def preview(self):return preview_calculator_fresh(TARGET,self.phase(),lambda h:TARGET,lambda:self.focus,lambda h:self.rect,
        self.adapter.preflight,self.adapter.read,self.adapter.process)
    def authorize(self):
        t=self.gate.authorize(self.preview(),confirmed=True,target=TARGET,generation=2)
        self.now+=3 # manual focus delay
        return t
    def invoke(self,snap,guard,commit,*,refresh):
        self.assertTrue(guard());self.assertTrue(refresh());self.assertTrue(guard());self.assertTrue(commit())
        self.assertFalse(commit());self.jpeg=b"after";self.result=dataclasses.replace(self.result,name="Display is 7")
    def run_action(self,t):
        return self.gate.run(t,latest=self.latest,identity=lambda h:TARGET,foreground=lambda:self.focus,
            geometry=lambda h:self.rect,adapter=self.adapter,input_stamp=lambda:self.input,
            cancelled=lambda:self.cancelled,fresh_observe=self.observe)
    def test_static_window_fresh_sessions_885ms_double_read_and_one_action(self):
        t=self.authorize();result=self.run_action(t)
        self.assertEqual(result.state,"observed");self.assertEqual(result.display,"7")
        self.assertGreater(result.after_sequence,result.before_sequence);self.assertGreaterEqual(self.seq,12)
        self.adapter.invoke7.assert_called_once();self.assertEqual(self.run_action(t).state,"refused")
    def test_fade_or_moved_scope_during_pair_refuses_before_dispatch(self):
        for reason in ("fade","geometry","focus","stop"):
            with self.subTest(reason=reason):
                self.setUp();t=self.authorize();start=self.seq
                def mutate():
                    if self.seq==start+2:
                        if reason=="fade":self.jpeg=b"fade"
                        elif reason=="geometry":self.rect=(101,100,301,300)
                        elif reason=="focus":self.focus=99
                        else:self.gate.cancel()
                self.observe_hook=mutate
                self.assertEqual(self.run_action(t).state,"refused");self.adapter.invoke7.assert_not_called()
    def test_stop_during_second_latest_read_invalidates_phase(self):
        p=self.phase();p.take();calls=0
        def latest():
            nonlocal calls
            calls+=1
            if calls==2:self.cancelled=True
            return self.latest()
        p.latest=latest
        self.assertIsNone(p.current())
        self.assertEqual(calls,2)

    def test_slow_scope_guard_crossing_deadline_is_not_current(self):
        p=self.phase()
        def slow_guard():
            self.now=p.deadline+.01
            return True
        p.guard=slow_guard
        self.assertFalse(p.scope())

    def test_scope_changes_after_final_latest_before_dispatch_refuse(self):
        t=self.authorize()
        def invoke(snap,guard,commit,*,refresh):
            self.assertTrue(refresh())
            self.cancelled=True
            self.assertFalse(guard())
            self.assertFalse(commit())
        self.adapter.invoke7.side_effect=invoke
        result=self.run_action(t)
        self.assertEqual(result.state,"refused")
        self.assertFalse(result.dispatch_started)

    def test_final_guard_rejects_age_accrued_after_refresh(self):
        t=self.authorize()
        def delayed(snap,guard,commit,*,refresh):
            self.assertTrue(refresh());self.sleep(1.01)
            self.assertFalse(guard());self.assertFalse(commit())
        self.adapter.invoke7.side_effect=delayed
        result=self.run_action(t);self.assertEqual(result.state,"refused");self.assertFalse(result.dispatch_started)
    def test_scope_changed_after_dispatch_never_claims_verified(self):
        t=self.authorize()
        def late(snap,guard,commit,*,refresh):
            self.invoke(snap,guard,commit,refresh=refresh);self.gate.cancel()
        self.adapter.invoke7.side_effect=late
        result=self.run_action(t);self.assertEqual(result.state,"uncertain");self.assertTrue(result.dispatch_started)
    def test_one_stale_phase_read_refused_not_global_age_extension(self):
        t=self.authorize()
        self.adapter.read.side_effect=lambda h:(self.sleep(1.01) or (self.button,self.result))
        self.assertEqual(self.run_action(t).state,"refused");self.adapter.invoke7.assert_not_called()
    def test_fresh_preview_cannot_use_legacy_stream(self):
        t=self.authorize()
        result=self.gate.run(t,latest=self.latest,identity=lambda h:TARGET,foreground=lambda:self.focus,
            geometry=lambda h:self.rect,adapter=self.adapter,input_stamp=lambda:self.input)
        self.assertEqual(result.state,"refused");self.adapter.invoke7.assert_not_called()
    def test_repeated_session_or_timestamp_cannot_settle(self):
        for cause in ("same_session","old_native","old_time"):
            with self.subTest(cause=cause):
                self.setUp();p=self.phase();first=p.take()
                def replay(deadline,guard):
                    self.now+=.1
                    if cause=="same_session":new=dataclasses.replace(first,timestamp=self.now,native_stamp=first.native_stamp+1)
                    elif cause=="old_native":new=dataclasses.replace(first,session_id=2,sequence=2,timestamp=self.now)
                    else:new=dataclasses.replace(first,session_id=2,sequence=2,native_stamp=first.native_stamp+1)
                    self.frame=new;return 2,new
                p.observe=replay
                with self.assertRaises(CaptureError):p.take(same=True)
if __name__=="__main__":unittest.main()
