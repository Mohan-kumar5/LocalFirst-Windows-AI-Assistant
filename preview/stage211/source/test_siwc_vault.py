"""Synthetic fixture only, never a native vault or real account credential."""
import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace, asdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

try:
    from cryptography.fernet import Fernet
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False

from localfirst_siwc_identity import ISSUER, VerifiedIdentity
from localfirst_siwc_vault import (
    _ProtectedSlotRecords, TokenBundle, VaultError, open_windows_vault,
)

HOST="urn:uuid:12345678-1234-4234-8234-123456789abc"
OTHER_HOST="urn:uuid:12345678-1234-4234-8234-123456789abd"
SCOPE="openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"


class _FixtureProtector:
    """Generated ephemeral fixture key; intentionally NOT a production protector."""
    def __init__(self):
        self._f=Fernet(Fernet.generate_key())
        self.fail=False
        self.break_read=False

    def protect(self,clear,context):
        if self.fail:
            raise ValueError("fixture error")
        return self._f.encrypt(context+b"\0"+clear)

    def unprotect(self,sealed,context):
        raw=self._f.decrypt(sealed)
        prefix=context+b"\0"
        if not raw.startswith(prefix) or self.break_read:
            raise ValueError("fixture error")
        return raw[len(prefix):]


class _FixtureFile:
    """Test-only atomic file replacement under shared in-process lock."""
    def __init__(self,path):
        self.path=path
        self.lock=threading.Lock()
        self.fail=False
        self.conflict=False
        self.corrupt_after=False

    def read(self):
        return self.path.read_bytes() if self.path.exists() else None

    def compare_exchange(self,expected,replacement):
        with self.lock:
            if self.conflict or self.read()!=expected:
                return False
            if self.fail:
                raise OSError("fixture I/O failure")
            with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as tmp:
                tmp.write(replacement);tmp.flush();os.fsync(tmp.fileno())
                name=tmp.name
            os.replace(name,self.path)
            if self.corrupt_after:
                self.path.write_bytes(b"corrupt")
            return True


class WindowsGateTests(unittest.TestCase):
    def test_native_disabled(self):
        with self.assertRaisesRegex(VaultError,"not enabled"):
            open_windows_vault()


