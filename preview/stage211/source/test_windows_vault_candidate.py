"""Synthetic tests; never invoke real native DPAPI/filesystem in regression."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
from localfirst_windows_vault import _InstallationRecords,_NativeStore,_root_path,_open_candidate
from localfirst_siwc_vault import VaultError,_ProtectedSlotRecords
from test_siwc_vault import _FixtureFile,_FixtureProtector,HAVE_CRYPTO
from localfirst_siwc_profiles import _ManualProfileFixtureFlow,ProfileFlowError
from localfirst_siwc_identity import VerifiedIdentity,ISSUER
from localfirst_siwc_vault import TokenBundle

class FakeFiles:
    """Only a mock native atomic filesystem with distinct identities."""
    def __init__(self):self.paths={};self.counter=0;self.tamper=False;self.replace_count=0
    @contextmanager
    def open(self,path,create=False,missing=False):
        if create:
            if path in self.paths:raise VaultError('exists')
            self.counter+=1;self.paths[path]=[self.counter,b'']
        if path not in self.paths:
            if missing:yield None;return
            raise VaultError('missing')
        yield self.paths[path]
    def info(self,h,directory=False):
        if directory:return ('root',0)
        return (h[0],len(h[1]))
    def read(self,h):return h[1]
    def write(self,h,data):h[1]=data
    def replace(self,src,dest):
        self.replace_count+=1;self.paths[dest]=self.paths.pop(src)
        if self.tamper:self.paths[dest]=[999,self.paths[dest][1]]

class CandidateTests(unittest.TestCase):
    def test_path_restrictions(self):
        self.assertEqual(str(_root_path(r'C:\Users\Test\Vault')),r'C:\Users\Test\Vault')
        for x in [r'\\host\share\vault',r'\\?\C:\Users\vault',r'C:Users\vault',r'C:\vault',
                  r'C:\Users\..\vault',r'C:\Users\vault:stream',r'C:\Users\vault.',r'C:\Users\CON']:
            with self.subTest(x=x),self.assertRaises(VaultError):_root_path(x)
    def test_native_disabled_on_nonwindows(self):
        if sys.platform=='win32':self.skipTest('Native fixture not executed in regression')
        with self.assertRaises(ValueError):_open_candidate(r'C:\Users\Test\Vault')
    def test_native_algorithm_opaque_cas_and_tamper(self):
        store=_NativeStore(r'C:\Users\Test\Vault','profiles.bin');api=FakeFiles()
        @contextmanager
        def locked():yield api,object()
        with patch.object(store,'_locked',locked):
            self.assertIsNone(store.read())
            self.assertTrue(store.compare_exchange(None,b'opaque1'))
            self.assertEqual(store.read(),b'opaque1')
            self.assertFalse(store.compare_exchange(None,b'wrong'))
            self.assertEqual(api.replace_count,1)
            self.assertTrue(store.compare_exchange(b'opaque1',b'opaque2'))
            self.assertEqual(store.read(),b'opaque2')
            api.tamper=True
            with self.assertRaises(VaultError):store.compare_exchange(b'opaque2',b'opaque3')
        self.assertEqual(api.replace_count,3)
    def test_invalid_store_names_and_data(self):
        with self.assertRaises(VaultError):_NativeStore(r'C:\Users\Test\Vault','../plaintext')
        store=_NativeStore(r'C:\Users\Test\Vault','profiles.bin')
        with self.assertRaises(VaultError):store.compare_exchange(None,b'')
        with self.assertRaises(VaultError):store.compare_exchange('plaintext',b'x')

@unittest.skipUnless(HAVE_CRYPTO,'optional crypto dependency unavailable')
class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=_FixtureFile(Path(self.temp.name)/'installation.bin')
        self.protector=_FixtureProtector()
        self.reg=_InstallationRecords(self.store,self.protector)
        self.host=self.reg.host()
    def test_restart_and_separation(self):
        self.reg.remember_pending(1,'oaiapp_synthetic1')
        self.reg.remember_pending(2,'oaiapp_synthetic2')
        self.assertNotIn(b'oaiapp_synthetic1',self.store.read())
        restart=_InstallationRecords(self.store,self.protector)
        self.assertEqual(restart.host(),self.host)
        self.assertEqual(restart.get_pending(1),'oaiapp_synthetic1')
        self.assertEqual(restart.get_pending(2),'oaiapp_synthetic2')
        self.assertIsNone(restart.get_pending(3))
        with self.assertRaises(VaultError):restart.remember_pending(3,'oaiapp_synthetic1')
        with self.assertRaises(VaultError):restart.clear_pending(1,'wrong')
        restart.clear_pending(1,'oaiapp_synthetic1')
        self.assertIsNone(self.reg.get_pending(1))
    def test_conflict_tamper_wrong_protection(self):
        self.store.conflict=True
        with self.assertRaises(VaultError):self.reg.remember_pending(1,'oaiapp_synthetic')
        self.store.conflict=False
        self.assertIsNone(self.reg.get_pending(1))
        with self.assertRaises(VaultError):_InstallationRecords(self.store,_FixtureProtector()).host()
        self.store.path.write_bytes(b'corrupted')
        with self.assertRaises(VaultError):self.reg.host()
    def test_uncertain_commit_requires_recovery(self):
        self.store.corrupt_after=True
        with self.assertRaises(VaultError):self.reg.remember_pending(1,'oaiapp_synthetic')
        self.store.corrupt_after=False
        with self.assertRaises(VaultError):self.reg.host()
    def test_protected_profile_store_binding_and_restart(self):
        st=_FixtureFile(Path(self.temp.name)/'profiles.bin')
        vault=_ProtectedSlotRecords(self.host,self.protector,st)
        self.reg.remember_pending(1,'oaiapp_synthetic')
        ident=VerifiedIdentity(slot=1,client_id='oaiapp_synthetic',issuer=ISSUER,
            subject='synthetic-subject',expires_at=2000,email=None,plan_scope_granted=False)
        tokens=TokenBundle('synthetic-id','synthetic-access',None,1500,1000,'openid')
        rev=vault.save(ident,tokens)
        self.reg.clear_pending(1,'oaiapp_synthetic')
        self.assertNotIn(b'synthetic-access',st.read())
        vault2=_ProtectedSlotRecords(self.host,self.protector,st)
        self.assertEqual(vault2.load_selected(1).tokens,tokens)
        self.assertIsNone(vault2.load_selected(2))
        with self.assertRaises(VaultError):vault2.save(ident,tokens,expected_revision='stale')
        vault2.sign_out_selected(1,rev,now=1100)
        self.assertIsNone(vault.load_selected(1))
        self.assertIsNone(self.reg.get_pending(1))
    def test_backend_reads_durable_pending_and_host_mismatch(self):
        from test_siwc_manual_transport import callback
        st=_FixtureFile(Path(self.temp.name)/'profiles.bin')
        vault=_ProtectedSlotRecords(self.host,self.protector,st)
        with self.assertRaises(ProfileFlowError):
            _ManualProfileFixtureFlow('urn:uuid:12345678-1234-4234-8234-123456789abc',vault,None,None,enrollment=self.reg)
        self.reg.remember_pending(1,'oaiapp_synthetic')
        flow=_ManualProfileFixtureFlow(self.host,vault,None,None,enrollment=self.reg)
        self.assertEqual(flow._issued(1),'oaiapp_synthetic')
        flow._remember(1,'oaiapp_synthetic')
        with self.assertRaises(ProfileFlowError):flow._remember(1,'oaiapp_wrong')
        self.assertFalse(flow.status()['live_enabled'])
