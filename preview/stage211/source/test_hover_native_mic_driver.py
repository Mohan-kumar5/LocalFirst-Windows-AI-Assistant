"""Deterministic WinMM ABI simulation; no sound device or native DLL used."""
import ctypes
import threading
import unittest
from unittest.mock import patch

import hover_native_mic as mic
from hover_native_composer import Cancel, Cancelled


class Fn:
    def __init__(self, name, driver):
        self.name, self.driver = name, driver
    def __call__(self, *args):
        driver = self.driver
        driver.calls.append(self.name)
        count = driver.calls.count(self.name)
        if (self.name, count) in driver.errors:
            raise OSError("synthetic driver error")
        if (self.name, count) in driver.bad_results:
            return 1
        if self.name == "waveInOpen":
            args[0]._obj.value = 1
        elif self.name == "waveInPrepareHeader":
            driver.header = args[1]._obj
        elif self.name == "waveInReset" and driver.header is not None:
            driver.header.recorded = 16000
            driver.header.flags |= mic.WHDR_DONE
        return 0


class Driver:
    def __init__(self):
        self.calls, self.errors, self.bad_results, self.header = [], set(), set(), None
        for name in ("waveInOpen", "waveInPrepareHeader", "waveInAddBuffer",
                     "waveInStart", "waveInReset", "waveInUnprepareHeader", "waveInClose"):
            setattr(self, name, Fn(name, self))


class MicDriverTests(unittest.TestCase):
    def setUp(self):
        self.driver = Driver()
        self.finish, self.cancel = threading.Event(), Cancel()
        for patcher in (patch.object(mic, "_unreleased", []),
                        patch.object(mic.sys, "platform", "win32"),
                        patch.object(ctypes, "WinDLL", return_value=self.driver, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_mic(self, notify=None):
        return mic.record_pcm(self.finish, self.cancel, notify or self.finish.set)

    def test_success_ordinary_finish(self):
        self.assertEqual(len(self.run_mic()), 16044)
        self.assertEqual(self.driver.calls[-3:], ["waveInReset", "waveInUnprepareHeader", "waveInClose"])

    def test_late_finish_refuses(self):
        clock = [0.]
        def notify():
            clock[0] = 9.
            self.finish.set()
        with patch.object(mic.time, "monotonic", side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(mic.MicError, "limit reached"):
                self.run_mic(notify)
        self.assertEqual(self.driver.calls[-1], "waveInClose")

    def test_done_before_finish_refuses(self):
        def notify():
            self.driver.header.flags |= mic.WHDR_DONE
            self.finish.set()
        with self.assertRaisesRegex(mic.MicError, "limit reached"):
            self.run_mic(notify)

    def test_cleanup_exception_quarantines_and_attempts_close(self):
        self.driver.errors.add(("waveInReset", 2))
        with self.assertRaisesRegex(mic.MicError, "release unconfirmed"):
            self.run_mic()
        self.assertEqual(self.driver.calls[-3:], ["waveInReset", "waveInUnprepareHeader", "waveInClose"])
        self.assertEqual(len(mic._unreleased), 1)
        self.assertIs(mic._unreleased[0][2], self.driver.header)
        before = self.driver.calls[:]
        with self.assertRaisesRegex(mic.MicError, "cleanup unconfirmed"):
            self.run_mic()
        self.assertEqual(self.driver.calls, before)

    def test_unreturned_buffer_not_unprepared(self):
        self.driver.errors.add(("waveInReset", 1))
        self.driver.bad_results.add(("waveInReset", 2))
        with self.assertRaisesRegex(mic.MicError, "release unconfirmed"):
            self.run_mic()
        self.assertNotIn("waveInUnprepareHeader", self.driver.calls)
        self.assertEqual(self.driver.calls[-1], "waveInClose")
        self.assertEqual(len(mic._unreleased), 1)
        self.assertIs(mic._unreleased[0][2], self.driver.header)

    def test_close_failure_refuses_even_after_successful_reset(self):
        self.driver.bad_results.add(("waveInClose", 1))
        with self.assertRaisesRegex(mic.MicError, "release unconfirmed"):
            self.run_mic()
        self.assertEqual(len(mic._unreleased), 1)

    def test_unprepare_exception_still_attempts_close(self):
        self.driver.errors.add(("waveInUnprepareHeader", 1))
        with self.assertRaisesRegex(mic.MicError, "release unconfirmed"):
            self.run_mic()
        self.assertEqual(self.driver.calls[-1], "waveInClose")
        self.assertEqual(len(mic._unreleased), 1)

    def test_concurrent_device_refused(self):
        def notify():
            with self.assertRaisesRegex(mic.MicError, "already active"):
                mic.record_pcm(self.finish, Cancel(), self.finish.set)
            self.finish.set()
        self.run_mic(notify)
        self.assertEqual(self.driver.calls.count("waveInOpen"), 1)

    def test_cancel_during_cleanup_discards_result(self):
        original = self.driver.waveInClose
        def close(*args):
            rc = original(*args)
            self.cancel.stop()
            return rc
        from unittest.mock import Mock
        self.driver.waveInClose = Mock(side_effect=close)
        with self.assertRaises(Cancelled):
            self.run_mic()
        self.assertFalse(mic._unreleased)


if __name__ == '__main__':
    unittest.main()
