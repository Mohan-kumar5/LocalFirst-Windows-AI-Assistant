"""Read-only visual settling fixture tests; no native capture or input."""
from dataclasses import replace
import unittest
from hover_capture_types import WindowIdentity
from hover_screen_settle import (
    VisualFrame, observe_change, region_changed, mean_delta, ObservationError,
)


class SettleTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.target = WindowIdentity(11, 12, 13, "Example", "Synthetic")
        self.base = self.make(1, 0)

    def make(self, seq, luminance, **kwargs):
        return replace(VisualFrame(
            self.target, 3, seq, self.now, (-100, 20, 540, 380),
            640, 360, bytes([luminance]) * 2560), **kwargs)

    def sleep(self, delay):
        self.now += delay

    def run_obs(self, observer, **kwargs):
        return observe_change(self.base, observer, clock=lambda: self.now,
                              sleep=self.sleep, **kwargs)

    def sequence(self, samples):
        stream = iter(samples)
        def read():
            try:
                seq, value, kwargs = next(stream)
                # Synthetic arrival has a strictly increasing frame timestamp.
                self.now += .01
                return self.make(seq, value, **kwargs)
            except StopIteration:
                return None
        return read

    def test_change_then_distinct_stable(self):
        out = self.run_obs(self.sequence([(2, 35, {}), (3, 36, {})]))
        self.assertEqual(out.state, "changed-then-stable")
        self.assertTrue(out.changed)
        self.assertTrue(out.settled)
        self.assertEqual(out.distinct_frames, 2)
        self.assertLess(out.elapsed_s, 1.5)
        self.assertFalse(hasattr(out, "success"))

    def test_identical_id_does_not_prove_stability(self):
        changed = self.make(2, 50, timestamp=self.now + .01)
        def duplicate():
            return changed
        self.now += .02
        out = self.run_obs(duplicate, timeout=.5)
        self.assertEqual(out.state, "changed-timeout")
        self.assertEqual(out.distinct_frames, 1)
        self.assertFalse(out.settled)

    def test_wrong_payload_same_id_refused(self):
        out = self.run_obs(lambda: replace(self.base, whole=b"z"*2560))
        self.assertEqual(out.state, "invalid-frame")

    def test_wrong_hwnd_pid_birth_generation_or_geometry(self):
        for changes in (
            {"target": replace(self.target, hwnd=999)},
            {"target": replace(self.target, pid=999)},
            {"target": replace(self.target, born=999)},
            {"generation": 4},
            {"window_rect": (-101, 20, 539, 380)},
            {"width": 639},
            {"height": 359},
        ):
            with self.subTest(changes=changes):
                self.now = 10.0
                self.base = self.make(1, 0)
                out = self.run_obs(self.sequence([(2, 50, changes)]))
                self.assertEqual(out.state, "scope-changed")
                self.assertFalse(out.settled)

    def test_old_or_future_frame_rejected(self):
        for timestamp in (8.0, 12.0):
            with self.subTest(timestamp=timestamp):
                self.now = 10.
                self.base = self.make(1, 0)
                out = self.run_obs(lambda: self.make(2, 50, timestamp=timestamp))
                self.assertEqual(out.state, "stale-frame")
                self.assertFalse(out.settled)
        self.now = 12.0
        out = self.run_obs(lambda: self.fail("stale baseline must not read"))
        self.assertEqual(out.state, "stale-baseline")

    def test_frame_sequence_or_timestamp_regression(self):
        out = self.run_obs(self.sequence([(2, 50, {}), (1, 50, {})]))
        self.assertEqual(out.state, "old-frame")
        self.now = 10.0
        self.base = self.make(1, 0)
        out = self.run_obs(self.sequence([(2, 50, {"timestamp": self.now})]))
        self.assertEqual(out.state, "old-frame")

    def test_roi_small_change_then_stable(self):
        roi = (10, 10, 210, 110)
        blank = bytes(16000)
        changed = b"\x64" * 3 + bytes(15997)
        self.base = replace(self.base, roi_rect=roi, region=blank)
        out = self.run_obs(self.sequence([
            (2, 0, {"roi_rect": roi, "region": changed}),
            (3, 0, {"roi_rect": roi, "region": changed}),
        ]))
        self.assertEqual(out.state, "changed-then-stable")
        self.assertTrue(out.settled)
        self.assertTrue(region_changed(blank, changed))
        self.assertFalse(region_changed(blank, b"\x64" * 2 + bytes(15998)))

    def test_roi_changing_not_stable(self):
        roi = (10, 10, 210, 110)
        blank = bytes(16000)
        a = b"\x64" * 3 + bytes(15997)
        b = bytes(6) + b"\x64" * 3 + bytes(15991)
        self.base = replace(self.base, roi_rect=roi, region=blank)
        out = self.run_obs(self.sequence([
            (2, 0, {"roi_rect": roi, "region": a}),
            (3, 0, {"roi_rect": roi, "region": b}),
        ]))
        self.assertEqual(out.state, "changed-timeout")
        self.assertFalse(out.settled)

    def test_unchanged_or_missing_frames_timeout(self):
        out = self.run_obs(self.sequence([(2, 0, {}), (3, 1, {})]))
        self.assertEqual(out.state, "unchanged-timeout")
        self.assertFalse(out.changed)
        self.assertFalse(out.settled)
        self.assertAlmostEqual(out.elapsed_s, 1.5)
        self.now = 10.0
        self.base = self.make(1, 0)
        out = self.run_obs(lambda: None, timeout=.25)
        self.assertEqual(out.state, "unchanged-timeout")
        self.assertEqual(out.distinct_frames, 0)

    def test_cancel_before_and_after_observation(self):
        out = self.run_obs(lambda: self.fail("no reads after cancel"),
                           cancelled=lambda: True)
        self.assertEqual(out.state, "cancelled")
        stop = False
        def read():
            nonlocal stop
            stop = True
            self.now += .01
            return self.make(2, 100)
        out = self.run_obs(read, cancelled=lambda: stop)
        self.assertEqual(out.state, "cancelled")
        self.assertEqual(out.distinct_frames, 0)
        self.assertFalse(out.settled)

    def test_cancel_when_stable_result_would_arrive(self):
        stop = False
        def read():
            nonlocal stop
            self.now += .01
            stop = self.now > 10.1
            return self.make(3 if stop else 2, 100)
        out = self.run_obs(read, cancelled=lambda: stop)
        self.assertEqual(out.state, "cancelled")
        self.assertTrue(out.changed)
        self.assertFalse(out.settled)

    def test_deadline_expires_while_observing(self):
        def late():
            self.now += 1.6
            return self.make(2, 100)
        out = self.run_obs(late)
        self.assertEqual(out.state, "unchanged-timeout")
        self.assertFalse(out.settled)

    def test_malformed_fingerprint_or_roi_refused(self):
        for changes in ({"whole": b"x"}, {"roi_rect": (0, 0, 1000, 20)},
                        {"region": bytes(16000)}, {"sequence": True}):
            with self.subTest(changes=changes):
                out = self.run_obs(lambda: self.make(2, 50, **changes))
                self.assertEqual(out.state, "invalid-frame")
        with self.assertRaises(ObservationError):
            mean_delta(b"x", b"yy")
        with self.assertRaises(ObservationError):
            self.run_obs(lambda: None, timeout=float("nan"))

    def test_reader_failure_is_honest(self):
        def broken():
            raise RuntimeError("private details")
        out = self.run_obs(broken)
        self.assertEqual(out.state, "observation-unavailable")
        self.assertFalse(out.settled)
        self.assertNotIn("private", repr(out))


