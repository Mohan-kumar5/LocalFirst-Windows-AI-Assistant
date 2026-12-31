"""Synthetic unit tests only: no provider, credentials, network or UI."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from threading import Barrier

from hover_provider_session_fixture import (
    CATALOG, MAX_HISTORY, MAX_TEXT, MockProviderSessions, MockSessionError,
    Message,
)


class MockProviderSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = MockProviderSessions()

    def connect(self, p, n, model="chat"):
        self.s.connect_mock(p, n, approved=True)
        return self.s.select(p, n, model)

    def turn(self, prompt="Synthetic Q", answer="Synthetic A"):
        ticket = self.s.start(prompt)
        self.s.complete(ticket, answer)
        return ticket

    def test_catalog_labels_and_costs(self):
        initial = self.s.snapshot()
        self.assertTrue(initial["mock_only"])
        self.assertEqual(initial["provider_requests"], 0)
        self.assertEqual(len(initial["slots"]), 26)
        self.assertEqual(set(CATALOG), {p for p, _, _ in initial["slots"]})
        self.assertTrue(all(state == "unconnected" for _, _, state in initial["slots"]))
        self.assertFalse(initial["active_ready"])
        route = self.connect("claude", 5, "fast")
        state = self.s.snapshot()
        self.assertEqual((state["active_provider"], state["active_account"],
                          state["active_model"], state["destination"], state["cost"]),
                         ("claude", 5, "mock-claude-fast",
                          "mock://claude/slot/5", route.cost))
        self.assertTrue(state["active_ready"])
        self.assertIn("no actual request or charge", state["cost"])

    def test_unknown_unconnected_invalid_models_and_consent(self):
        for p, n in (("unknown", 1), ("gpt", 6), ("gpt", True),
                     ("copilot", 4), ([], 1), ("gemini", 0)):
            with self.subTest(p=p, n=n):
                with self.assertRaises(MockSessionError):
                    self.s.connect_mock(p, n, approved=True)
        with self.assertRaises(MockSessionError):
            self.s.connect_mock("gpt", 1, approved=1)
        with self.assertRaises(MockSessionError):
            self.s.select("gpt", 1)
        self.connect("gpt", 1)
        with self.assertRaises(MockSessionError):
            self.s.select("gpt", 1, "real-gpt")
        self.assertEqual(self.s.snapshot()["active_model"], "mock-gpt-chat")

    def test_isolate_same_provider_and_cross_provider(self):
        self.connect("claude", 1)
        self.turn("A private synthetic fact", "mock response 1")
        self.connect("claude", 2)
        self.assertEqual(self.s.history(), ())
        self.turn("A different synthetic fact", "mock response 2")
        self.connect("gemini", 1)
        self.assertEqual(self.s.history(), ())
        self.s.select("claude", 1)
        self.assertEqual(self.s.history(), (
            Message("user", "A private synthetic fact"),
            Message("assistant", "mock response 1")))
        self.s.select("claude", 2)
        self.assertEqual(self.s.history()[0].text, "A different synthetic fact")

    def test_handoff_preview_only_exact_selected_messages(self):
        self.connect("gpt", 1)
        self.turn("fact 1", "answer 1")
        self.turn("fact 2", "answer 2")
        self.connect("gemini", 2)
        self.turn("existing destination", "destination answer")
        before = self.s.history()
        review = self.s.preview_handoff("gpt", 1, [1, 2])
        self.assertEqual(review.context, (Message("assistant", "answer 1"),
                                          Message("user", "fact 2")))
        self.assertEqual(self.s.history(), before)
        self.assertEqual(review.destination.scope.slot, 2)
        self.assertTrue(self.s.finish_handoff(review, approved=True, excerpts=[m.text for m in review.context]))
        self.assertEqual(self.s.history(), before + (
            Message("reviewed-assistant", "answer 1"),
            Message("reviewed-user", "fact 2")))
        with self.assertRaises(MockSessionError):
            self.s.finish_handoff(review, approved=True, excerpts=[m.text for m in review.context])
        self.s.select("gpt", 1)
        self.assertEqual(len(self.s.history()), 4)

    def test_handoff_denial_and_nonboolean_approval(self):
        self.connect("gpt", 1)
        self.turn()
        self.connect("gpt", 2)
        for consent in (False, 1, "yes", None):
            review = self.s.preview_handoff("gpt", 1, [0])
            self.assertFalse(self.s.finish_handoff(review, approved=consent))
            self.assertEqual(self.s.history(), ())
            with self.assertRaises(MockSessionError):
                self.s.finish_handoff(review, approved=True, excerpts=[m.text for m in review.context])

    def test_handoff_invalid_source_and_indices(self):
        self.connect("gpt", 1)
        self.turn()
        self.connect("gpt", 2)
        for indices in ([], [2], [-1], [True], [0, 0], [1, 0], {0}, None):
            with self.subTest(indices=indices):
                with self.assertRaises(MockSessionError):
                    self.s.preview_handoff("gpt", 1, indices)
        with self.assertRaises(MockSessionError):
            self.s.preview_handoff("gpt", 2, [0])
        with self.assertRaises(MockSessionError):
            self.s.preview_handoff("gpt", 3, [0])

    def test_handoff_forged_and_frozen(self):
        self.connect("gpt", 1)
        self.turn()
        self.connect("gemini", 1)
        review = self.s.preview_handoff("gpt", 1, [0])
        with self.assertRaises(FrozenInstanceError):
            review.context = ()
        with self.assertRaises(MockSessionError):
            self.s.finish_handoff(replace(review), approved=True, excerpts=[m.text for m in review.context])
        self.assertTrue(self.s.finish_handoff(review, approved=True, excerpts=[m.text for m in review.context]))

    def test_handoff_invalidated_switch_cancel_new_turn_sign_out(self):
        for action in ("switch", "cancel", "start", "sign-out"):
            with self.subTest(action=action):
                self.s = MockProviderSessions()
                self.connect("gpt", 1)
                self.turn()
                self.connect("gemini", 1)
                review = self.s.preview_handoff("gpt", 1, [0])
                if action == "switch":
                    self.s.select("gpt", 1)
                    self.s.select("gemini", 1)
                elif action == "cancel":
                    self.s.cancel()
                elif action == "start":
                    self.s.start("another synthetic request")
                else:
                    self.s.sign_out_mock("gpt", 1)
                with self.assertRaises(MockSessionError):
                    self.s.finish_handoff(review, approved=True, excerpts=[m.text for m in review.context])
                self.assertEqual(self.s.history(), ())

    def test_switch_and_cancel_discard_late_results(self):
        self.connect("gpt", 1)
        self.s.connect_mock("gemini", 1, approved=True)
        t = self.s.start("old prompt")
        self.s.select("gemini", 1)
        with self.assertRaises(MockSessionError):
            self.s.complete(t, "late response")
        self.assertEqual(self.s.history(), ())
        self.s.select("gpt", 1)
        self.assertEqual(self.s.history(), ())
        new = self.s.start("new prompt")
        self.s.cancel()
        with self.assertRaises(MockSessionError):
            self.s.complete(new, "late response")
        self.assertEqual(self.s.history(), ())
        self.turn("valid new", "verified new")
        self.assertEqual(len(self.s.history()), 2)

    def test_sign_out_erases_only_own_scope_and_invalidates_results(self):
        self.connect("gpt", 1)
        self.turn("scope 1", "answer 1")
        self.connect("gpt", 2)
        self.turn("scope 2", "answer 2")
        self.s.select("gpt", 1)
        stale = self.s.start("in flight")
        self.s.sign_out_mock("gpt", 1)
        self.assertIsNone(self.s.snapshot()["active_account"])
        with self.assertRaises(MockSessionError):
            self.s.select("gpt", 1)
        self.connect("gpt", 1)
        with self.assertRaises(MockSessionError):
            self.s.complete(stale, "late result")
        self.assertEqual(self.s.history(), ())
        self.s.select("gpt", 2)
        self.assertEqual(self.s.history()[0].text, "scope 2")

    def test_failure_blocks_no_fallback_and_no_paid_request(self):
        for reason in ("unavailable", "unauthorized", "rate-limited"):
            with self.subTest(reason=reason):
                self.s = MockProviderSessions()
                self.connect("claude", 1)
                self.s.connect_mock("claude", 2, approved=True)
                self.s.connect_mock("gpt", 1, approved=True)
                t = self.s.start("synthetic trial")
                self.s.fail(t, reason)
                state = self.s.snapshot()
                self.assertEqual(state["active_provider"], "claude")
                self.assertFalse(state["active_ready"])
                self.assertFalse(state["pending"])
                self.assertEqual(state["provider_requests"], 0)
                with self.assertRaises(MockSessionError):
                    self.s.start("retry")
                with self.assertRaises(MockSessionError):
                    self.s.complete(t, "late result")
                if reason == "rate-limited":
                    for slot in (1, 2, 3):
                        with self.assertRaises(MockSessionError):
                            self.s.select("claude", slot)
                    self.s.sign_out_mock("claude", 1)
                    with self.assertRaises(MockSessionError):
                        self.s.connect_mock("claude", 1, approved=True)
                self.s.select("gpt", 1)
                self.assertEqual(self.s.history(), ())

    def test_one_pending_and_forged_ticket_rejected(self):
        self.connect("copilot", 1)
        t = self.s.start("mock prompt")
        with self.assertRaises(MockSessionError):
            self.s.start("overlap")
        with self.assertRaises(MockSessionError):
            self.s.complete(replace(t), "fake")
        with self.assertRaises(MockSessionError):
            self.s.preview_handoff("gpt", 1, [0])
        self.s.complete(t, "real fixture response")
        with self.assertRaises(MockSessionError):
            self.s.complete(t, "replay")
        self.assertEqual(len(self.s.history()), 2)

    def test_no_persistence_or_cross_instance_ticket(self):
        self.connect("gpt", 1)
        self.turn()
        earlier = self.s.start("pending")
        other = MockProviderSessions()
        other.connect_mock("gpt", 1, approved=True)
        other.select("gpt", 1)
        self.assertEqual(other.history(), ())
        t = other.start("different")
        with self.assertRaises(MockSessionError):
            other.complete(earlier, "foreign")
        other.complete(t, "valid")
        self.assertEqual(other.history()[0].text, "different")

    def test_bounded_messages_and_histories(self):
        self.connect("gemini", 1)
        for invalid in ("", "  ", "x" * (MAX_TEXT + 1), 1, None):
            with self.assertRaises(MockSessionError):
                self.s.start(invalid)
        for i in range(MAX_HISTORY // 2 + 3):
            self.turn(f"Q{i}", f"A{i}")
        self.assertEqual(len(self.s.history()), MAX_HISTORY)
        self.assertEqual(self.s.history()[0].text, "Q3")
        t = self.s.start("last mock")
        with self.assertRaises(MockSessionError):
            self.s.complete(t, "x" * (MAX_TEXT + 1))
        self.s.complete(t, "valid")
        self.assertEqual(len(self.s.history()), MAX_HISTORY)

    def test_pre_cancelled_ticket_concurrent_late_completion(self):
        self.connect("antigravity", 3)
        t = self.s.start("old")
        barrier = Barrier(2)
        def cancel():
            self.s.cancel()
            barrier.wait()
        def late():
            barrier.wait()
            try:
                self.s.complete(t, "late")
            except MockSessionError:
                return False
            return True
        with ThreadPoolExecutor(max_workers=2) as pool:
            c = pool.submit(cancel)
            f = pool.submit(late)
            c.result(timeout=2)
            self.assertFalse(f.result(timeout=2))
        self.assertEqual(self.s.history(), ())


if __name__ == "__main__":
    unittest.main()
