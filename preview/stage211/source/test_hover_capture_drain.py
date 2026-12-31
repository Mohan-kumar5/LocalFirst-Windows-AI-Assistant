"""Synthetic WGC callback lifetime: native is_finished need not drain Python."""
import threading
import time
import unittest
from types import SimpleNamespace
from hover_fresh_capture import FreshSelectedCapture
from test_hover_fresh_capture import FakeWGC, TARGET, RECT, ticks

class CallbackDrainTests(unittest.TestCase):
    def setUp(self):
        self.entered=threading.Event()
        self.release=threading.Event()
        self.returned=threading.Event()
        self.sessions=[]
        self.encodes=[]
        def factory(**kw):
            cap=FakeWGC(kw)
            self.sessions.append(cap)
            def start():
                if len(self.sessions)==1:
                    def callback():
                        try:
                            cap.handlers["on_frame_arrived"](SimpleNamespace(timespan=ticks(),content=b"first"),
                                SimpleNamespace(stop=lambda:None))
                        finally:self.returned.set()
                    threading.Thread(target=callback,daemon=True).start()
                    if not self.entered.wait(.3):raise RuntimeError("callback fixture failed")
                    cap.handlers["on_closed"]()
                    cap.control.finished=True
                    return cap.control
                return FakeWGC.start_free_threaded(cap)
            cap.start_free_threaded=start
            return cap
        def encode(frame):
            self.encodes.append(frame.content)
            if frame.content==b"first":
                self.entered.set()
                self.release.wait(2)
            return b"png",frame.content,329,540
        self.service=FreshSelectedCapture(factory,encode,lambda h:TARGET,lambda h:RECT,
            lambda t,g:True,native_clock=ticks)
        self.addCleanup(self.release.set)
    def observe(self,seconds=.3):
        return self.service.capture(TARGET,2,RECT,lambda:True,time.monotonic()+seconds)
    def test_closed_native_session_with_active_encoder_never_reopens(self):
        self.assertIsNone(self.observe(.12))
        self.assertTrue(self.entered.is_set())
        self.assertFalse(self.returned.is_set())
        self.assertFalse(self.service.ready())
        self.assertIsNone(self.observe(.15))
        self.assertEqual(len(self.sessions),1)
        self.release.set()
        self.assertTrue(self.returned.wait(.5))
        time.sleep(.03)
        self.assertIsNone(self.service.latest(TARGET,2))
        self.assertFalse(self.service.ready()) # uncertain drain quarantines service
        self.assertEqual(self.encodes,[b"first"])
    def test_closed_callback_drained_before_deadline_allows_fresh_capture(self):
        def release_soon():
            self.entered.wait(.3)
            time.sleep(.035)
            self.release.set()
        threading.Thread(target=release_soon,daemon=True).start()
        self.assertIsNone(self.observe(.5))
        self.assertTrue(self.returned.wait(.5))
        self.assertTrue(self.service.ready())
        result=self.observe(.3)
        self.assertIsNotNone(result)
        self.sessions[0].late()
        self.assertEqual(self.encodes,[b"first",b"same"])
        self.assertEqual(self.service.latest(TARGET,2),result)