class NativeAdapterVisualTests(unittest.TestCase):
    """Real production adapter exercised with mock WGC events/thumbnail decoder."""
    def setUp(self):
        from test_native_capture import Source
        from seyvi_native_capture import NativeCapture
        from unittest.mock import Mock
        self.now=20.0
        self.target=WindowIdentity(21,22,23,"Fixture","Fixture")
        self.identity=self.target
        self.rect=(0,0,640,360)
        self.ctrl=Mock()
        def factory(**kwargs):
            self.native=Source(**kwargs)
            return self.native
        self.cap=NativeCapture(lambda hwnd:self.identity,factory,
                   lambda content:(bytes([content]),b"fixture_jpeg",640,360),
                   clock=lambda:self.now,geometry=lambda hwnd:self.rect)
        self.decoded=[]
        def decoder(png,w,h,roi):
            self.decoded.append((png,w,h,roi))
            return png*2560,png*16000 if roi is not None else None
        self.decoder=decoder

    def push(self,value):
        self.now+=.01
        self.native.events["on_frame_arrived"](value,self.ctrl)

    def test_no_capture_start_by_visual_sample(self):
        self.assertIsNone(self.cap.visual_sample(decoder=self.decoder))
        self.assertEqual(self.decoded,[])
        self.assertFalse(self.cap.active)

    def test_actual_adapter_path_geometry_and_readonly_motion(self):
        self.cap.start(self.target)
        self.push(0)
        g,frame=self.cap.latest()
        self.assertEqual(frame.window_rect,self.rect)
        self.assertEqual(self.native.kw["window_hwnd"],self.target.hwnd)
        baseline=self.cap.visual_sample(decoder=self.decoder,expected_generation=g,expected_target=self.target)
        self.assertEqual(baseline.whole,bytes(2560))
        self.assertEqual(baseline.window_rect,self.rect)
        self.assertEqual(baseline.target,self.target)
        pending=iter((50,50))
        self.push(next(pending))
        def sleep(delay):
            self.now+=delay
            try:self.push(next(pending))
            except StopIteration:pass
        out=self.cap.wait_visual_change(baseline,decoder=self.decoder,sleep=sleep)
        self.assertEqual(out.state,"changed-then-stable")
        self.assertEqual(out.distinct_frames,2)
        self.assertEqual(len(self.decoded),3)
        self.assertTrue(self.cap.active)

    def test_geometry_invalid_before_decode(self):
        self.cap.start(self.target)
        self.push(0)
        self.rect=(1,0,641,360)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=self.decoder)
        self.assertEqual(self.decoded,[])

    def test_geometry_invalid_during_decode(self):
        self.cap.start(self.target)
        self.push(0)
        def moved(*args):
            self.rect=(1,0,641,360)
            return self.decoder(*args)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=moved)

    def test_changed_geometry_during_capture_not_stamped(self):
        self.cap.start(self.target)
        def moving(value):
            self.rect=(4,0,644,360)
            return bytes([value]),b"fixture_jpeg",640,360
        self.cap.encode=moving
        self.push(0)
        self.assertIsNone(self.cap.latest()[1].window_rect)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=self.decoder)

    def test_stop_during_decode_discards_result(self):
        self.cap.start(self.target)
        self.push(0)
        def stopped(*args):
            self.cap.stop()
            return self.decoder(*args)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=stopped)
        self.assertFalse(self.cap.active)
        self.assertIsNone(self.cap.latest())

    def test_window_identity_changes_during_decode(self):
        self.cap.start(self.target)
        self.push(0)
        def changed(*args):
            self.identity=replace(self.target,born=99)
            return self.decoder(*args)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=changed)
        self.assertIsNone(self.cap.latest())

    def test_stopped_old_generation_cannot_decode_next_session(self):
        self.cap.start(self.target)
        self.push(0)
        original=self.cap.latest()[0]
        self.cap.stop()
        self.native.control.is_finished.return_value=True
        self.cap.reap()
        self.cap.start(self.target)
        self.push(0)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=self.decoder,expected_generation=original)
        self.assertEqual(self.decoded,[])

    def test_no_new_model_or_raw_preview_returned(self):
        self.cap.start(self.target)
        self.push(0)
        with self.assertRaises(ObservationError):
            self.cap.visual_sample(decoder=lambda *_:(b"invalid",None))
        sample=self.cap.visual_sample(decoder=self.decoder)
        self.assertFalse(hasattr(sample,"png"))
        self.assertFalse(hasattr(sample,"jpeg"))
        self.assertEqual(len(sample.whole),2560)



if __name__ == "__main__":
    unittest.main()
