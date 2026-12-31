"""Actual app HTTP and callback, async account UI with signed dummy provider."""
import json,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_siwc_account_ui import SIWCAccountUIBridge
from test_core import FakeModels
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_manual_transport import callback
import test_siwc_coordinator as coord

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'synthetic crypto unavailable')
class AccountUITests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.started=[];self.preparations=[]
        def backend(slot,active):
            self.preparations.append(slot);return self.f.flow
        self.bridge=SIWCAccountUIBridge(backend,fixture_only=True,handoff=self.started.append)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.models=FakeModels();self.app=LocalFirst(Path(self.tmp.name),models=self.models)
        self.server=LocalServer(0,self.app,siwc_account_ui=self.bridge)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        if self.bridge._worker:self.bridge._worker.join(3)
        self.assertEqual(self.models.calls,[])
    def call(self,d=None,path='/api/siwc-account-ui',token=True,origin=True):
        h={'Content-Type':'application/json'}
        if token:h['X-LocalFirst-Token']=self.server.token
        if origin:h['Origin']=self.server.origin
        req=Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h)
        with urlopen(req,timeout=5) as r:return json.loads(r.read())
    def prepare(self,slot=3):return self.call(dict(op='prepare',provider='gpt',slot=slot))
    def op(self,p,op,**kw):
        return self.call(dict(op=op,slot=p['slot'],ticket=p['ticket'],**kw))
    def wait(self,p,state):
        end=time.monotonic()+4
        while time.monotonic()<end:
            r=self.op(p,'status')
            if r['state']==state:return r
            if r['state'] in ('failed','refused','expired'):self.fail(r['state'])
            time.sleep(.025)
        self.fail('state not reached: '+state)
    def test_actual_click_consent_browser_callback_and_save(self):
        view=self.call(path='/api/provider-connections')
        self.assertTrue(view['siwc_account_ui']['fixture_only']);self.assertFalse(view['authorization_enabled'])
        p=self.prepare();self.assertEqual(p['state'],'prepared');self.assertEqual(self.preparations,[])
        self.assertFalse(self.op(p,'begin',confirmed=True,plan_consent=False)['ok'])
        self.assertEqual(self.preparations,[])
        self.assertEqual(self.op(p,'begin',confirmed=True,plan_consent=True)['state'],'preparing')
        self.wait(p,'browser_requested');self.assertEqual(len(self.started),1)
        self.assertFalse(self.op(p,'begin',confirmed=True,plan_consent=True)['ok'])
        self.assertFalse(self.op(p,'finish',confirmed=True)['ok'])
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(p,'callback_ready');self.assertFalse(self.op(p,'finish',confirmed=False)['ok'])
        self.assertEqual(self.op(p,'finish',confirmed=True)['state'],'verifying')
        result=self.wait(p,'saved')
        self.assertIsNotNone(self.f.vault.load_selected(3));self.assertIsNone(self.f.vault.load_selected(1))
        self.assertFalse(result['inference_enabled']);self.assertIsNone(result['active_model'])
        for secret in ('oaiapp_dummy_one','dummy-subject','authorization_url','nonce','refresh_token'):
            self.assertNotIn(secret,json.dumps([p,result]))
        self.assertFalse(self.op(p,'finish',confirmed=True)['ok'])
    def test_cancel_stop_auth_wrong_slot_and_default(self):
        for token,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as e:self.call({'op':'prepare','provider':'gpt','slot':1},token=token,origin=origin)
            self.assertEqual(e.exception.code,403)
        p=self.prepare();self.assertFalse(self.call(dict(op='begin',slot=2,ticket=p['ticket'],confirmed=True,plan_consent=True))['ok'])
        self.assertFalse(self.call(dict(op='begin',slot=3,ticket=p['ticket'],confirmed=True,plan_consent=True,root='dummy'))['ok'])
        self.op(p,'begin',confirmed=True,plan_consent=True);self.wait(p,'browser_requested')
        self.call({},path='/api/stop');self.assertFalse(self.op(p,'status')['ok'])
        self.f.token_factory.assert_not_called();self.assertEqual(self.f.flow.pending_status(),'none')
        self.server.siwc_account_ui=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
    def test_cancel_during_async_preflight_prevents_browser(self):
        entered=threading.Event();release=threading.Event()
        def backend(slot,active):
            entered.set();release.wait(3);return self.f.flow
        self.bridge._backend=backend
        p=self.prepare();self.op(p,'begin',confirmed=True,plan_consent=True)
        try:
            self.assertTrue(entered.wait(2));self.op(p,'cancel')
        finally:release.set();self.bridge._worker.join(3)
        self.assertEqual(self.started,[]);self.f.token_factory.assert_not_called()
        self.assertEqual(self.f.flow.pending_status(),'none')
    def test_usage_gate_changed_ready_revision_refuses_exact_slot_exchange(self):
        from localfirst_siwc_usage import _ProtectedUsagePause
        from test_siwc_dispatch import UsageFixture
        from test_siwc_refresh import LeaseFixture
        root=Path(self.f.temp.name)
        self.f.vault._store=LeaseFixture(root/'profiles.bin')
        usage=_ProtectedUsagePause(self.f.enrollment.host(),UsageFixture(root/'usage.bin'),self.f.protect)
        usage.initialize_new_installation(confirmed=True);baseline=usage.status()
        self.f.flow._bind_authorization_usage(usage,baseline)
        p=self.prepare(3);self.op(p,'begin',confirmed=True,plan_consent=True);self.wait(p,'browser_requested')
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.wait(p,'callback_ready')
        with usage.lease():
            revision=usage.begin();usage.finish(revision,'ready')
        changed=usage.status();self.assertNotEqual(changed,baseline)
        self.op(p,'finish',confirmed=True)
        end=time.monotonic()+4
        while time.monotonic()<end and self.op(p,'status')['state']!='failed':time.sleep(.025)
        self.assertEqual(self.op(p,'status')['state'],'failed')
        self.f.token_factory.assert_not_called();self.assertIsNone(self.f.vault.load_selected(3));self.assertEqual(usage.status(),changed)
        print(json.dumps({'actual_authenticated_http':True,'ready_revision_changed_during_browser_wait':True,'exchange_refused':True,'no_record_saved':True,'usage_unchanged':True,'provider_requests':0}))
    def test_saved_cleanup_uncertain_blocks_more_authorizations(self):
        from unittest.mock import patch
        p=self.prepare(3);self.op(p,'begin',confirmed=True,plan_consent=True);self.wait(p,'browser_requested')
        start=self.started[0];self.f.prepare(start);callback(start,client='oaiapp_dummy_one');self.wait(p,'callback_ready')
        with patch.object(self.f.enrollment,'clear_pending',side_effect=RuntimeError("dummy cleanup failure")):
            self.op(p,'finish',confirmed=True);result=self.wait(p,'saved_review_required')
        self.assertFalse(result['inference_enabled']);self.assertIsNotNone(self.f.vault.load_selected(3))
        self.assertIsNone(self.f.vault.load_selected(2))
        self.assertFalse(self.prepare(2)['ok'])
        self.call({},path='/api/stop');self.call({},path='/api/resume')
        self.assertFalse(self.prepare(2)['ok']);self.f.token_factory.assert_called_once()
        from localfirst_siwc_coordinator import _require_enrollment_cleanup_confirmed
        from localfirst_siwc_profiles import ProfileFlowError
        with self.assertRaises(ProfileFlowError):_require_enrollment_cleanup_confirmed(self.f.vault,self.f.enrollment)

        print(json.dumps({"actual_authenticated_http":True,"signed_dummy_record_saved":True,"cleanup_uncertain_not_failed_login":True,"new_slot_blocked_after_stop_resume":True,"real_provider_requests":0}))
    def test_standalone_cleanup_uncertainty_visible_after_stop_resume(self):
        from unittest.mock import patch
        p=self.prepare(3);self.op(p,'begin',confirmed=True,plan_consent=True);self.wait(p,'browser_requested')
        with patch.object(self.f.flow,'cancel',side_effect=RuntimeError('private synthetic detail')):
            self.call({},path='/api/stop')
        v=self.call(path='/api/provider-connections')
        self.assertEqual(v['siwc_account_ui'],{'fixture_only':True,'cleanup_unconfirmed':True})
        self.assertNotIn('private synthetic detail',json.dumps(v))
        self.call({},path='/api/resume')
        self.assertFalse(self.prepare(2)['ok']);self.f.token_factory.assert_not_called()

    def test_expiration_receipt_exact_slot_and_no_replay(self):
        now=[1.0];self.bridge._clock=lambda:now[0]
        p=self.prepare(3);now[0]+=61
        r=self.op(p,'status');self.assertEqual(r['state'],'expired');self.assertEqual(r['slot'],3);self.assertEqual(r['ticket'],p['ticket'])
        self.assertFalse(self.op(p,'status')['ok']);self.assertFalse(self.op(p,'begin',confirmed=True,plan_consent=True)['ok'])
        self.assertEqual(self.preparations,[]);self.assertEqual(self.started,[]);self.f.token_factory.assert_not_called()
    def test_isolated_non_account_route_refused(self):
        with self.assertRaises(HTTPError) as e:self.call({'prompt':'dummy'},path='/api/chat')
        self.assertEqual(e.exception.code,403)