@unittest.skipUnless(HAVE_CRYPTO,"optional crypto dependency unavailable")
class VaultFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage=_FixtureFile(Path(self.temp.name)/"opaque.bin")
        self.protector=_FixtureProtector()
        self.vault=_ProtectedSlotRecords(HOST,self.protector,self.storage)

    def identity(self,slot=1,client="oaiapp_fixture1",subject="synthetic-identity",**kwargs):
        d=dict(slot=slot,client_id=client,issuer=ISSUER,subject=subject,
               expires_at=2000,email="synthetic@example.invalid",plan_scope_granted=True)
        d.update(kwargs)
        return VerifiedIdentity(**d)

    def tokens(self,**kwargs):
        d=dict(id_token="fixture-id-token",access_token="fixture-access-token",
               refresh_token="fixture-refresh-token",access_expires_at=1500,saved_at=1000,granted_scope=SCOPE)
        d.update(kwargs)
        return TokenBundle(**d)

    def test_protected_roundtrip_and_redacted_status(self):
        revision=self.vault.save(self.identity(),self.tokens())
        raw=self.storage.read()
        for value in ("fixture-id-token","fixture-access-token","fixture-refresh-token",
                      "synthetic-identity","synthetic@example.invalid","oaiapp_fixture1"):
            self.assertNotIn(value.encode(),raw)
        reopened=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        r=reopened.load_selected(1)
        self.assertEqual(r.tokens,self.tokens())
        self.assertEqual(r.revision,revision)
        self.assertFalse(reopened.load_selected(2))
        status=reopened.status(1500)
        self.assertEqual(len(status),5)
        self.assertEqual(asdict(status[0]),dict(slot=1,saved=True,plan_scope_granted=True,access_expired=True,registered=True,renewal_quarantined=False,revocation_pending=False))
        for value in ("fixture-access-token","synthetic-identity","synthetic@example.invalid",revision):
            self.assertNotIn(value,repr(r)+repr(status))

    def test_duplicate_registration_and_same_subject_different_client(self):
        self.vault.save(self.identity(),self.tokens())
        before=self.storage.read()
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(2),self.tokens())
        self.assertEqual(before,self.storage.read())
        self.vault.save(self.identity(2,"oaiapp_fixture2"),self.tokens())
        self.assertEqual(self.vault.load_selected(1).subject,self.vault.load_selected(2).subject)
        self.assertNotEqual(self.vault.load_selected(1).client_id,self.vault.load_selected(2).client_id)

    def test_rotation_requires_exact_registration_and_revision(self):
        rev=self.vault.save(self.identity(),self.tokens())
        before=self.storage.read()
        for i,expected in ((self.identity(),None),(self.identity(),"stale"),
                           (self.identity(subject="other"),rev),(self.identity(client="oaiapp_other"),rev)):
            with self.assertRaises(VaultError):
                self.vault.save(i,self.tokens(),expected_revision=expected)
            self.assertEqual(before,self.storage.read())
        new=self.vault.save(self.identity(),self.tokens(refresh_token="new-fixture-token"),expected_revision=rev)
        self.assertNotEqual(rev,new)
        self.assertEqual(self.vault.load_selected(1).tokens.refresh_token,"new-fixture-token")
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(),self.tokens(),expected_revision=rev)

    def test_local_signout_only_selected_slot(self):
        rev=self.vault.save(self.identity(),self.tokens())
        other=self.vault.save(self.identity(2,"oaiapp_fixture2"),self.tokens())
        before=self.storage.read()
        with self.assertRaises(VaultError):
            self.vault.sign_out_selected(1,other,now=1100)
        self.assertEqual(before,self.storage.read())
        signed_out=self.vault.sign_out_selected(1,rev,now=1100)
        self.assertNotEqual(rev,signed_out)
        self.assertIsNone(self.vault.load_selected(1))
        self.assertEqual(self.vault.load_selected(2).revision,other)
        binding=self.vault.load_registration(1)
        self.assertFalse(binding.signed_in)
        self.assertEqual((binding.client_id,binding.subject,binding.revision,binding.signed_out_at),
                         ("oaiapp_fixture1","synthetic-identity",signed_out,1100))
        self.assertEqual(asdict(self.vault.status(1101)[0]),
                         dict(slot=1,saved=False,plan_scope_granted=False,access_expired=False,registered=True,renewal_quarantined=False,revocation_pending=False))
        for value in (binding.client_id,binding.subject,signed_out):
            self.assertNotIn(value,repr(binding)+repr(self.vault.status(1101)))
        with self.assertRaises(VaultError):
            self.vault.sign_out_selected(1,rev,now=1101)

    def test_signed_out_record_contains_no_token_or_email_fields(self):
        rev=self.vault.save(self.identity(),self.tokens())
        self.vault.sign_out_selected(1,rev,now=1100)
        reopened=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        raw=self.storage.read()
        import base64
        snapshot=json.loads(self.protector.unprotect(raw,reopened._snapshot_context()))
        record=json.loads(self.protector.unprotect(base64.b64decode(snapshot["slots"]["1"]),reopened._context(1)))
        self.assertEqual(set(record),{"version","host","issuer","slot","client_id","subject","revision","signed_out_at"})
        self.assertEqual(record["version"],2)
        self.assertEqual(record["host"],HOST)
        self.assertIsNone(reopened.load_selected(1))
        self.assertTrue(reopened.status(1100)[0].registered)
        self.assertNotIn(b"fixture-access-token",raw)

    def test_reauthorization_requires_same_binding_new_attempt_and_revision(self):
        rev=self.vault.save(self.identity(),self.tokens())
        signed_out=self.vault.sign_out_selected(1,rev,now=1100)
        before=self.storage.read()
        fresh=self.tokens(saved_at=1102,access_expires_at=1600,refresh_token="fresh-fixture-refresh")
        # An ordinary refresh cannot reactivate a signed-out slot, even if
        # the caller has the replacement revision. Old attempts also fail.
        for revision in (rev,signed_out,None):
            with self.assertRaises(VaultError):
                self.vault.save(self.identity(),fresh,expected_revision=revision)
        for i,t,expected,started in (
            (self.identity(),fresh,rev,1101),
            (self.identity(),fresh,signed_out,1100),
            (self.identity(),self.tokens(),signed_out,1101),
            (self.identity(client="oaiapp_other"),fresh,signed_out,1101),
            (self.identity(subject="other"),fresh,signed_out,1101),
            (self.identity(),fresh,signed_out,True)):
            with self.assertRaises(VaultError):
                self.vault.reauthorize_selected(i,t,expected_revision=expected,authorization_started_at=started)
        self.assertEqual(before,self.storage.read())
        newest=self.vault.reauthorize_selected(self.identity(),fresh,expected_revision=signed_out,authorization_started_at=1101)
        self.assertNotEqual(newest,signed_out)
        self.assertEqual(self.vault.load_selected(1).tokens,fresh)
        self.assertTrue(self.vault.load_registration(1).signed_in)
        with self.assertRaises(VaultError):
            self.vault.reauthorize_selected(self.identity(),fresh,expected_revision=newest,authorization_started_at=1101)

    def test_forget_requires_signout_and_explicit_current_confirmation(self):
        rev=self.vault.save(self.identity(),self.tokens())
        with self.assertRaises(VaultError):
            self.vault.forget_registration(1,rev,confirmed=True)
        signed_out=self.vault.sign_out_selected(1,rev,now=1100)
        before=self.storage.read()
        for revision,confirmed in ((rev,True),(signed_out,False),(signed_out,1)):
            with self.assertRaises(VaultError):
                self.vault.forget_registration(1,revision,confirmed=confirmed)
        self.assertEqual(before,self.storage.read())
        # Signed-out registrations still reserve that client.
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(2),self.tokens())
        self.vault.forget_registration(1,signed_out,confirmed=True)
        self.assertIsNone(self.vault.load_registration(1))
        self.assertFalse(self.vault.status(1101)[0].registered)
        self.vault.save(self.identity(2),self.tokens())

    def test_signout_bad_time_and_conflict_preserves_record(self):
        rev=self.vault.save(self.identity(),self.tokens())
        before=self.storage.read()
        for now in (0,999,True,None):
            with self.assertRaises(VaultError):
                self.vault.sign_out_selected(1,rev,now=now)
        self.storage.conflict=True
        with self.assertRaisesRegex(VaultError,"no update made"):
            self.vault.sign_out_selected(1,rev,now=1100)
        self.assertEqual(before,self.storage.read())
        self.assertEqual(self.vault.load_selected(1).revision,rev)

    def test_competing_stale_rotation_and_signout_one_commit(self):
        rev=self.vault.save(self.identity(),self.tokens())
        v2=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        barrier=threading.Barrier(2)
        def run(action):
            barrier.wait()
            try:
                return action()
            except VaultError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(run,[
                lambda:self.vault.sign_out_selected(1,rev,now=1100),
                lambda:v2.save(self.identity(),self.tokens(refresh_token="rotated-fixture"),expected_revision=rev)]))
        self.assertEqual(sum(r is not None for r in results),1)
        observed=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        binding=observed.load_registration(1)
        self.assertNotEqual(binding.revision,rev)
        if not binding.signed_in:
            self.assertIsNone(observed.load_selected(1))
        else:
            self.assertEqual(observed.load_selected(1).tokens.refresh_token,"rotated-fixture")

    def test_signed_out_format_tampering_refused(self):
        rev=self.vault.save(self.identity(),self.tokens())
        self.vault.sign_out_selected(1,rev,now=1100)
        import base64
        raw=self.storage.read()
        snapshot=json.loads(self.protector.unprotect(raw,self.vault._snapshot_context()))
        record=json.loads(self.protector.unprotect(base64.b64decode(snapshot["slots"]["1"]),self.vault._context(1)))
        for key,value in (("access_token","unexpected-token-field"),("signed_out_at",False),("slot",2)):
            changed=dict(record);changed[key]=value
            tampered=dict(version=1,slots={"1":base64.b64encode(self.protector.protect(json.dumps(changed).encode(),self.vault._context(1))).decode()})
            self.storage.path.write_bytes(self.protector.protect(json.dumps(tampered).encode(),self.vault._snapshot_context()))
            with self.assertRaises(VaultError):
                self.vault.load_registration(1)
        self.storage.path.write_bytes(raw)
        self.assertFalse(self.vault.load_registration(1).signed_in)

    def test_paired_scope_and_identity_evidence(self):
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(),self.tokens(granted_scope="openid"))
        self.assertIsNone(self.storage.read())
        self.vault.save(self.identity(plan_scope_granted=False),self.tokens(granted_scope="openid"))
        self.assertFalse(self.vault.status(1001)[0].plan_scope_granted)

    def test_invalid_times_tokens_slot_and_issuer(self):
        for i,t in ((self.identity(0),self.tokens()),(self.identity(6),self.tokens()),
                    (self.identity(issuer="https://untrusted.invalid"),self.tokens()),
                    (self.identity(),self.tokens(access_token="")),
                    (self.identity(),self.tokens(access_token="fixture\n")),
                    (self.identity(),self.tokens(access_expires_at=1000)),
                    (self.identity(expires_at=999),self.tokens()),
                    (self.identity(),self.tokens(granted_scope="openid\nemail"))):
            with self.assertRaises(VaultError):
                self.vault.save(i,t)
            self.assertIsNone(self.storage.read())

    def test_failed_protection_never_commits(self):
        self.protector.fail=True
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(),self.tokens())
        self.assertIsNone(self.storage.read())
        self.protector.fail=False
        self.protector.break_read=True
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(),self.tokens())
        self.assertIsNone(self.storage.read())

    def test_corrupt_wrong_user_or_host_or_slot_refused(self):
        self.vault.save(self.identity(),self.tokens())
        original=self.storage.read()
        for vault in (_ProtectedSlotRecords(OTHER_HOST,self.protector,self.storage),
                      _ProtectedSlotRecords(HOST,_FixtureProtector(),self.storage)):
            with self.assertRaises(VaultError):
                vault.load_selected(1)
        ctx=self.vault._snapshot_context()
        doc=json.loads(self.protector.unprotect(original,ctx))
        doc["slots"]["2"]=doc["slots"].pop("1")
        self.storage.path.write_bytes(self.protector.protect(json.dumps(doc).encode(),ctx))
        with self.assertRaises(VaultError):
            self.vault.load_selected(2)
        self.storage.path.write_bytes(b"bad")
        with self.assertRaises(VaultError):
            self.vault.load_selected(1)
        with self.assertRaises(VaultError):
            self.vault.save(self.identity(),self.tokens())

    def test_conflict_does_not_overwrite_or_retry(self):
        rev=self.vault.save(self.identity(),self.tokens())
        before=self.storage.read()
        self.storage.conflict=True
        with self.assertRaisesRegex(VaultError,"no update made"):
            self.vault.save(self.identity(),self.tokens(),expected_revision=rev)
        self.assertEqual(before,self.storage.read())

    def test_concurrent_two_slots_same_registration_only_one_commit(self):
        v2=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        barrier=threading.Barrier(2)
        def work(args):
            v,slot=args
            barrier.wait()
            try:
                v.save(self.identity(slot),self.tokens())
                return True
            except VaultError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(work,[(self.vault,1),(v2,2)])),1)
        v3=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        self.assertEqual(sum(s.saved for s in v3.status(1001)),1)

    def test_outer_index_not_plaintext_or_silently_editable(self):
        self.vault.save(self.identity(),self.tokens())
        raw=self.storage.read()
        self.assertFalse(raw.startswith(b"{"))
        self.storage.path.write_bytes(raw[:-8]+b"abcdefgh")
        with self.assertRaises(VaultError):
            self.vault.status(1001)

    def test_uncertain_commit_or_readback_latches(self):
        self.storage.fail=True
        with self.assertRaisesRegex(VaultError,"uncertain"):
            self.vault.save(self.identity(),self.tokens())
        self.storage.fail=False
        with self.assertRaisesRegex(VaultError,"recovery required"):
            self.vault.status(1001)
        v=_ProtectedSlotRecords(HOST,self.protector,self.storage)
        self.storage.corrupt_after=True
        with self.assertRaisesRegex(VaultError,"readback uncertain"):
            v.save(self.identity(),self.tokens())
        with self.assertRaisesRegex(VaultError,"recovery required"):
            v.load_selected(1)


if __name__=="__main__":
    unittest.main()
