"""Actual app HTTP selected status from signed synthetic store; zero mutation."""
import json,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_siwc_enrollment_status import SIWCEnrollmentStatus
from localfirst_siwc_vault import _ProtectedSlotRecords
from localfirst_siwc_usage import _ProtectedUsagePause
from localfirst_windows_vault import _NativeExistingReadStore,_NativeStore
from test_siwc_refresh import LeaseFixture
from test_siwc_dispatch import UsageFixture
from test_siwc_manual_transport import callback
from test_core import FakeModels
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
import test_siwc_coordinator as coord

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'synthetic crypto unavailable')
class StatusTests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        p=Path(self.f.temp.name);lease=LeaseFixture(p/'profiles.bin')
        self.f.vault._store=lease
        s=self.f.begin(3);self.f.prepare(s);callback(s,client='oaiapp_dummy_one')
        self.assertEqual(self.f.flow.finish(),'fixture_record_saved')
        self.usage_store=UsageFixture(p/'usage.bin')
        self.pause=_ProtectedUsagePause(self.f.enrollment.host(),self.usage_store,self.f.protect)
        self.pause.initialize_new_installation(confirmed=True)
        self.now=int(time.time())
        self.adapter=SIWCEnrollmentStatus(lambda:(self.f.enrollment,self.f.vault,self.pause),fixture_only=True,clock=lambda:self.now)
        self.models=FakeModels();self.app=LocalFirst(p,models=self.models)
        self.server=LocalServer(0,self.app,siwc_status=self.adapter)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2);self.assertEqual(self.models.calls,[])
    def call(self,data=None,path='/api/siwc-enrollment-status',token=True,origin=True):
        h={'Content-Type':'application/json'}
        if token:h['X-LocalFirst-Token']=self.server.token
        if origin:h['Origin']=self.server.origin
        req=Request(self.server.origin+path,data=None if data is None else json.dumps(data).encode(),headers=h)
        with urlopen(req,timeout=5) as r:return json.loads(r.read())
    def test_selected_saved_other_slot_empty_and_no_mutation(self):
        prior=self.f.vault._store.read();u=self.usage_store.read()
        self.assertTrue(self.call(path='/api/provider-connections')['siwc_status_review'])
        r=self.call({'slot':3});self.assertEqual(r['state'],'local_record_saved')
        self.assertTrue(r['stored_plan_scope']);self.assertFalse(r['active'] or r['live_enabled'] or r['inference_verified'])
        self.assertEqual(self.call({'slot':2})['state'],'empty')
        self.assertEqual(prior,self.f.vault._store.read());self.assertEqual(u,self.usage_store.read())
        for secret in ('oaiapp_dummy_one','dummy-subject','synthetic-refresh','revision','access_token'):
            self.assertNotIn(secret,json.dumps(r))
    def test_actual_identity_only_and_ready_scope_separate(self):
        # Signed dummy identity-only record, not live model entitlement.
        start=self.f.begin(2);self.f.prepare(start,client='oaiapp_dummy_two',subject='dummy-other-subject',scope='openid profile email')
        callback(start,client='oaiapp_dummy_two');self.assertEqual(self.f.flow.finish(),'fixture_record_saved')
        prior=self.f.vault._store.read();u=self.usage_store.read()
        identity=self.call({'slot':2});granted=self.call({'slot':3});empty=self.call({'slot':1})
        self.assertEqual(identity['state'],'local_record_saved');self.assertFalse(identity['stored_plan_scope'])
        self.assertTrue(granted['stored_plan_scope']);self.assertEqual(identity['usage_state'],'ready')
        self.assertEqual(empty['state'],'empty')
        for row in (identity,granted,empty):
            self.assertTrue(row['fixture_only']);self.assertFalse(row['active'] or row['inference_verified'] or row['live_enabled']);self.assertEqual(row['provider_requests'],0)
        self.assertEqual(prior,self.f.vault._store.read());self.assertEqual(u,self.usage_store.read())
        print(json.dumps({'actual_authenticated_http':True,'synthetic_identity_only':True,'stored_scope_separate':True,'local_ready_not_inference':True,'empty_slot_independent':True,'provider_requests':0,'no_mutation':True}))
    def test_expiry_quarantine_and_provider_pause_visible(self):
        r=self.f.vault.load_selected(3);self.now=r.tokens.access_expires_at+1
        self.assertEqual(self.call({'slot':3})['state'],'access_expired')
        self.f.vault.begin_renewal(3,r.revision,now=self.now)
        rev=self.pause.begin();self.pause.finish(rev,'limit')
        a=self.call({'slot':3});self.assertEqual(a['state'],'renewal_quarantined');self.assertEqual(a['usage_state'],'limit')
        self.assertEqual(self.call({'slot':2})['usage_state'],'limit')
    def test_locked_tampered_stop_and_no_default_access(self):
        with self.f.vault.refresh_lease(3):self.assertEqual(self.call({'slot':3})['state'],'unavailable')
        self.usage_store.path.write_bytes(b'invalid')
        self.assertEqual(self.call({'slot':3})['state'],'unavailable')
        self.app.stop();self.assertEqual(self.call({'slot':3})['state'],'unavailable')
        self.server.siwc_status=None
        with self.assertRaises(HTTPError) as e:self.call({'slot':3})
        self.assertEqual(e.exception.code,404)
    def test_changed_revision_during_selected_read_refused(self):
        self.now=self.f.vault.load_selected(3).tokens.access_expires_at-60
        original=self.f.vault.load_registration;calls=[0]
        def changed(slot):
            result=original(slot);calls[0]+=1
            if calls[0]==1:
                r=self.f.vault.load_selected(slot)
                self.f.vault.begin_renewal(slot,r.revision,now=self.now)
            return result
        with patch.object(self.f.vault,'load_registration',changed):
            self.assertEqual(self.call({'slot':3})['state'],'unavailable')
        self.assertEqual(self.call({'slot':3})['state'],'renewal_quarantined')
    def test_auth_root_injection_and_read_only(self):
        for token,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as e:self.call({'slot':3},token=token,origin=origin)
            self.assertEqual(e.exception.code,403)
        self.assertIsNone(self.call({'slot':3,'root':'dummy'})['slot'])
        with self.assertRaises(HTTPError) as e:self.call({'prompt':'dummy'},path='/api/chat')
        self.assertEqual(e.exception.code,403)

class ExistingStoreDesignTests(unittest.TestCase):
    def test_read_uses_existing_only_and_refuses_write(self):
        from contextlib import contextmanager
        store=_NativeExistingReadStore(r'C:\Dummy\Vault','profiles.bin');seen=[]
        @contextmanager
        def locked(own,name='storage.lock',*,existing_only=False):
            seen.append((name,existing_only));yield None,None
        with patch.object(_NativeStore,'_locked',locked),patch.object(_NativeStore,'_read',return_value=b'dummy'):
            self.assertEqual(store.read(),b'dummy')
            with store.refresh_lease(3):pass
        self.assertEqual(seen,[('storage.lock',True),('refresh-3.lock',True)])
        with self.assertRaises(ValueError):store.compare_exchange(None,b'x')
