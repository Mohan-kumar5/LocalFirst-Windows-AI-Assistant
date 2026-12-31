"""Actual authenticated app HTTP -> reviewed coordinator -> local callback."""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_siwc_bridge import SIWCFixtureBridge
from test_core import FakeModels
import test_siwc_coordinator as coord
from test_siwc_manual_transport import callback
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_identity import HAVE_JOSE

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'fixture crypto unavailable')
class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.fixture=coord.CoordinatorTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.starts=[];self.bridge=SIWCFixtureBridge(self.fixture.flow,handoff=self.starts.append)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name);(p/'demo').mkdir()
        self.models=FakeModels();self.app=LocalFirst(p,models=self.models)
        self.server=LocalServer(0,self.app,siwc_fixture=self.bridge)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2);self.assertEqual(self.models.calls,[])
    def call(self,d=None,path='/api/siwc-fixture',token=True,origin=True):
        h={'Content-Type':'application/json'}
        if token:h['X-LocalFirst-Token']=self.server.token
        if origin:h['Origin']=self.server.origin
        req=Request(self.server.origin+path,data=None if d is None else json.dumps(d).encode(),headers=h)
        with urlopen(req,timeout=5) as r:return json.loads(r.read())
    def prepare(self,slot=3):return self.call(dict(op='prepare',provider='gpt',slot=slot))
    def begin(self,p,**kw):
        d=dict(op='begin',slot=p['slot'],ticket=p['ticket'],confirmed=True,synthetic_plan_consent=True);d.update(kw)
        return self.call(d)
    def finish(self,p):return self.call(dict(op='finish',slot=p['slot'],ticket=p['ticket']))
    def test_real_http_selected_fixture_callback_signed_grant(self):
        self.assertTrue(self.call(path='/api/provider-connections')['siwc_fixture_enabled'])
        p=self.prepare();self.assertEqual(p['state'],'prepared');self.assertEqual(self.starts,[])
        self.assertEqual(self.begin(p)['state'],'waiting');self.assertEqual(len(self.starts),1)
        self.assertFalse(self.begin(p)['ok']);self.assertEqual(self.finish(p)['state'],'waiting')
        start=self.starts[0];self.fixture.prepare(start);self.assertEqual(callback(start,client='oaiapp_dummy_one')[0],200)
        result=self.finish(p);self.assertEqual(result['state'],'fixture_saved')
        self.assertEqual(result['provider_requests'],0);self.assertFalse(result['live_enabled'])
        self.assertFalse(self.finish(p)['ok'])
        self.assertIsNotNone(self.fixture.vault.load_selected(3));self.assertIsNone(self.fixture.vault.load_selected(1))
        for sensitive in ('oaiapp_dummy','dummy-subject','authorization_url','refresh_token'):
            self.assertNotIn(sensitive,json.dumps([p,result]))
        view=self.call(path='/api/provider-connections');self.assertIsNone(view['active']);self.assertFalse(view['authorization_enabled'])
    def test_csrf_wrong_slot_no_consent_cancel_stop_and_replay(self):
        for token,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as e:self.call(dict(op='prepare',provider='gpt',slot=1),token=token,origin=origin)
            self.assertEqual(e.exception.code,403)
        p=self.prepare();self.assertFalse(self.begin(p,slot=1)['ok'])
        p=self.prepare();self.assertFalse(self.begin(p,synthetic_plan_consent=False)['ok'])
        self.assertEqual(self.starts,[])
        p=self.prepare();self.begin(p);self.call(dict(op='cancel'))
        self.assertFalse(self.finish(p)['ok']);self.assertEqual(self.fixture.flow.pending_status(),'none')
        p=self.prepare();self.begin(p);self.call({},path='/api/stop')
        self.assertFalse(self.finish(p)['ok']);self.assertEqual(self.fixture.flow.pending_status(),'none')
        self.fixture.token_factory.assert_not_called()
    def test_duplicate_json_and_extra_credentials_refused(self):
        req=Request(self.server.origin+'/api/siwc-fixture',data=b'{"op":"prepare","provider":"gpt","slot":3,"slot":4}',
            headers={'Content-Type':'application/json','Origin':self.server.origin,'X-LocalFirst-Token':self.server.token})
        with self.assertRaises(HTTPError) as e:urlopen(req,timeout=5)
        self.assertEqual(e.exception.code,400)
        self.assertFalse(self.call(dict(op='prepare',provider='gpt',slot=3,password='dummy'))['ok'])
        self.assertEqual(self.starts,[])
    def test_stale_preflight_and_missing_default_bridge(self):
        p=self.prepare();self.fixture.enrollment.remember_pending(3,'oaiapp_superceded')
        self.assertFalse(self.begin(p)['ok']);self.assertEqual(self.starts,[])
        self.server.siwc_fixture=None
        with self.assertRaises(HTTPError) as e:self.prepare()
        self.assertEqual(e.exception.code,404)
        self.assertNotIn('siwc_fixture_enabled',self.call(path='/api/provider-connections'))
