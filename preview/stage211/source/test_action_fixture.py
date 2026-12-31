"""Cloud tests for own-counter action; not native Windows execution."""
from dataclasses import replace
import unittest
from unittest.mock import Mock
from seyvi_annotation_fixture import Scope, TargetSnapshot, Rect
from seyvi_action_fixture import Observation, OwnCounterGate, ReviewedCountdownGate

class CounterActionTests(unittest.TestCase):
    def setUp(self):
        self.obs = Observation(Scope(12, 34, Rect(100,200,800,600),96,True,True),
                               TargetSnapshot(56,34,12,Rect(200,300,100,50),True), 7)
        self.gate = OwnCounterGate(12,34,56)
        self.invoke = Mock()
    def prepare(self):
        return self.gate.prepare(self.obs, 100)
    def apply(self, p, before=None, after=None, now=101):
        read = Mock(side_effect=[self.obs if before is None else before,
                                 replace(self.obs,count=8) if after is None else after])
        return self.gate.approve_and_apply(p.nonce, read, self.invoke, lambda: now)
    def test_success_and_replay(self):
        p = self.prepare()
        r = self.apply(p)
        self.assertEqual((r.status,r.before,r.expected,r.observed),("verified",7,8,8))
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_called_once()
    def test_requires_plan_and_matching_nonce(self):
        self.assertEqual(self.gate.approve_and_apply("bad",Mock(),self.invoke).status,"refused")
        p=self.prepare()
        self.assertEqual(self.gate.approve_and_apply("bad",Mock(),self.invoke).status,"refused")
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_not_called()
    def test_cancel(self):
        p=self.prepare()
        self.gate.cancel()
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_not_called()
    def test_replaced_plan_invalidates_previous(self):
        p=self.prepare()
        q=self.prepare()
        self.assertNotEqual(p.nonce,q.nonce)
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_not_called()
    def test_stale_time(self):
        for now in [108,109,99,False,None,float("nan")]:
            with self.subTest(now=now):
                self.assertEqual(self.apply(self.prepare(),now=now).status,"refused")
        self.invoke.assert_not_called()
    def test_tick_rollback(self):
        p=self.prepare()
        self.assertTrue(self.gate.current(self.obs,105))
        self.assertFalse(self.gate.current(self.obs,104))
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_not_called()
    def test_precondition_changes(self):
        s,t=self.obs.scope,self.obs.target
        choices=[replace(self.obs,count=8),replace(self.obs,count=True),
                 *[replace(self.obs,scope=replace(s,**kw)) for kw in
                   [dict(foreground=False),dict(visible=False),dict(hwnd=13),dict(pid=35),
                    dict(dpi=144),dict(client=Rect(101,200,800,600))]],
                 *[replace(self.obs,target=replace(t,**kw)) for kw in
                   [dict(hwnd=57),dict(pid=35),dict(root=13),dict(visible=False),
                    dict(client=Rect(201,300,100,50))]]]
        for obs in choices:
            with self.subTest(obs=obs):
                self.assertEqual(self.apply(self.prepare(),before=obs).status,"refused")
        self.invoke.assert_not_called()
    def test_invalid_target_or_counter_at_prepare(self):
        for obs in [replace(self.obs,count=9999),replace(self.obs,count=-1),
                    replace(self.obs,count=True),replace(self.obs,target=replace(self.obs.target,
                    client=Rect(0,0,100,50))),replace(self.obs,target=replace(self.obs.target,hwnd=12))]:
            self.assertIsNone(self.gate.prepare(obs,100))
    def test_postcondition_wrong_count_not_verified_or_retried(self):
        for n in [7,9,True]:
            p=self.prepare()
            self.assertEqual(self.apply(p,after=replace(self.obs,count=n)).status,"unverified")
            self.assertEqual(self.apply(p).status,"refused")
        self.assertEqual(self.invoke.call_count,3)
    def test_postcondition_focus_or_identity_changed(self):
        p=self.prepare()
        after=replace(self.obs,count=8,scope=replace(self.obs.scope,foreground=False))
        self.assertEqual(self.apply(p,after=after).status,"unverified")
    def test_unavailable_before_action(self):
        p=self.prepare()
        r=self.gate.approve_and_apply(p.nonce,Mock(side_effect=RuntimeError()),self.invoke)
        self.assertEqual(r.status,"refused")
        self.invoke.assert_not_called()
    def test_uncertain_action_exception_is_not_retried(self):
        p=self.prepare()
        self.invoke.side_effect=RuntimeError()
        self.assertEqual(self.apply(p).status,"unverified")
        self.assertEqual(self.apply(p).status,"refused")
        self.invoke.assert_called_once()
    def test_real_inprocess_counter_state(self):
        state = {"count": 7}
        def read():
            return replace(self.obs,count=state["count"])
        def increment():
            state["count"] += 1
        p=self.gate.prepare(read(),100)
        r=self.gate.approve_and_apply(p.nonce,read,increment,lambda:101)
        self.assertEqual((r.status,state["count"]),("verified",8))
        self.assertEqual(self.gate.approve_and_apply(p.nonce,read,increment,lambda:102).status,"refused")
        self.assertEqual(state["count"],8)
    def test_upper_bound(self):
        self.obs=replace(self.obs,count=9998)
        p=self.prepare()
        self.assertEqual(self.apply(p,after=replace(self.obs,count=9999)).status,"verified")
        self.assertIsNone(self.gate.prepare(replace(self.obs,count=9999),100))


