"""Direct user-facing operator entry with real local signed dummy callback."""
import unittest,tempfile,hashlib,json
from unittest.mock import Mock,patch
from pathlib import Path
from hover_siwc_operator import main,run_operator,verify_release,OperatorError
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_manual_transport import callback
import test_siwc_coordinator as coord

@unittest.skipUnless(HAVE_JOSE and HAVE_CRYPTO,'synthetic crypto unavailable')
class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.lines=[];self.backend=Mock(return_value=self.f.flow)
        self.phrase='AUTHORIZE CHATGPT SLOT 3'
    def opener(self,url):
        p=self.f.flow._flow._pending
        from localfirst_siwc_profiles import PendingSelection
        s=PendingSelection(p[0],url,p[2].start.redirect_uri)
        self.f.prepare(s);self.assertEqual(callback(s,client='oaiapp_dummy_one')[0],200);return True
    def run_entry(self,read,**kw):
        args=dict(root=Path('/fixture'),slot=3,timeout=30,backend=self.backend,read=read,
                  write=self.lines.append,_fixture_opener=self.opener)
        args.update(kw);return run_operator(**args)
    def test_actual_operator_signed_dummy_callback_two_consents(self):
        self.assertEqual(self.run_entry(Mock(side_effect=[self.phrase,self.phrase])),0)
        self.assertIsNotNone(self.f.vault.load_selected(3));self.assertIsNone(self.f.vault.load_selected(1))
        self.f.token_factory.assert_called_once()
        for secret in ('oaiapp_dummy_one','dummy-subject','synthetic-refresh','https://auth.openai.com','nonce=','state='):
            self.assertNotIn(secret,'\n'.join(self.lines))
    def test_decline_before_storage_and_before_exchange(self):
        self.assertEqual(self.run_entry(lambda p:'no'),2);self.backend.assert_not_called()
        self.assertEqual(self.run_entry(Mock(side_effect=[self.phrase,'no'])),2)
        self.f.token_factory.assert_not_called();self.assertEqual(self.f.flow.pending_status(),'none')
    def test_timeout_and_cancel_no_exchange(self):
        now=[0]
        self.assertEqual(self.run_entry(lambda p:self.phrase,_fixture_opener=lambda url:True,
            clock=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+31)),2)
        self.f.token_factory.assert_not_called()
        self.assertEqual(self.f.flow.pending_status(),'none')
        def cancelled(n):raise KeyboardInterrupt
        self.assertEqual(self.run_entry(lambda p:self.phrase,_fixture_opener=lambda url:True,sleep=cancelled),2)
        self.f.token_factory.assert_not_called()
    def test_mixed_native_fixture_refused(self):
        self.assertEqual(self.run_entry(lambda p:self.phrase,_fixture_opener=None),1)
        self.f.token_factory.assert_not_called()

class DefaultTests(unittest.TestCase):
    def test_no_default_entry_or_implicit_backend(self):
        with patch('hover_siwc_operator._native_backend') as factory:
            self.assertEqual(main([]),2)
            self.assertEqual(main(['--authorize','--slot','3']),2)
            factory.assert_not_called()

    def test_exact_isolated_release_manifest_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'hover-siwc-isolated-dummy';source=root/'source';source.mkdir(parents=True)
            names={'hover_siwc_operator.py','localfirst_siwc_coordinator.py','localfirst_windows_vault.py','localfirst_siwc_browser.py','localfirst_siwc_identity.py','localfirst_siwc_issuer.py','localfirst_siwc_https.py'}
            names.update('dummy'+str(i)+'.py' for i in range(191))
            content=b'dummy';expected=hashlib.sha256(content).hexdigest()
            for name in names:(source/name).write_bytes(content)
            raw=json.dumps({n:expected for n in names}).encode();(root/'source-manifest.json').write_bytes(raw)
            digest=hashlib.sha256(raw).hexdigest()
            self.assertEqual(verify_release(root,digest,source_dir=source),root)
            with self.assertRaises(OperatorError):verify_release(root,'0'*64,source_dir=source)
            extra=source/'jwt.py';extra.write_bytes(b'fake')
            with self.assertRaises(OperatorError):verify_release(root,digest,source_dir=source)
            extra.unlink()
            (source/'hover_siwc_operator.py').write_bytes(b'changed')
            with self.assertRaises(OperatorError):verify_release(root,digest,source_dir=source)
