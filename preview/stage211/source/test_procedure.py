"""Pure unit tests; no OS inputs or provider calls."""
import dataclasses
import unittest
from seyvi_procedure import CounterProcedureJournal, ProcedureHint

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.journal=CounterProcedureJournal()
        self.nonce="a"*32
        self.other="b"*32

    def record(self, nonce=None, before=7, expected=8, actual=8, tick=100):
        return self.journal._record_verified(nonce or self.nonce,before,expected,actual,tick)

    def offer(self):
        self.assertTrue(self.record())
        self.assertTrue(self.record(self.other,8,9,9,101))
        self.assertEqual(self.journal.state,"review")

    def test_two_independent_successes_and_explicit_keep(self):
        self.assertIsNone(self.journal.hint())
        self.assertFalse(self.journal.review("keep"))
        self.assertTrue(self.record())
        self.assertEqual(self.journal.state,"learning")
        self.assertIsNone(self.journal.hint())
        self.assertTrue(self.record(self.other,8,9,9,101))
        self.assertIsNone(self.journal.hint())
        self.assertTrue(self.journal.review("keep"))
        hint=self.journal.hint()
        self.assertEqual(hint,ProcedureHint())
        self.assertEqual(set(dataclasses.asdict(hint)),{"operation","check"})
        self.assertNotIn(self.nonce,str(hint))
        self.assertNotIn(self.other,str(hint))
        self.assertFalse(self.journal.review("keep"))

    def test_skip_suppresses_new_offer(self):
        self.offer()
        self.assertTrue(self.journal.review("skip"))
        self.assertFalse(self.record("c"*32,9,10,10,102))
        self.assertEqual(self.journal.state,"declined")
        self.assertIsNone(self.journal.hint())
        self.assertFalse(self.journal.review("keep"))

    def test_duplicate_receipt_not_counted(self):
        self.assertTrue(self.record())
        self.assertFalse(self.record(tick=101))
        self.assertEqual(self.journal.state,"learning")

    def test_malformed_or_unverified_receipt(self):
        for bad in ["x", "A"*32, "f"*33, "g"*32, 42, ["a"], "a"*32+"\n"]:
            self.assertFalse(self.journal._record_verified(bad,7,8,8,100))
        for values in [(True,2,2),(7,8,9),(7,9,9),(-1,0,0),(9999,10000,10000),(7,8,True)]:
            self.assertFalse(self.record(before=values[0],expected=values[1],actual=values[2]))
        self.assertEqual(self.journal.state,"learning")
        self.assertTrue(self.record())
        self.assertEqual(self.journal.state,"learning")

    def test_clock_rollback_nan_and_equal(self):
        self.assertTrue(self.record())
        for tick in [100,99,float("nan"),float("inf"),None,True,-1,10**500]:
            self.assertFalse(self.record(self.other,8,9,9,tick))
        self.assertEqual(self.journal.state,"learning")

    def test_invalid_review_and_saved_no_record_or_replay(self):
        self.offer()
        for value in [None, True, "KEEP", ["keep"], "run"]:
            self.assertFalse(self.journal.review(value))
        self.assertEqual(self.journal.state,"review")
        self.assertTrue(self.journal.review("keep"))
        self.assertFalse(self.record("c"*32,9,10,10,102))
        self.assertEqual(self.journal.hint(),self.journal.hint())
        self.assertEqual(self.journal._receipt_ids,set())
        self.assertIsNone(self.journal._last_tick)

    def test_new_session_has_no_saved_state(self):
        self.offer()
        self.journal.review("keep")
        self.assertEqual(CounterProcedureJournal().state,"learning")
        self.assertIsNone(CounterProcedureJournal().hint())

if __name__ == "__main__":
    unittest.main()
