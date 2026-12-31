"""Actual authenticated loopback selected Claude dummy record review.

No real credentials, native storage, CLI, provider network, or model access.
"""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import Mock
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_account_hub import AccountReviewHub
from hover_claude_slot_review import ClaudeSlotReview
from hover_siwc_account_ui import SIWCAccountUIBridge
from hover_gemini_account_ui import GeminiAccountUIBridge
from test_hover_provider_store import ProtectedAPIProfiles,LocalFileCAS,SyntheticProtector
from test_core import FakeModels

class ClaudeSlotReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);self.path=root/"dummy-claude.bin";self.raw=LocalFileCAS(self.path)
        self.store=ProtectedAPIProfiles(self.raw,SyntheticProtector())
        self.keys={2:"synthetic-claude-developer-key-two",4:"synthetic-claude-developer-key-four"}
        for slot,key in self.keys.items():
            self.store.save_selected("claude",slot,"claude-sonnet-5-6",key,expected_revision=0,authorized=True)
        self.initial=self.path.read_bytes()
        self.read=Mock(wraps=self.store._read);self.store._read=self.read
        self.gpt_factory=Mock(side_effect=AssertionError("No GPT provider or account access"))
        self.gemini_factory=Mock(side_effect=AssertionError("No Gemini provider or account access"))
        self.opener=Mock(side_effect=AssertionError("No browser launch"))
        self.dialog=Mock(side_effect=AssertionError("No native dialog"))
        self.gpt=SIWCAccountUIBridge(self.gpt_factory,fixture_only=True,handoff=self.opener)
        self.gemini=GeminiAccountUIBridge(self.gemini_factory,self.opener,self.dialog,fixture_only=True)
        self.claude=ClaudeSlotReview(self.store,fixture_only=True)
        self.hub=AccountReviewHub(dict(gpt=self.gpt,gemini=self.gemini,claude=self.claude))
        (root/"workspace").mkdir();self.models=FakeModels()
        self.server=LocalServer(0,LocalFirst(root/"workspace",models=self.models),account_ui_hub=self.hub)
        self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.t.join(2)
        for guard in (self.gpt_factory,self.gemini_factory,self.opener,self.dialog):guard.assert_not_called()
        self.assertEqual(self.models.calls,[])
    def request(self,data=None,path="/api/siwc-account-ui",*,auth=True,origin=True):
        headers={"Content-Type":"application/json"}
        if auth:headers["X-LocalFirst-Token"]=self.server.token
        if origin:headers["Origin"]=self.server.origin
        req=Request(self.server.origin+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
        with build_opener(ProxyHandler({})).open(req,timeout=4) as response:return json.load(response)
    def prepare(self,slot,provider="claude"):
        return self.request(dict(op="prepare",provider=provider,slot=slot))
    def action(self,p,op="inspect",**kwargs):
        data=dict(op=op,provider=p["provider"],slot=p["slot"],ticket=p["ticket"])
        if op=="inspect":data["confirmed"]=True
        data.update(kwargs);return self.request(data)

    def test_all_five_exact_selected_slots_and_no_secret_or_write(self):
        readiness=self.request(path="/api/provider-connections")
        self.assertEqual(readiness["account_hub"]["providers"],["gpt","gemini","claude"])
        self.assertEqual(readiness["claude_slot_review"],{"fixture_only":True})
        self.assertEqual(readiness["provider_requests"],0)
        self.assertFalse(readiness["authorization_enabled"])
        for slot in range(1,6):
            before=self.read.call_count
            p=self.prepare(slot);self.assertEqual(p["state"],"prepared")
            self.assertEqual(self.read.call_count,before)
            r=self.action(p);self.assertEqual(r["state"],"record_saved" if slot in self.keys else "no_local_key")
            self.assertEqual(r["slot"],slot);self.assertTrue(r["read_only"])
            self.assertFalse(r["identity_verified"]);self.assertFalse(r["billing_verified"]);self.assertFalse(r["models_verified"])
            self.assertFalse(r["inference_enabled"]);self.assertIsNone(r["active_model"]);self.assertEqual(r["usage_state"],"unverified")
            for secret in [*self.keys.values(),"binding","revision","claude-sonnet-5-6"]:
                self.assertNotIn(secret,json.dumps(r))
            self.assertFalse(self.action(p)["ok"]) # one use
            self.assertEqual(self.path.read_bytes(),self.initial)
        print(json.dumps({"actual_authenticated_loopback":True,"fixture_only":True,"selected_slots":5,
             "dummy_saved_slots":[2,4],"no_local_key_slots":[1,3,5],"identity_billing_model_unverified":True,
             "provider_requests":0,"no_mutations":True}))

    def test_wrong_provider_slot_hold_switch_cancel_stop_and_replay(self):
        g=self.prepare(1,"gpt");self.assertEqual(g["state"],"prepared")
        self.assertFalse(self.prepare(2)["ok"])
        self.assertFalse(self.action(g,provider="claude")["ok"])
        self.assertEqual(self.action(g,"cancel")["state"],"cancelled")
        p=self.prepare(2);self.assertTrue(p["ok"])
        self.assertFalse(self.prepare(3)["ok"]);self.assertFalse(self.prepare(2,"gpt")["ok"])
        self.assertFalse(self.action(p,slot=4)["ok"]);self.assertFalse(self.action(p,provider="gemini")["ok"])
        self.assertFalse(self.action(p,confirmed=False)["ok"])
        self.assertFalse(self.action(p,"begin",confirmed=True,plan_consent=True)["ok"])
        self.assertFalse(self.action(p,"remove",confirmed=True)["ok"])
        self.assertFalse(self.action(p,"inspect",confirmed=True,key="untrusted")["ok"])
        self.assertEqual(self.read.call_count,0)
        self.assertEqual(self.action(p,"cancel")["state"],"cancelled")
        self.assertFalse(self.action(p)["ok"])
        q=self.prepare(4);self.request({},path="/api/stop")
        self.assertFalse(self.action(q)["ok"]);self.assertFalse(self.prepare(3)["ok"])
        self.request({},path="/api/resume");p2=self.prepare(3)
        self.assertEqual(self.action(p2)["state"],"no_local_key")
        self.assertFalse(self.action(q)["ok"]);self.assertEqual(self.path.read_bytes(),self.initial)
        for path in ("/api/chat","/api/chat-stream","/api/vision","/api/agent-preferences"):
            with self.assertRaises(HTTPError) as e:self.request({},path)
            self.assertEqual(e.exception.code,403)
        for auth,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as e:self.request({"op":"prepare","provider":"claude","slot":1},auth=auth,origin=origin)
            self.assertEqual(e.exception.code,403)

    def test_tampered_missing_wrong_store_and_changed_snapshot_fail_closed(self):
        p=self.prepare(2);self.path.write_bytes(self.initial[:-1]+bytes([self.initial[-1]^1]))
        self.assertEqual(self.action(p)["state"],"failed")
        p=self.prepare(2);self.path.unlink()
        self.assertEqual(self.action(p)["state"],"failed");self.assertFalse(self.path.exists())
        self.path.write_bytes(self.initial)
        self.store.save_selected("gemini",1,"gemini-helium","synthetic-wrong-provider-key",expected_revision=0,authorized=True)
        mixed=self.path.read_bytes();p=self.prepare(2)
        self.assertEqual(self.action(p)["state"],"failed");self.assertEqual(self.path.read_bytes(),mixed)
        self.path.write_bytes(self.initial);p=self.prepare(2)
        raw,records=self.read()
        self.read.side_effect=[(raw,records),(b"changed",records)]
        self.assertEqual(self.action(p)["state"],"failed");self.assertEqual(self.path.read_bytes(),self.initial)
        self.read.side_effect=None
        with self.assertRaises(ValueError):ClaudeSlotReview(self.store,fixture_only=False)

    def test_actual_dummy_provider_pause_preserved_and_native_objects_refused(self):
        from localfirst_siwc_usage import _ProtectedUsagePause
        from localfirst_siwc_vault import VaultError
        from localfirst_dpapi_fixture import _DPAPICandidate
        from localfirst_windows_vault import _NativeStore
        from contextlib import nullcontext
        path=self.path.with_name("dummy-gpt-pause.bin")
        cas=LocalFileCAS(path);cas.usage_lease=lambda:nullcontext()
        pause=_ProtectedUsagePause("urn:uuid:aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",cas,SyntheticProtector())
        pause.initialize_new_installation(confirmed=True)
        with pause.lease():pause.begin()
        pending=path.read_bytes();status=pause.status();self.assertEqual(status.state,"pending")
        self.assertEqual(self.action(self.prepare(4))["state"],"record_saved")
        self.assertEqual(path.read_bytes(),pending)
        self.assertEqual(_ProtectedUsagePause("urn:uuid:aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",cas,SyntheticProtector()).status(),status)
        with self.assertRaises(VaultError):pause.begin()
        # Uninitialized class objects model native adapters without opening any root.
        for store,protector in ((object.__new__(_NativeStore),SyntheticProtector()),
                                (self.raw,object.__new__(_DPAPICandidate))):
            with self.assertRaises(ValueError):ClaudeSlotReview(ProtectedAPIProfiles(store,protector))

    def test_expired_review_does_not_unlock_another_provider_silently(self):
        now=[10.0];self.hub._clock=lambda:now[0];self.claude._clock=lambda:now[0]
        p=self.prepare(4);now[0]+=121
        self.assertFalse(self.prepare(1,"gpt")["ok"])
        self.assertFalse(self.action(p)["ok"])
        self.assertEqual(self.read.call_count,0)
        self.assertEqual(self.prepare(1)["state"],"prepared")
        self.assertEqual(self.path.read_bytes(),self.initial)

if __name__=="__main__":unittest.main()
