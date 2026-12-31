"""Native enrollment controller + exact Tk event flow, injected synthetic data only."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from hover_native_provider_enrollment import (
    EnrollmentController, EnrollmentResult, _DialogFlow, _CLIP_EVENTS,
    show_native_enrollment, ProviderError)
from hover_provider_store import ProtectedAPIProfiles
from test_hover_provider_store import SyntheticProtector, LocalFileCAS

KEY="synthetic-key-not-real-123"

class EntryDouble:
    def __init__(self):self.value="";self.events={};self.reads=0
    def bind(self,event,callback):self.events[event]=callback
    def delete(self,start,end):self.value=""
    def get(self):self.reads+=1;return self.value

class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"profiles.bin"
        self.store=ProtectedAPIProfiles(LocalFileCAS(self.path),SyntheticProtector())
        self.invalidate=Mock(return_value=True);self.now=[1]
        self.c=EnrollmentController(self.store,self.invalidate,lambda:self.now[0])
    def prep(self,provider="claude",slot=1,model="claude-sonnet-5-6",purpose="save"):
        return self.c.prepare(provider,slot,model,purpose)
    def save(self,r,key=KEY,**kwargs):
        return self.c.save(r,key,confirmed=kwargs.get("confirmed",True),
                           cost_ack=kwargs.get("cost_ack",True),replace_ack=kwargs.get("replace_ack",False))
    def test_gate_precedes_native_dialog(self):
        with patch("hover_native_provider_enrollment._show_dialog") as view:
            with self.assertRaisesRegex(ProviderError,"not enabled"):show_native_enrollment(object())
            view.assert_not_called()
    def test_explicit_10_slots_and_exact_metadata(self):
        for provider,model in (("claude","claude-sonnet-5-6"),("gemini","gemini-4-neon")):
            for slot in range(1,6):
                key=KEY+provider+str(slot)
                r=self.prep(provider,slot,model)
                self.assertFalse(r.saved);self.assertNotIn(key,repr(r))
                out=self.save(r,key)
                self.assertIs(type(out),EnrollmentResult);self.assertTrue(out.saved)
                self.assertFalse(out.verified);self.assertIn("not verified",out.status)
                self.assertNotIn(key,repr(out));self.assertFalse(hasattr(out,"revision"))
                self.invalidate.assert_called_with(provider,slot)
        self.assertEqual(self.invalidate.call_count,10)
    def test_invalid_or_missing_choice_and_stale_review_refused(self):
        for args in (("",1,"","save"),("claude",0,"claude-sonnet-5-6","save"),
                     ("claude",True,"claude-sonnet-5-6","save"),("claude",1,"gemini-helium","save"),
                     ("gemini",1,"gemini-helium","remove")):
            with self.assertRaises(ProviderError):self.c.prepare(*args)
        a=self.prep();b=self.prep(slot=2)
        with self.assertRaises(ProviderError):self.save(a)
        with self.assertRaises(ProviderError):self.save(b)
        self.invalidate.assert_not_called()
    def test_explicit_consent_expiry_and_no_mutation(self):
        for kwargs in ({"confirmed":False},{"confirmed":1},{"cost_ack":False}):
            r=self.prep()
            with self.assertRaises(ProviderError):self.save(r,**kwargs)
            with self.assertRaises(ProviderError):self.save(r)
        r=self.prep();self.now[0]=122
        with self.assertRaises(ProviderError):self.save(r)
        self.invalidate.assert_not_called();self.assertFalse(self.path.exists())
    def test_replacement_and_signout_require_confirmation(self):
        self.save(self.prep());r=self.prep()
        self.assertTrue(r.saved)
        with self.assertRaises(ProviderError):self.save(r,key=KEY+"different")
        self.assertEqual(self.invalidate.call_count,1)
        self.save(self.prep(),key=KEY+"different",replace_ack=True)
        a=self.prep(purpose="remove")
        with self.assertRaises(ProviderError):self.c.remove(a,confirmed=False)
        out=self.c.remove(self.prep(purpose="remove"),confirmed=True)
        self.assertFalse(out.saved);self.assertFalse(out.verified)
        self.assertIn("not revoked",out.status);self.assertFalse(self.store.metadata("claude",1).saved)
        self.assertEqual(self.invalidate.call_count,3)
    def test_changed_revision_after_review_refused(self):
        r=self.prep()
        self.store.save_selected("claude",1,"claude-sonnet-5-6",KEY,
                                 expected_revision=0,authorized=True)
        with self.assertRaises(ProviderError):self.save(r,key=KEY+"diff")
        self.invalidate.assert_not_called()
    def test_failed_session_invalidation_refuses_store(self):
        self.invalidate.return_value=None
        with self.assertRaises(ProviderError):self.save(self.prep())
        self.assertFalse(self.path.exists())
    def test_validation_failure_clears_review_and_never_exposes_key(self):
        r=self.prep()
        with self.assertRaises(ProviderError) as err:self.save(r,key="invalid\nkey")
        self.assertNotIn("invalid\nkey",str(err.exception));self.invalidate.assert_not_called()
        with self.assertRaises(ProviderError):self.save(r)
        self.assertFalse(self.path.exists())
    def test_actual_dialog_flow_clipboard_denied_key_cleared_every_path(self):
        entry=EntryDouble();render=Mock();flow=_DialogFlow(self.c,entry,render)
        self.assertEqual(set(entry.events),set(_CLIP_EVENTS))
        for fn in entry.events.values():self.assertEqual(fn(None),"break")
        entry.value=KEY
        self.assertTrue(flow.prepare("claude",1,"claude-sonnet-5-6","save"))
        self.assertEqual(entry.value,"");self.assertEqual(entry.reads,0)
        entry.value=KEY
        self.assertIsNone(flow.save(False,True,False));self.assertEqual(entry.value,"")
        self.assertTrue(flow.prepare("claude",1,"claude-sonnet-5-6","save"))
        entry.value=KEY
        self.assertIs(type(flow.save(True,True,False)),EnrollmentResult);self.assertEqual(entry.value,"")
        self.assertTrue(flow.prepare("claude",1,"","remove"))
        entry.value=KEY
        reads=entry.reads;self.assertFalse(flow.remove(True).saved)
        self.assertEqual(entry.reads,reads);self.assertEqual(entry.value,"")
        entry.value=KEY;flow.close();self.assertEqual(entry.value,"")
        self.assertFalse(flow.prepare("gemini",1,"gemini-helium","save"))
        self.assertNotIn(KEY,repr(render.call_args_list))
    def test_cancel_and_close_do_not_create_account(self):
        r=self.prep();self.c.cancel_review()
        with self.assertRaises(ProviderError):self.save(r)
        r=self.prep();self.c.close()
        with self.assertRaises(ProviderError):self.save(r)
        self.invalidate.assert_not_called();self.assertFalse(self.path.exists())
    def test_storage_exception_is_sanitized(self):
        r=self.prep()
        with patch.object(self.store,"save_selected",side_effect=RuntimeError(KEY)):
            with self.assertRaises(ProviderError) as err:self.save(r)
        self.assertNotIn(KEY,str(err.exception));self.assertIsNone(err.exception.__cause__)
if __name__=="__main__":unittest.main()
