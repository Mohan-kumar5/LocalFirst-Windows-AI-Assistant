"""Actual unified authenticated loopback review: signed dummy GPT + encrypted Gemini.

No native provider, account, model or user credentials. Injected local transport
and native dialog fixture exercise the same selected-provider server routes.
"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_account_hub import AccountReviewHub
from hover_siwc_account_ui import SIWCAccountUIBridge
from hover_gemini_account_ui import GeminiAccountUIBridge,KEY_PAGE,MODEL
from hover_native_provider_enrollment import EnrollmentController
from test_hover_provider_store import ProtectedAPIProfiles,LocalFileCAS,SyntheticProtector
from test_core import FakeModels
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_manual_transport import callback
import test_siwc_coordinator as coord


@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'Existing synthetic crypto unavailable')
class AccountHubTests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);self.store_path=root/'dummy-api.bin'
        self.started=[];self.opened=[];self.dialogs=[];self.cleared=[]
        self.keys={2:'synthetic-gemini-account-two',4:'synthetic-gemini-account-four'}
        self.gpt=SIWCAccountUIBridge(lambda slot,active:self.f.flow,fixture_only=True,handoff=self.started.append)
        def backend(active):
            return EnrollmentController(self.store(),lambda provider,slot:self.cleared.append((provider,slot)) is None and active())
        def dialog(review,active,submit):
            self.dialogs.append((review.provider,review.slot,review.purpose))
            return submit(self.keys.get(review.slot),confirmed=True,free_project=True)
        self.gemini=GeminiAccountUIBridge(backend,lambda url:self.opened.append(url) is None,dialog,fixture_only=True)
        self.hub=AccountReviewHub({'gpt':self.gpt,'gemini':self.gemini})
        (root/'workspace').mkdir();self.models=FakeModels();self.app=LocalFirst(root/'workspace',models=self.models)
        self.server=LocalServer(0,self.app,account_ui_hub=self.hub)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        for bridge in (self.gpt,self.gemini):
            worker=bridge._worker
            if worker:worker.join(3)
        self.assertEqual(self.models.calls,[])
    def store(self):
        return ProtectedAPIProfiles(LocalFileCAS(self.store_path),SyntheticProtector())
    def call(self,d=None,path='/api/siwc-account-ui',auth=True,origin=True):
        headers={'Content-Type':'application/json'}
        if auth:headers['X-LocalFirst-Token']=self.server.token
        if origin:headers['Origin']=self.server.origin
        request=Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=headers)
        with build_opener(ProxyHandler({})).open(request,timeout=5) as response:
            return json.load(response)
    def prepare(self,provider,slot,purpose='save'):
        data=dict(op='prepare',provider=provider,slot=slot)
        if provider=='gemini':data.update(model=MODEL,purpose=purpose)
        return self.call(data)
    def op(self,prepared,op,**extras):
        return self.call(dict(op=op,provider=prepared['provider'],slot=prepared['slot'],ticket=prepared['ticket'],**extras))
    def wait(self,prepared,state):
        end=time.monotonic()+4
        while time.monotonic()<end:
            result=self.op(prepared,'status')
            if result['state']==state:return result
            if result['state'] in ('failed','refused','expired','cancelled','saved','removed'):self.fail(str(result))
            time.sleep(.02)
        self.fail('Selected fixture transition timed out.')
    def begin(self,prepared,target):
        self.assertEqual(prepared['state'],'prepared')
        self.assertTrue(self.op(prepared,'begin',confirmed=True,plan_consent=True)['ok'])
        return self.wait(prepared,target)
    def finish(self,prepared,target):
        self.assertTrue(self.op(prepared,'finish',confirmed=True)['ok'])
        result=self.wait(prepared,target)
        bridge=self.gpt if prepared['provider']=='gpt' else self.gemini
        worker=bridge._worker
        if worker:worker.join(3)
        self.assertFalse(worker and worker.is_alive())
        return result

    def test_real_one_server_manual_provider_and_slot_switch(self):
        readiness=self.call(path='/api/provider-connections')
        self.assertEqual(readiness['account_hub'],{'fixture_only':True,'providers':['gpt','gemini'],'one_operation':True})
        self.assertTrue(readiness['siwc_account_ui']['fixture_only'])
        self.assertTrue(readiness['gemini_account_ui']['fixture_only'])
        self.assertFalse(readiness['authorization_enabled']);self.assertEqual(readiness['provider_requests'],0)
        g=self.prepare('gpt',3)
        self.assertFalse(self.prepare('gemini',2)['ok']) # no auto-cancel or takeover
        self.assertFalse(self.call(dict(op='begin',provider='gemini',slot=3,ticket=g['ticket'],confirmed=True,plan_consent=True))['ok'])
        self.assertFalse(self.call(dict(op='begin',provider='gpt',slot=2,ticket=g['ticket'],confirmed=True,plan_consent=True))['ok'])
        self.assertFalse(self.op(g,'begin',confirmed=True,plan_consent=False)['ok'])
        self.assertEqual(self.started,[]);self.assertEqual(self.opened,[])
        self.begin(g,'browser_requested');start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(g,'callback_ready');saved_gpt=self.finish(g,'saved')
        self.assertIsNotNone(self.f.vault.load_selected(3));self.assertIsNone(self.f.vault.load_selected(2))
        g2=self.prepare('gemini',2)
        self.assertEqual(g2['provider'],'gemini');self.assertFalse(self.op(g,'status')['ok'])
        self.begin(g2,'browser_requested');saved_2=self.finish(g2,'saved')
        g4=self.prepare('gemini',4);self.begin(g4,'browser_requested');saved_4=self.finish(g4,'saved')
        self.assertTrue(self.store().metadata('gemini',2).saved)
        self.assertTrue(self.store().metadata('gemini',4).saved)
        self.assertFalse(self.store().metadata('gemini',1).saved)
        self.assertNotEqual(self.keys[2],self.keys[4]);self.assertEqual(self.opened,[KEY_PAGE,KEY_PAGE])
        # Remove selected one only, no remote revocation or inference.
        remove=self.prepare('gemini',2,'remove');self.begin(remove,'remove_ready');removed=self.finish(remove,'removed')
        self.assertFalse(self.store().metadata('gemini',2).saved)
        self.assertTrue(self.store().metadata('gemini',4).saved)
        self.assertIsNotNone(self.f.vault.load_selected(3));self.assertEqual(self.opened,[KEY_PAGE,KEY_PAGE])
        for result in (saved_gpt,saved_2,saved_4,removed):
            self.assertTrue(result['fixture_only']);self.assertFalse(result['inference_enabled'])
            self.assertIsNone(result['active_model'])
            for secret in list(self.keys.values())+['dummy-subject','refresh_token','authorization_url','revision','oaiapp_dummy_one']:
                self.assertNotIn(secret,json.dumps(result))
        for key in self.keys.values():self.assertNotIn(key.encode(),self.store_path.read_bytes())
        for path in ('/api/chat','/api/chat-stream','/api/vision','/api/native-composer-launch','/api/plugin-preferences','/api/agent-preferences'):
            with self.assertRaises(HTTPError) as ex:self.call({},path=path)
            self.assertEqual(ex.exception.code,403)
        print(json.dumps({'fixture_only':True,'actual_authenticated_hub':True,'manual_gpt_slot3_saved':True,
            'manual_gemini_slots2_4_saved':True,'selected_gemini2_removed':True,'gemini4_and_gpt3_preserved':True,
            'cross_provider_wrong_ticket_refused':True,'no_remote_inference':True,'provider_requests':0}))

    def test_cleanup_failure_blocks_cross_provider_even_after_stop_resume(self):
        from unittest.mock import patch
        p=self.prepare('gemini',2);self.begin(p,'browser_requested')
        controller=self.gemini._controller;original=EnrollmentController.close
        calls=[]
        def bad_close(obj):
            if obj is controller:
                calls.append(1)
                raise RuntimeError('synthetic close failure')
            return original(obj)
        with patch.object(EnrollmentController,'close',bad_close):
            result=self.finish(p,'cleanup_unconfirmed')
            self.assertEqual(result['provider'],'gemini')
            self.assertTrue(self.store().metadata('gemini',2).saved)
            self.assertFalse(result['inference_enabled'])
            self.assertFalse(self.prepare('gpt',1)['ok'])
            self.assertEqual(self.call({},path='/api/stop')['local_record_receipt']['outcome'],'saved_commit_confirmed')
            self.call({},path='/api/resume')
            self.assertFalse(self.prepare('gpt',1)['ok'])
            self.assertFalse(self.prepare('gemini',4)['ok'])
            self.assertEqual(self.started,[])
            self.assertEqual(calls,[1])
            self.assertFalse(self.store().metadata('gemini',4).saved)

    def test_gpt_saved_cleanup_review_blocks_every_provider_after_stop_resume(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3);self.begin(p,'browser_requested')
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(p,'callback_ready')
        with patch.object(self.f.enrollment,'clear_pending',side_effect=RuntimeError("synthetic cleanup failure")):
            r=self.finish(p,'saved_review_required')
        self.assertEqual(r['slot'],3)
        self.assertTrue(self.f.vault.load_selected(3))
        self.assertFalse(r['inference_enabled'])
        # A terminal save-review receipt is not authority to change provider.
        self.call({},path='/api/stop');self.call({},path='/api/resume')
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.assertFalse(self.prepare('gpt',1)['ok'])
        self.assertTrue(self.call(path='/api/provider-connections')['account_hub']['cleanup_unconfirmed'])
        self.assertEqual(self.opened,[])
        self.assertFalse(self.store().metadata('gemini',2).saved)

    def test_cross_provider_cancel_does_not_erase_gemini_cleanup_warning(self):
        from unittest.mock import patch
        p=self.prepare('gemini',2);self.begin(p,'browser_requested')
        controller=self.gemini._controller
        original=EnrollmentController.close
        def close(obj):
            if obj is controller:raise RuntimeError('synthetic cleanup fault')
            return original(obj)
        with patch.object(EnrollmentController,'close',close):
            self.finish(p,'cleanup_unconfirmed')
            self.call({},path='/api/stop');self.call({},path='/api/resume')
        self.assertTrue(self.call(path='/api/provider-connections')['account_hub']['cleanup_unconfirmed'])
        self.assertFalse(self.prepare('gpt',1)['ok'])

    def test_gpt_completion_receipt_waits_for_final_cleanup(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3);self.begin(p,'browser_requested')
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(p,'callback_ready')
        entered=threading.Event();release=threading.Event()
        original=self.f.flow.cancel
        def delayed():
            entered.set();release.wait(3);return original()
        with patch.object(self.f.flow,'cancel',side_effect=delayed):
            self.op(p,'finish',confirmed=True)
            try:
                self.assertTrue(entered.wait(2))
                self.assertIsNotNone(self.f.vault.load_selected(3))
                self.assertEqual(self.op(p,'status')['state'],'verifying')
                self.assertFalse(self.prepare('gemini',2)['ok'])
            finally:release.set();self.gpt._worker.join(3)
        self.assertEqual(self.op(p,'status')['state'],'saved')
        self.assertEqual(self.prepare('gemini',2)['state'],'prepared')

    def test_gpt_final_cleanup_exception_quarantines_after_saved_commit(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3);self.begin(p,'browser_requested')
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(p,'callback_ready')
        with patch.object(self.f.flow,'cancel',side_effect=RuntimeError('synthetic cleanup exception')):
            self.op(p,'finish',confirmed=True);self.gpt._worker.join(3)
        r=self.op(p,'status')
        self.assertEqual(r['state'],'saved_review_required')
        self.assertIsNotNone(self.f.vault.load_selected(3))
        self.assertFalse(r['inference_enabled'])
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.call({},path='/api/stop');self.call({},path='/api/resume')
        self.assertTrue(self.call(path='/api/provider-connections')['account_hub']['cleanup_unconfirmed'])
        self.assertFalse(self.prepare('gpt',2)['ok'])
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.assertEqual(self.opened,[])

    def test_gpt_cancel_exception_blocks_other_provider_and_redacts(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3);self.begin(p,'browser_requested')
        with patch.object(self.f.flow,'cancel',side_effect=RuntimeError('synthetic private cleanup detail')):
            self.call({},path='/api/stop')
        status=self.call(path='/api/provider-connections')
        self.assertTrue(status['account_hub']['cleanup_unconfirmed'])
        self.assertNotIn('private cleanup detail',json.dumps(status))
        self.call({},path='/api/resume')
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.assertFalse(self.prepare('gpt',2)['ok'])
        self.assertEqual(self.opened,[]);self.f.token_factory.assert_not_called()

    def test_cancel_pending_prepare_and_stop_no_other_operation(self):
        p=self.prepare('gemini',2)
        self.assertFalse(self.call({'op':'begin','slot':2,'ticket':p['ticket'],'confirmed':True,'plan_consent':True})['ok'])
        self.assertFalse(self.prepare('gpt',1)['ok'])
        self.assertFalse(self.call({'op':'cancel','provider':'gpt','slot':2,'ticket':p['ticket']})['ok'])
        self.assertEqual(self.op(p,'cancel')['state'],'cancelled')
        self.assertEqual(self.opened,[]);self.assertEqual(self.dialogs,[])
        q=self.prepare('gpt',1);self.assertEqual(q['state'],'prepared')
        self.call({},path='/api/stop')
        self.assertFalse(self.op(q,'status')['ok']);self.assertFalse(self.prepare('gemini',4)['ok'])
        self.call({},path='/api/resume')
        self.assertEqual(self.prepare('gemini',4)['state'],'prepared')
        self.assertEqual(self.opened,[]);self.assertEqual(self.started,[])
        for auth,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as ex:self.call({'op':'prepare','provider':'gpt','slot':1},auth=auth,origin=origin)
            self.assertEqual(ex.exception.code,403)

    def test_cancel_waits_for_owned_worker_before_other_provider(self):
        entered=threading.Event();release=threading.Event()
        original=self.gemini._backend
        def delayed(active):
            entered.set();release.wait(3)
            return original(active)
        self.gemini._backend=delayed
        p=self.prepare('gemini',2)
        self.op(p,'begin',confirmed=True,plan_consent=True)
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.op(p,'cancel')['state'],'cancelled')
            self.assertFalse(self.prepare('gpt',3)['ok'])
        finally:
            release.set();self.gemini._worker.join(3)
        self.assertFalse(self.gemini._worker.is_alive());self.assertEqual(self.opened,[])
        self.assertEqual(self.prepare('gpt',3)['state'],'prepared');self.assertEqual(self.started,[])

    def test_expiry_refuses_first_new_prepare_and_no_real_bridge(self):
        now=[100.0];self.hub._clock=lambda:now[0]
        p=self.prepare('gpt',1);self.assertEqual(p['state'],'prepared')
        now[0]=500
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.assertEqual(self.opened,[]);self.assertEqual(self.started,[])
        self.assertEqual(self.prepare('gemini',2)['state'],'prepared')
        native=SIWCAccountUIBridge(lambda slot,active:None,fixture_only=False)
        with self.assertRaises(ValueError):AccountReviewHub({'gpt':native,'gemini':self.gemini})
        with self.assertRaises(ValueError):AccountReviewHub({'gpt':self.gpt})

    def test_hub_rejects_wrong_receipt_identity_and_quarantines(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3)
        wrong=dict(self.gpt._view(),slot=2,state='saved')
        with patch.object(self.gpt,'dispatch',return_value=wrong):
            r=self.op(p,'status')
        self.assertFalse(r['ok'])
        self.assertNotEqual(r['state'],'saved')
        self.assertFalse(self.prepare('gemini',2)['ok'])
        self.assertTrue(self.call(path='/api/provider-connections')['account_hub']['cleanup_unconfirmed'])

    def test_hub_rejects_provider_override_and_unknown_fields(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3)
        wrong=dict(self.gpt._view(),provider='gemini',unexpected_detail='private-fixture-marker')
        with patch.object(self.gpt,'dispatch',return_value=wrong):
            r=self.op(p,'status')
        self.assertFalse(r['ok'])
        self.assertNotIn('private-fixture-marker',json.dumps(r))
        self.assertFalse(self.prepare('gemini',2)['ok'])

    def test_hub_rejects_wrong_ticket(self):
        from unittest.mock import patch
        p=self.prepare('gemini',2)
        wrong=dict(self.gemini._view(),ticket='A'*32,state='saved')
        with patch.object(self.gemini,'dispatch',return_value=wrong):
            r=self.op(p,'status')
        self.assertFalse(r['ok'])
        self.assertFalse(self.prepare('gpt',3)['ok'])

    def test_hub_rejects_malformed_prepare_without_forwarding_fields(self):
        from unittest.mock import patch
        original=self.gpt.dispatch
        def malformed(*args):
            return dict(original(*args),provider='gemini',unexpected_detail='private-fixture-marker')
        with patch.object(self.gpt,'dispatch',side_effect=malformed):
            r=self.prepare('gpt',3)
        self.assertFalse(r['ok'])
        self.assertNotIn('private-fixture-marker',json.dumps(r))
        self.assertFalse(self.prepare('gemini',2)['ok'])

    def test_hub_rejects_mismatched_local_cancel_receipt(self):
        from unittest.mock import patch
        p=self.prepare('gemini',2)
        wrong=dict(self.gemini._view(),state='cancelled',slot=None,ticket=None,
                   local_record_receipt={'provider':'gemini','slot':4,'purpose':'save',
                      'outcome':'saved_commit_confirmed','inference_enabled':False})
        with patch.object(self.gemini,'dispatch',return_value=wrong):
            r=self.op(p,'cancel')
        self.assertFalse(r['ok'])
        self.assertNotIn('local_record_receipt',r)
        self.assertFalse(self.prepare('gpt',3)['ok'])

    def test_hub_malformed_global_stop_receipt_is_not_returned(self):
        from unittest.mock import patch
        p=self.prepare('gemini',2)
        wrong={'provider':'gemini','slot':4,'purpose':'save',
               'outcome':'saved_commit_confirmed','inference_enabled':False}
        with patch.object(self.gemini,'cancel',return_value=wrong):
            stopped=self.call({},path='/api/stop')
        self.assertNotIn('local_record_receipt',stopped)
        self.call({},path='/api/resume')
        self.assertFalse(self.prepare('gpt',3)['ok'])
        self.assertTrue(self.call(path='/api/provider-connections')['account_hub']['cleanup_unconfirmed'])

    def test_hub_dispatch_exception_is_redacted_and_sticky(self):
        from unittest.mock import patch
        p=self.prepare('gpt',3)
        with patch.object(self.gpt,'dispatch',side_effect=RuntimeError('private fixture exception')):
            r=self.op(p,'status')
        self.assertFalse(r['ok'])
        self.assertNotIn('private fixture exception',json.dumps(r))
        self.call({},path='/api/stop');self.call({},path='/api/resume')
        self.assertFalse(self.prepare('gemini',2)['ok'])


if __name__=='__main__':unittest.main()
