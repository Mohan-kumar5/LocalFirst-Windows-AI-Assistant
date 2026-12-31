"""One selected signed dummy dispatch, phase metadata, never raw data."""
import json,unittest
from unittest.mock import patch,Mock
from pathlib import Path
import test_siwc_dispatch as fixtures
from test_siwc_response import RawConnection,packet
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from localfirst_siwc_dispatch import _InjectedResponsesHTTPS
from localfirst_siwc_usage import _ProtectedUsagePause
from hover_siwc_dispatch_operator import SelectedOperatorDispatch,run_dispatch_operator
from localfirst_windows_vault import _NativeExistingReadStore,_NativeStore

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'fixture crypto unavailable')
class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.DispatchTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.flow=self.f.flow
    def assert_pending(self):
        reopened=_ProtectedUsagePause(self.f.vault._host,self.f.usage_store,self.f.protector)
        self.assertEqual(reopened.status().state,'pending')
        self.flow.select(2,self.f.ids[1].client_id,self.f.revs[1],confirmed=True)
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
    def safe(self,d):
        self.assertEqual(set(d),{'operation','phase','http_status','active_check','reservation','request_boundary','response_body_complete','usage_commit','outcome','refusal'})
        for value in ('private-marker','oaiapp_dummy','subject1',self.f.access[0],'Bearer'):
            self.assertNotIn(value,json.dumps(d))
    def test_connection_factory_failure_after_pending(self):
        self.f.factory.side_effect=OSError('private-marker')
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['reservation'],d['http_status'],d['request_boundary'],d['usage_commit']),
                         ('connection_factory','confirmed',None,False,'not_attempted'))
        self.assert_pending();self.assertEqual(self.f.factory.call_count,1)
    def raw(self,wire,*,fail_commit=False):
        made=[]
        def factory(host,port,*,timeout,context):
            c=RawConnection(host,wire,timeout);made.append(c);self.addCleanup(c.cleanup)
            if fail_commit:
                old=c.getresponse
                def changed():
                    r=old();self.f.usage_store.fail=True;return r
                c.getresponse=changed
            return c
        self.flow._transport=_InjectedResponsesHTTPS(connection_factory=factory)
        return made
    def test_real_http200_malformed_catalog_parser(self):
        made=self.raw(packet(b'private-marker'))
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['http_status'],d['request_boundary'],d['response_body_complete'],d['reservation']),
                         ('catalog_parser',200,True,True,'confirmed'))
        self.assert_pending();self.assertEqual(len(made),1)
    def test_real_http200_valid_catalog_final_cas_failure(self):
        made=self.raw(packet(b'{"models":[{"slug":"dummy-model","visibility":"list"}]}'),fail_commit=True)
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.f.usage_store.fail=False
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['http_status'],d['response_body_complete'],d['usage_commit']),
                         ('usage_commit',200,True,'attempted'))
        self.assert_pending();self.assertEqual(len(made),1)
    def test_real_truncated_status_body_diagnostic(self):
        self.raw(packet(b'{}',length=False,extra=b'Content-Length: 3\r\n'))
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['http_status'],d['response_body_complete']),('bounded_body',200,False))
        self.assert_pending()
    def test_protected_reread_after_reservation_refused(self):
        # Emulate native existing read-only handle failure, not provider reply.
        real=self.f.vault.load_selected
        def read(slot):
            if self.f.pause.status().state=='pending':raise OSError('private-marker')
            return real(slot)
        with patch.object(self.f.vault,'load_selected',read):
            self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['active_check'],d['request_boundary']),('pre_connect_reread','protected_reread_refused',False))
        self.f.factory.assert_not_called();self.assert_pending()
    def test_pre_reservation_conflict_and_verified_success(self):
        self.f.usage_store.conflict=True
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.flow.diagnostic();self.safe(d)
        self.assertEqual((d['phase'],d['reservation'],d['request_boundary']),('usage_reservation','attempted',False))
        self.f.factory.assert_not_called()
    def test_operator_actual_safe_phase_output(self):
        self.f.factory.side_effect=OSError('private-marker')
        lines=[]
        backend=lambda root,slot:SelectedOperatorDispatch(self.f.vault,self.f.pause,self.f.transport,self.f.issuer,slot,fixture_only=True,wall_clock=lambda:self.f.now)
        result=run_dispatch_operator(root=Path('/dummy'),slot=1,catalog_only=True,backend=backend,
            read=lambda p:'LIST CHATGPT SLOT 1',write=lines.append,fixture_only=True)
        self.assertEqual(result,1)
        self.assertRegex('\n'.join(lines),'phase=connection_factory; HTTP=not observed; request boundary=not reached')
        self.assertIn('usage reservation=confirmed','\n'.join(lines))
        self.assertNotIn('private-marker','\n'.join(lines))
        self.assertEqual(self.f.factory.call_count,1)

class NativeReadOnlyLockDesignTests(unittest.TestCase):
    def test_native_readonly_existing_lock_refusal_sanitized(self):
        from contextlib import contextmanager
        from localfirst_siwc_vault import VaultError
        store=_NativeExistingReadStore(r'C:\Dummy\Vault','profiles.bin');seen=[]
        @contextmanager
        def locked(own,name='storage.lock',*,existing_only=False):
            seen.append((name,existing_only));raise VaultError('private-marker')
            yield
        with patch.object(_NativeStore,'_locked',locked):
            with self.assertRaises(VaultError):store.read()
            with self.assertRaises(VaultError):
                with store.refresh_lease(3):pass
        self.assertEqual(seen,[('storage.lock',True),('refresh-3.lock',True)])
