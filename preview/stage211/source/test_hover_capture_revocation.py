"""Synthetic fresh WGC capture revocation and closed-callback regression tests."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from hover_fresh_capture import FreshSelectedCapture
from test_hover_fresh_capture import TARGET, RECT, FakeWGC, ticks

class CaptureRevocationTests(unittest.TestCase):
    def setUp(self):
        self.sessions=[];self.encodes=[]
        def factory(**kwargs):
            cap=FakeWGC(kwargs);self.sessions.append(cap);return cap
        self.service=FreshSelectedCapture(factory,self.encode,lambda h:TARGET,
             lambda h:RECT,lambda t,g:True,native_clock=ticks)
    def encode(self,frame):
        self.encodes.append(frame.content)
        return b"png",frame.content,329,540
    def capture(self):
        return self.service.capture(TARGET,2,RECT,lambda:True,time.monotonic()+.5)
    def test_revoke_during_initial_geometry_does_not_rearm_attempt(self):
        calls=0
        def geometry(h):
            nonlocal calls
            calls+=1
            if calls==1:self.service.revoke()
            return RECT
        self.service.geometry=geometry
        self.assertIsNone(self.capture())
        self.assertEqual(self.sessions,[])
        self.assertEqual(self.encodes,[])
        self.assertTrue(self.service.ready())
    def test_closed_session_late_callback_does_not_encode(self):
        def close_before_frame(cap):
            cap.handlers["on_closed"]()
            cap.control.finished=True
            return cap.control
        with patch.object(FakeWGC,"start_free_threaded",close_before_frame):
            self.assertIsNone(self.capture())
        self.sessions[0].late()
        self.assertEqual(self.encodes,[])
        self.assertIsNone(self.service.latest(TARGET,2))
        self.assertTrue(self.service.ready())
    def test_late_callback_on_closed_during_encoding_is_discarded(self):
        def encode(frame):
            self.sessions[0].handlers["on_closed"]()
            return self.encode(frame)
        self.service.encode=encode
        self.assertIsNone(self.capture())
        self.assertIsNone(self.service.latest(TARGET,2))
    def test_fresh_attempt_after_explicit_revoke_can_succeed(self):
        self.assertIsNotNone(self.capture())
        self.service.revoke()
        self.assertIsNone(self.service.latest(TARGET,2))
        self.assertIsNotNone(self.capture())
        self.assertEqual(len(self.sessions),2)
