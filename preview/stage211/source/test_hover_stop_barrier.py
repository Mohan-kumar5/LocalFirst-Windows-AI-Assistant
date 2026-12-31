"""Real authenticated localhost requests, synthetic account bridges only."""
import threading
import time
from urllib.error import HTTPError
from unittest.mock import patch
import test_hover_account_hub as hub_tests

class StopBarrierTests(hub_tests.AccountHubTests):
    # Run inherited tests as regressions too; no real provider or credentials.
    def test_resume_cannot_overtake_stop_cleanup(self):
        entered=threading.Event(); release=threading.Event(); out=[]
        original=self.hub.cancel
        def delayed():
            entered.set()
            if not release.wait(4):raise RuntimeError("test barrier timed out")
            return original()
        p=self.prepare("gpt",1)
        with patch.object(self.hub,"cancel",side_effect=delayed):
            t=threading.Thread(target=lambda:out.append(self.call({},path="/api/stop")))
            t.start()
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaises(HTTPError) as ctx:self.call({},path="/api/resume")
                self.assertEqual(ctx.exception.code,409)
                self.assertTrue(self.app.approvals.stopped)
                self.assertEqual(self.started,[])
            finally:
                release.set();t.join(5)
            self.assertFalse(t.is_alive())
        self.assertTrue(out[0]["stopped"])
        self.assertTrue(self.call({},path="/api/resume")["ok"])
        self.assertFalse(self.op(p,"begin",confirmed=True,plan_consent=True)["ok"])
        self.assertEqual(self.prepare("gemini",2)["state"],"prepared")

    def test_failed_cleanup_stays_stopped_until_fresh_successful_stop(self):
        self.prepare("gpt",1)
        with patch.object(self.hub,"cancel",side_effect=RuntimeError("synthetic cleanup fault")):
            with self.assertRaises(HTTPError) as ctx:self.call({},path="/api/stop")
            self.assertEqual(ctx.exception.code,500)
        with self.assertRaises(HTTPError) as ctx:self.call({},path="/api/resume")
        self.assertEqual(ctx.exception.code,409)
        self.assertTrue(self.app.approvals.stopped)
        self.assertTrue(self.call({},path="/api/stop")["stopped"])
        self.assertTrue(self.call({},path="/api/resume")["ok"])
        self.assertEqual(self.prepare("gemini",4)["state"],"prepared")
        self.assertEqual(self.started,[])

    def test_pre_stop_request_cannot_prepare_after_completed_resume(self):
        entered=threading.Event();release=threading.Event();out=[]
        original=self.hub.dispatch
        def delayed(data,stopped):
            if data.get("op")=="prepare" and data.get("provider")=="gpt":
                entered.set()
                if not release.wait(4):raise RuntimeError("test gate timeout")
            return original(data,stopped)
        with patch.object(self.hub,"dispatch",side_effect=delayed):
            t=threading.Thread(target=lambda:out.append(self.prepare("gpt",1)))
            t.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertTrue(self.call({},path="/api/stop")["stopped"])
                self.assertTrue(self.call({},path="/api/resume")["ok"])
                fresh=self.prepare("gemini",2)
                self.assertEqual(fresh["state"],"prepared")
            finally:
                release.set();t.join(5)
            self.assertFalse(t.is_alive())
        self.assertFalse(out[0]["ok"])
        self.assertIsNone(out[0]["ticket"])
        self.assertEqual(self.started,[])
        self.assertEqual(self.op(fresh,"status")["state"],"prepared")
