"""Authenticated loopback with injected recording release error; no native devices."""
import unittest
from unittest.mock import Mock

import hover_native_mic as mic
from hover_native_composer import FloatingComposer
import test_hover_native_mic as base


class MicQuarantineTests(unittest.TestCase):
    setUp=base.NativeMicTests.setUp
    tearDown=base.NativeMicTests.tearDown
    wait=base.NativeMicTests.wait
    state=base.NativeMicTests.state
    def record(self,finish,cancel,notify):
        self.recorded+=1;notify()
        # Model ownership becoming uncertain while stopping capture, after the
        # UI explicitly presses Finish or Stop. No device/audio is accessed.
        import time
        until=time.monotonic()+2
        while not finish.is_set() and not cancel.event.is_set():
            if time.monotonic()>until:
                raise AssertionError("test timed out")
            time.sleep(.005)
        raise mic.MicReleaseUnconfirmed("Microphone release unconfirmed. Close the floating control; no audio sent.")

    def quarantine(self,stop):
        state=self.state()
        self.assertTrue(state.begin_mic("auto"))
        self.wait(state,lambda s:s.phase=="mic_live")
        self.assertTrue(state.stop_wait() if stop else state.finish_mic())
        self.wait(state,lambda s:not s.running)
        self.assertEqual(self.speech.calls,[])
        self.assertIsNone(state.transcript)
        self.assertIn("release unconfirmed",state.status.lower())
        return state

    def check_blocked_after_refresh(self,stop):
        state=self.quarantine(stop)
        self.assertTrue(state.refresh())
        self.wait(state,lambda s:not s.running)
        self.assertTrue(state.ready.speech_available)
        self.assertFalse(state.begin_mic("ta-IN"))
        self.assertEqual(self.recorded,1)
        self.assertEqual(self.speech.calls,[])
        self.assertIsNone(state.transcript)

    # The baseline should fail precisely at the re-open guard.
    def test_finish_cleanup_uncertainty_blocks_after_refresh(self):
        self.check_blocked_after_refresh(False)

    def test_stop_cleanup_uncertainty_blocks_after_refresh(self):
        self.check_blocked_after_refresh(True)

    def test_ordinary_error_text_cannot_set_release_quarantine(self):
        def refused(*args):
            raise mic.MicError("Synthetic error mentions release unconfirmed")
        self.record=refused
        state=self.state()
        self.assertTrue(state.begin_mic("auto"))
        self.wait(state,lambda s:not s.running)
        self.assertFalse(state.mic_quarantined)
        state.refresh();self.wait(state,lambda s:not s.running)
        self.assertTrue(state.can_mic)
        self.assertEqual(self.speech.calls,[])

    def test_refresh_and_late_result_cannot_clear_quarantine(self):
        state=self.quarantine(False)
        old=state.generation
        state.refresh();self.wait(state,lambda s:not s.running)
        state.events.put((old,"result","late transcript"))
        state.events.put((state.generation,"result","unexpected transcript"))
        state.poll()
        self.assertTrue(state.mic_quarantined)
        self.assertFalse(state.can_mic)
        self.assertIsNone(state.transcript)
        self.assertEqual(self.speech.calls,[])

    def test_warning_and_disabled_button_persist_compact_expanded(self):
        state=self.quarantine(True)
        state.refresh();self.wait(state,lambda s:not s.running)
        # Exercise production redraw with headless widget sinks, not real Tk.
        view=object.__new__(FloatingComposer)
        view.state=state;view.screen=Mock(running=False,status="Screen off")
        view.close_pending=False;view.last_display=""
        for name in ("status","screen_label","model","project_box","project_var",
                     "send_btn","stop_btn","screen_btn","mic_btn","langbox",
                     "refresh_btn","clear_btn","answer"):
            setattr(view,name,Mock())
        view.project_var.get.return_value=state.project
        for expanded in (False,True):
            view.expanded=expanded
            view.redraw()
            self.assertIn("MIC RELEASE UNCONFIRMED",view.status.configure.call_args.kwargs["text"])
            self.assertEqual(view.mic_btn.configure.call_args.kwargs["state"],"disabled")
            self.assertEqual(view.mic_btn.configure.call_args.kwargs["text"],"Mic !")


if __name__=="__main__":unittest.main()
