"""Synthetic only. File fixture tests storage contract, not Windows ACL/DPAPI."""
import hashlib,hmac,os,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from hover_provider_store import (ProtectedAPIProfiles,CONTEXT,SlotMetadata,
                                  _open_native_candidate)
from hover_provider_adapters import Profile,ProviderError,ProviderSessions,create_live_sessions
from test_hover_provider_adapters import response
from localfirst_siwc_vault import _encode

class SyntheticProtector:
    """Test-only deterministic HMAC envelope + XOR; NOT production encryption."""
    def protect(self,data,context):
        masked=bytes(x^0xA5 for x in data)
        return hmac.digest(b"synthetic-only",context+masked,"sha256")+masked
    def unprotect(self,sealed,context):
        tag,masked=sealed[:32],sealed[32:]
        if not hmac.compare_digest(tag,hmac.digest(b"synthetic-only",context+masked,"sha256")):
            raise ValueError("synthetic protection failed")
        return bytes(x^0xA5 for x in masked)

class LocalFileCAS:
    """Actual temporary file and atomic replace, single-process fixture only."""
    _lock=threading.Lock()
    def __init__(self,path):self.path=path
    def read(self):return self.path.read_bytes() if self.path.exists() else None
    def compare_exchange(self,expected,replacement):
        with self._lock:
            if self.read()!=expected:return False
            tmp=self.path.with_suffix(".tmp")
            tmp.write_bytes(replacement);os.replace(tmp,self.path)
            return True

class ProviderStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"api.bin";self.raw=LocalFileCAS(self.path)
        self.protector=SyntheticProtector();self.store=ProtectedAPIProfiles(self.raw,self.protector)
    def fresh(self):return ProtectedAPIProfiles(LocalFileCAS(self.path),SyntheticProtector())
    def save(self,provider="claude",slot=1,revision=0,key=None,model=None,authorized=True):
        return self.store.save_selected(provider,slot,model or ("claude-sonnet-5-6" if provider=="claude" else "gemini-4-neon"),
                   key or f"synthetic-only-key-{provider}-{slot}-{revision}",expected_revision=revision,authorized=authorized)
    def test_10_user_selected_slots_restart_and_no_plaintext_metadata(self):
        expected={}
        for provider in ("claude","gemini"):
            for slot in range(1,6):
                self.assertFalse(self.store.metadata(provider,slot).saved)
                expected[provider,slot]=self.save(provider,slot)
        data=self.path.read_bytes()
        s=self.fresh()
        for (provider,slot),meta in expected.items():
            self.assertEqual(meta,s.metadata(provider,slot))
            p=s.selected_profile(provider,slot,expected_revision=meta.revision)
            c=s(p)
            self.assertEqual(c.key,f"synthetic-only-key-{provider}-{slot}-0")
            self.assertNotIn(c.key.encode(),data);self.assertNotIn(c.key,repr(c))
            self.assertNotIn(c.key,repr(meta));self.assertNotIn(p.binding,repr(meta))
            self.assertEqual(meta.verification,"not-verified")
    def test_replace_signout_restart_isolated_and_old_replay_refused(self):
        a=self.save();b=self.save("gemini");p=self.store.selected_profile("claude",1,expected_revision=a.revision)
        replacement=self.save(revision=a.revision)
        with self.assertRaises(ProviderError):self.fresh()(p)
        signed=self.store.sign_out_selected("claude",1,expected_revision=replacement.revision,authorized=True)
        self.assertFalse(signed.saved);self.assertEqual(self.fresh().metadata("claude",1),signed)
        self.assertEqual(self.fresh().metadata("gemini",1),b)
        with self.assertRaises(ProviderError):self.save()
        c=self.save(revision=signed.revision)
        self.assertGreater(c.revision,replacement.revision)
        with self.assertRaises(ProviderError):self.fresh()(p)
    def test_duplicate_cross_provider_and_invalid_without_mutation(self):
        a=self.save(key="synthetic-only-duplicate");before=self.path.read_bytes()
        for kwargs in (dict(provider="gemini",key="synthetic-only-duplicate"),
                       dict(slot=2,key="invalid\nvalue"),dict(slot=True),dict(slot=6),dict(provider="chatgpt"),
                       dict(slot=2,model="gemini-helium"),dict(slot=2,authorized=1),
                       dict(revision=0,key="synthetic-only-other"),dict(slot=2,revision=False)):
            with self.assertRaises(ProviderError):self.save(**kwargs)
            self.assertEqual(self.path.read_bytes(),before)
        with self.assertRaises(ProviderError):self.store.sign_out_selected("claude",1,expected_revision=a.revision,authorized=False)
    def test_exact_binding_revision_model_only(self):
        m=self.save();p=self.store.selected_profile("claude",1,expected_revision=m.revision)
        for args in (("claude",2,p.model,p.binding,p.revision),
                     ("gemini",1,"gemini-4-neon",p.binding,p.revision),
                     ("claude",1,"claude-opus-5-6",p.binding,p.revision),
                     ("claude",1,p.model,"f"*32,p.revision),
                     ("claude",1,p.model,p.binding,p.revision+1)):
            with self.assertRaises(ProviderError):self.store(Profile(*args))
    def test_tamper_and_wrong_entropy(self):
        self.save();raw=self.path.read_bytes()
        for content in (raw[:-1]+bytes([raw[-1]^1]),self.protector.protect(b'{"version":1,"serial":0,"slots":{}}',b"Hover|SIWC|installation|v1"),
                        self.protector.protect(b'{"version":1,"version":1,"serial":0,"slots":{}}',CONTEXT)):
            self.path.write_bytes(content)
            with self.assertRaises(ProviderError):self.fresh().metadata("claude",1)
        self.path.write_bytes(raw)
    def test_corrupt_authenticated_schema_rejected(self):
        self.save();key="synthetic-only-key-claude-1-0"
        from localfirst_siwc_vault import _json
        d=_json(self.protector.unprotect(self.path.read_bytes(),CONTEXT),32768)
        d["slots"]["gemini:2"]=dict(d["slots"]["claude:1"],model="gemini-4-neon",revision=2)
        d["serial"]=2
        self.path.write_bytes(self.protector.protect(_encode(d),CONTEXT))
        with self.assertRaises(ProviderError):self.fresh().metadata("gemini",2)
    def test_cas_conflict_and_uncertain_commit_require_reopen(self):
        a=self.save()
        with patch.object(self.raw,"compare_exchange",return_value=False):
            with self.assertRaises(ProviderError):self.save(revision=a.revision)
        with self.assertRaises(ProviderError):self.store.metadata("claude",1)
        self.assertEqual(self.fresh().metadata("claude",1),a)
        self.store=self.fresh();self.raw=self.store._store
        with patch.object(self.raw,"compare_exchange",return_value=True):
            with self.assertRaises(ProviderError):self.save(revision=a.revision)
        with self.assertRaises(ProviderError):self.store.metadata("claude",1)
    def test_provider_sessions_real_protected_resolver_no_network(self):
        a=self.save();b=self.save("gemini");s=self.fresh()
        transport=Mock()
        sessions=ProviderSessions(s,transport)
        for m in (a,b):
            p=s.selected_profile(m.provider,m.slot,expected_revision=m.revision)
            sessions.select(p);transport.return_value=response(p)
            self.assertEqual(sessions.send(sessions.preview("synthetic "+m.provider),approved=True,cost_ack=True).status,"complete")
            self.assertEqual(sessions.history()[0][1],"synthetic "+m.provider)
        p=s.selected_profile("claude",1,expected_revision=a.revision)
        sessions.select(p);self.assertEqual(sessions.history()[0][1],"synthetic claude")
        self.store.sign_out_selected("claude",1,expected_revision=a.revision,authorized=True)
        sessions.signout("claude",1)
        sessions.select(p);transport.reset_mock()
        self.assertEqual(sessions.history(),())
        self.assertEqual(sessions.send(sessions.preview("synthetic stale"),approved=True,cost_ack=True).status,"unavailable")
        transport.assert_not_called()
    def test_credential_replaced_during_transport_discards_completion(self):
        a=self.save();s=self.fresh();p=s.selected_profile("claude",1,expected_revision=a.revision)
        def fake(req,cancelled):
            self.save(revision=a.revision)
            return response(p)
        sessions=ProviderSessions(s,fake);sessions.select(p)
        self.assertNotEqual(sessions.send(sessions.preview("synthetic"),approved=True,cost_ack=True).status,"complete")
        self.assertEqual(sessions.history(),())
    def test_native_factory_disabled(self):
        with self.assertRaises(ProviderError):create_live_sessions()
        import sys
        if sys.platform!="win32":
            with self.assertRaises(ValueError):_open_native_candidate(str(self.path.parent/"new"))
if __name__=="__main__":unittest.main()
