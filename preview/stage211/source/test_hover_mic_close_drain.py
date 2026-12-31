"""Exercise actual composer/controller events and local HTTP with injected mic cleanup."""
import threading,time,unittest
from unittest.mock import Mock,patch
from hover_native_composer import FloatingComposer
from hover_native_mic import MicReleaseUnconfirmed
import test_hover_native_mic as base


class CloseDrainTests(unittest.TestCase):
    setUp=base.NativeMicTests.setUp
    tearDown=base.NativeMicTests.tearDown
    wait=base.NativeMicTests.wait
    state=base.NativeMicTests.state

    def fixture(self,uncertain=False,announce=True):
        entered=threading.Event();release=threading.Event();cancelled=threading.Event()
        def record(finish,cancel,notify):
            self.recorded+=1
            if announce:notify()
            entered.set()
            if not cancel.event.wait(3):raise AssertionError("Expected explicit Stop")
            cancelled.set()
            if not release.wait(3):raise AssertionError("Fixture cleanup not released")
            if uncertain:raise MicReleaseUnconfirmed("synthetic uncertain release")
            cancel.check()
        self.record=record
        state=self.state()
        self.assertTrue(state.begin_mic("auto"));self.assertTrue(entered.wait(1))
        if announce:self.wait(state,lambda s:s.phase=="mic_live")
        worker=state.worker
        def clean():
            if state.cancel:state.cancel.stop()
            release.set();worker.join(3)
        self.addCleanup(clean)
        view=object.__new__(FloatingComposer)
        view.state=state;view.screen=Mock(running=False,status="Screen off")
        view.screen.poll.return_value=False;view.root=Mock()
        view.close_pending=False;view.closed=False;view.expanded=False;view.last_display=""
        for name in ("status","screen_label","model","project_box","project_var",
                     "send_btn","stop_btn","screen_btn","mic_btn","langbox","lang",
                     "refresh_btn","clear_btn","answer","prompt"):
            setattr(view,name,Mock())
        view.project_var.get.return_value=state.project
        view.prompt.get.return_value="";view.lang.get.return_value="auto"
        return view,state,release,cancelled,worker

    def test_close_waits_for_mic_cleanup_before_destroy(self):
        view,state,release,cancelled,worker=self.fixture()
        view.close()
        self.assertTrue(cancelled.wait(1))
        self.assertFalse(view.closed)
        self.assertTrue(view.close_pending)
        view.root.destroy.assert_not_called()
        view.tick();view.close();view.root.destroy.assert_not_called()
        self.assertEqual(self.speech.calls,[])
        release.set();worker.join(1)
        view.tick();self.assertTrue(view.closed);view.root.destroy.assert_called_once()
        self.assertEqual(self.speech.calls,[])

    def test_close_while_mic_check_and_cancel_drains(self):
        view,state,release,cancelled,worker=self.fixture(announce=False)
        self.assertEqual(state.phase,"mic_check")
        view.close();self.assertTrue(cancelled.wait(1))
        view.root.destroy.assert_not_called()
        release.set();worker.join(1);view.tick()
        view.root.destroy.assert_called_once()

    def test_uncertain_cleanup_stays_visible_before_second_explicit_close(self):
        view,state,release,cancelled,worker=self.fixture(uncertain=True)
        view.close();self.assertTrue(cancelled.wait(1));release.set();worker.join(1)
        view.tick()
        self.assertTrue(state.mic_quarantined)
        self.assertFalse(view.closed);self.assertFalse(view.close_pending)
        view.root.destroy.assert_not_called()
        self.assertIn("MIC RELEASE UNCONFIRMED",view.status.configure.call_args.kwargs["text"])
        self.assertEqual(view.mic_btn.configure.call_args.kwargs["state"],"disabled")
        view.close();view.root.destroy.assert_called_once()
        self.assertFalse(self.speech.calls)

    def test_screen_settles_first_does_not_close_while_mic_draining(self):
        view,state,release,cancelled,worker=self.fixture()
        view.screen.running=True
        view.close();self.assertTrue(cancelled.wait(1))
        view.screen.running=False;view.tick()
        view.root.destroy.assert_not_called();self.assertTrue(view.close_pending)
        release.set();worker.join(1);view.tick();view.root.destroy.assert_called_once()

    def test_screen_cleanup_uncertain_retains_warning_before_second_close(self):
        view,state,release,cancelled,worker=self.fixture()
        view.screen.running=True;view.screen.quarantined=False
        view.close();self.assertTrue(cancelled.wait(1))
        release.set();worker.join(1)
        view.screen.running=False;view.screen.quarantined=True
        view.screen.status="synthetic stale screen status"
        view.tick()
        self.assertFalse(view.closed);self.assertFalse(view.close_pending)
        view.root.destroy.assert_not_called()
        for expanded in (False,True):
            view.expanded=expanded;view.redraw()
            self.assertIn("SCREEN CLEANUP UNCONFIRMED",view.screen_label.configure.call_args.kwargs["text"])
            self.assertEqual(view.screen_btn.configure.call_args.kwargs["state"],"disabled")
        view.close();view.root.destroy.assert_called_once()
        self.assertEqual(self.speech.calls,[])

    def test_close_pending_refuses_new_work_while_screen_drains(self):
        view,state,release,cancelled,worker=self.fixture()
        view.screen.running=True
        view.close();self.assertTrue(cancelled.wait(1))
        release.set();worker.join(1);view.tick()
        self.assertTrue(view.close_pending);self.assertFalse(state.running)
        generation=state.generation
        view.prompt.get.return_value="Explain symmetrical components"
        with patch.object(state.client,"open_browser") as opener:
            view.send();view.refresh();view.mic();view.screen_click();view.open_hover()
            opener.assert_not_called()
        self.assertEqual(state.generation,generation)
        self.assertEqual(self.recorded,1)
        self.assertFalse(self.speech.calls)
        self.assertEqual(view.send_btn.configure.call_args.kwargs["state"],"disabled")
        self.assertEqual(view.mic_btn.configure.call_args.kwargs["state"],"disabled")
        view.screen.running=False;view.tick();view.root.destroy.assert_called_once()

if __name__=="__main__":unittest.main()
