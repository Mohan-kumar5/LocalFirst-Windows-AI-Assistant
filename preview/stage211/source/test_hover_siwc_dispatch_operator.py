"""Direct operator entry exercised with exact real injected transport and signed access."""
import json,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import test_siwc_dispatch as fixtures
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from localfirst_siwc_identity import VerifiedIdentity,ISSUER
from localfirst_siwc_vault import TokenBundle
from hover_siwc_dispatch_operator import SelectedOperatorDispatch,run_dispatch_operator
from hover_siwc_operator import main

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'fixture crypto unavailable')
class OperatorDispatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.DispatchTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.lines=[];self.backend=Mock(side_effect=lambda root,slot:self.make(slot))
    def make(self,slot):
        return SelectedOperatorDispatch(self.f.vault,self.f.pause,self.f.transport,self.f.issuer,slot,
                    fixture_only=True,wall_clock=lambda:self.f.now)
    def catalog_packet(self):
        return self.f.packet(json.dumps({'models':[{'slug':'dummy-model','visibility':'list'},{'slug':'hidden','visibility':'hidden'}]}).encode())
    def run_entry(self,answers,**kw):
        args=dict(root=Path('/dummy'),slot=1,catalog_only=False,backend=self.backend,
                  read=Mock(side_effect=answers),write=self.lines.append,fixture_only=True)
        args.update(kw);return run_dispatch_operator(**args)
    def test_one_exact_catalog_and_prompt_visible_only_on_completion(self):
        c=self.catalog_packet()
        r=self.f.packet(fixtures.encoded(fixtures.DELTA,fixtures.DONE),ct='text/event-stream')
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1','dummy-model','Test prompt','SEND CHATGPT SLOT 1']),0)
        self.assertEqual(c.calls[0][0],('GET','/v1/models'))
        self.assertEqual(r.calls[0][0],('POST','/v1/responses'))
        self.assertEqual(r.calls[0][1]['headers']['Authorization'],'Bearer '+self.f.access[0])
        self.assertEqual(json.loads(r.calls[0][1]['body']),{'model':'dummy-model','input':[{'role':'user','content':'Test prompt'}],'store':False,'stream':True})
        self.assertEqual(self.f.factory.call_count,2)
        self.assertIn('Synthetic answer',self.lines)
        for secret in ('hidden',self.f.access[0],'oaiapp_dummy1','subject1'):
            self.assertNotIn(secret,'\n'.join(self.lines))
    def test_decline_and_catalog_only(self):
        self.assertEqual(self.run_entry(['NO']),2);self.backend.assert_not_called()
        self.catalog_packet();self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1'],catalog_only=True),0)
        self.assertEqual(self.f.factory.call_count,1)
        self.catalog_packet();self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1','dummy-model','Test prompt','NO']),2)
        self.assertEqual(self.f.factory.call_count,2)
    def test_wrong_slot_expiry_scope_and_pause_refused_before_request(self):
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1'],backend=lambda root,slot:self.make(2)),1)
        old=self.f.now;self.f.now+=100
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1']),1);self.f.now=old
        r=self.f.vault.load_selected(1)
        i=VerifiedIdentity(1,r.client_id,ISSUER,r.subject,self.f.now+500,None,False)
        self.f.vault.save(i,TokenBundle('id','access',None,self.f.now+60,self.f.now,'openid'),expected_revision=r.revision)
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1']),1)
        rev=self.f.pause.begin();self.f.pause.finish(rev,'limit')
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 2'],slot=2),1)
        self.f.factory.assert_not_called()
    def test_stale_after_catalog_and_cancel_no_inference(self):
        self.catalog_packet()
        def read(prompt):
            if prompt.startswith('Type LIST'):return 'LIST CHATGPT SLOT 1'
            if prompt.startswith('Enter one exact'):return 'dummy-model'
            if prompt.startswith('Enter one short'):return 'Test prompt'
            r=self.f.vault.load_selected(1)
            self.f.vault.begin_renewal(1,r.revision,now=self.f.now)
            return 'SEND CHATGPT SLOT 1'
        self.assertEqual(self.run_entry([],read=read),1);self.assertEqual(self.f.factory.call_count,1)
        self.catalog_packet()
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 2',KeyboardInterrupt()],slot=2),2)
        self.assertEqual(self.f.factory.call_count,2)
    def test_failed_response_hides_partial_and_pauses_all_slots(self):
        self.catalog_packet()
        self.f.packet(fixtures.encoded(fixtures.DELTA,fixtures.LIMIT),ct='text/event-stream')
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1','dummy-model','Test prompt','SEND CHATGPT SLOT 1']),1)
        self.assertNotIn('Synthetic answer',self.lines)
        self.assertEqual(self.f.pause.status().state,'limit')
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 2'],slot=2),1)
        self.assertEqual(self.f.factory.call_count,2)
    def test_fixture_cannot_mix_default_real_issuer_transport(self):
        from localfirst_siwc_issuer import ExactIssuerMetadataTransport
        from hover_siwc_dispatch_operator import DispatchOperatorError
        with self.assertRaises(DispatchOperatorError):
            SelectedOperatorDispatch(self.f.vault,self.f.pause,self.f.transport,ExactIssuerMetadataTransport(),1,fixture_only=True)
        self.f.factory.assert_not_called()
    def test_one_use_catalog_and_response_terminal_controls(self):
        self.catalog_packet();self.f.packet(fixtures.encoded({'type':'response.output_text.delta','delta':'ok\x1b[2J'},fixtures.DONE),ct='text/event-stream')
        self.assertEqual(self.run_entry(['LIST CHATGPT SLOT 1','dummy-model','Test prompt','SEND CHATGPT SLOT 1']),0)
        self.assertIn('ok\\u001b[2J',self.lines)

class OperatorDefaultTests(unittest.TestCase):
    def test_default_and_no_unapproved_cli(self):
        with patch('hover_siwc_dispatch_operator._native_existing_dispatch') as backend:
            self.assertEqual(main([]),2);self.assertEqual(main(['--catalog','--slot','1']),2)
            self.assertEqual(main(['--send-one','--slot','1']),2);backend.assert_not_called()
    def test_new_native_directory_create_only_not_existing(self):
        # Native API boundary design: CREATE_DIRECTORY must succeed for new
        # installation, never accept already-existing directory.
        from localfirst_windows_vault import _WindowsFiles,VaultError
        fake=Mock();fake.CreateDirectoryW.return_value=False;fake.sa=__import__('localfirst_windows_vault').SecurityAttributes()
        with patch('localfirst_windows_vault.C.get_last_error',create=True,return_value=183):
            with self.assertRaises(VaultError):_WindowsFiles.mkdir(fake,'dummy',new_only=True)
            _WindowsFiles.mkdir(fake,'dummy')