class CountdownTests(unittest.TestCase):
    def setUp(self):
        self.obs = Observation(Scope(12,34,Rect(100,200,800,600),96,True,True),
                               TargetSnapshot(56,34,12,Rect(200,300,100,50),True),7)
        self.gate = ReviewedCountdownGate(12,34,56)
        self.value = self.obs
        self.invoke = Mock(side_effect=self.increment)
        self.now = 100.0
        self.read = Mock(side_effect=lambda: self.value)

    def increment(self):
        self.value = replace(self.value,count=self.value.count+1)

    def clock(self):
        return self.now

    def arm(self):
        p = self.gate.prepare(self.value,self.now)
        self.assertTrue(self.gate.arm(p.nonce,self.read,self.clock))
        return p

    def step(self,p,t):
        self.now=t
        return self.gate.step(p.nonce,self.read,self.invoke,self.clock)

    def advance(self,p):
        base=self.now
        for n in range(1,6):
            self.assertEqual(self.step(p,base+n*.24).status,"waiting")
        return self.step(p,base+1.25)

    def test_verified_delay_and_no_replay(self):
        p=self.arm()
        self.assertEqual(self.step(p,100).status,"waiting")
        self.invoke.assert_not_called()
        r=self.advance(p)
        self.assertEqual((r.status,r.before,r.expected,r.observed),("verified",7,8,8))
        self.assertEqual(self.step(p,101.3).status,"obsolete")
        self.invoke.assert_called_once()

    def test_learning_from_two_verified_gate_runs_only(self):
        first=self.arm()
        self.assertEqual(self.advance(first).status,"verified")
        self.assertEqual(self.gate.procedure.state,"learning")
        self.assertEqual(self.step(first,101.3).status,"obsolete")
        self.assertEqual(self.gate.procedure.state,"learning")
        self.now=102
        second=self.arm()
        self.assertEqual(self.advance(second).status,"verified")
        self.assertEqual(self.gate.procedure.state,"review")
        self.assertIsNone(self.gate.procedure.hint())
        self.assertTrue(self.gate.procedure.review("keep"))
        self.assertIsNotNone(self.gate.procedure.hint())
        self.assertIsNone(self.gate.pending)
        self.assertEqual(self.value.count,9)
        self.assertEqual(self.invoke.call_count,2)
        self.assertEqual(self.step(second,104).status,"obsolete")
        self.now=104
        third=self.gate.prepare(self.value,self.now)
        self.assertEqual(self.step(third,104.1).status,"refused")
        self.assertEqual(self.invoke.call_count,2)

    def test_refusal_and_uncertain_action_do_not_learn(self):
        p=self.arm()
        self.gate.user_input()
        self.assertEqual(self.step(p,100.2).status,"obsolete")
        self.assertEqual(self.gate.procedure.state,"learning")
        self.now=101
        q=self.arm()
        self.invoke.side_effect=RuntimeError()
        self.assertEqual(self.advance(q).status,"unverified")
        self.assertEqual(self.gate.procedure.state,"learning")
        self.assertIsNone(self.gate.procedure.hint())

    def test_pending_without_approval(self):
        p=self.gate.prepare(self.value,self.now)
        self.assertEqual(self.step(p,100.1).status,"refused")
        self.invoke.assert_not_called()

    def test_no_immediate_bypass(self):
        p=self.arm()
        self.assertEqual(self.gate.approve_and_apply(p.nonce,self.read,self.invoke,self.clock).status,"refused")
        self.invoke.assert_not_called()

    def test_user_input_cancels_armed_only(self):
        self.assertFalse(self.gate.user_input())
        p=self.arm()
        self.assertEqual(self.step(p,100.2).status,"waiting")
        self.assertTrue(self.gate.user_input())
        self.assertFalse(self.gate.user_input())
        self.assertEqual(self.step(p,101.25).status,"obsolete")
        self.invoke.assert_not_called()

    def test_stop(self):
        p=self.arm()
        self.gate.cancel()
        self.assertEqual(self.step(p,100.2).status,"obsolete")
        self.invoke.assert_not_called()

    def test_stale_timer_does_not_cancel_new(self):
        p=self.arm()
        self.now=100.1
        q=self.arm()
        self.assertEqual(self.step(p,100.2).status,"obsolete")
        self.assertEqual(self.step(q,100.2).status,"waiting")
        self.assertEqual(self.gate.pending.nonce,q.nonce)
        self.invoke.assert_not_called()

    def test_stale_target_or_focus(self):
        for change in [replace(self.obs,count=8),
                       replace(self.obs,scope=replace(self.obs.scope,foreground=False)),
                       replace(self.obs,scope=replace(self.obs.scope,dpi=144)),
                       replace(self.obs,target=replace(self.obs.target,client=Rect(201,300,100,50)))]:
            self.value=self.obs
            self.now=100
            p=self.arm()
            self.value=change
            self.assertEqual(self.step(p,100.2).status,"refused")
        self.invoke.assert_not_called()

    def test_stalled_or_non_monotonic_clock(self):
        for t in [100.31,101.25,108,99,float("nan"),True]:
            self.now=100
            p=self.arm()
            self.assertEqual(self.step(p,t).status,"refused")
        self.invoke.assert_not_called()

    def test_late_approval(self):
        p=self.gate.prepare(self.value,100)
        self.now=107
        self.assertFalse(self.gate.arm(p.nonce,self.read,self.clock))
        self.assertIsNone(self.gate.pending)
        self.invoke.assert_not_called()

    def test_double_approval_revokes(self):
        p=self.arm()
        self.assertFalse(self.gate.arm(p.nonce,self.read,self.clock))
        self.assertEqual(self.step(p,100.2).status,"obsolete")
        self.invoke.assert_not_called()

    def test_read_failure(self):
        p=self.arm()
        self.read.side_effect=RuntimeError()
        self.assertEqual(self.step(p,100.2).status,"refused")
        self.invoke.assert_not_called()

    def test_second_read_dispatch_stall(self):
        p=self.arm()
        for n in range(1,6):
            self.assertEqual(self.step(p,100+n*.24).status,"waiting")
        self.assertEqual(self.gate.step(p.nonce,self.read,self.invoke,
            Mock(side_effect=[101.25,101.6])).status,"refused")
        self.invoke.assert_not_called()

    def test_uncertain_action_no_retry(self):
        p=self.arm()
        self.invoke.side_effect=RuntimeError()
        self.assertEqual(self.advance(p).status,"unverified")
        self.assertEqual(self.step(p,101.4).status,"obsolete")
        self.invoke.assert_called_once()

if __name__ == "__main__":
    unittest.main()
