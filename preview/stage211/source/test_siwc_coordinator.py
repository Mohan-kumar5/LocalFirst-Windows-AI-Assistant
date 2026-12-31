"""Real local callback, concrete injected HTTPS exchange/JWKS, signed dummy IDs."""
import json,tempfile,time,threading,unittest
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from unittest.mock import Mock,patch
from localfirst_siwc_coordinator import _ReviewedManualFlowCandidate
from localfirst_siwc_profiles import ProfileFlowError,begin_live_sign_in
from localfirst_siwc_identity import ISSUER,IdentityError
from localfirst_siwc import SCOPES,RESOURCE
from localfirst_siwc_vault import _ProtectedSlotRecords
from localfirst_windows_vault import _InstallationRecords
from test_siwc_manual_transport import callback,FakeConnection,FakeResponse
from test_siwc_issuer import discovery,response
import test_siwc_vault as storage
import test_siwc_identity as signed

@unittest.skipUnless(storage.HAVE_CRYPTO and signed.HAVE_JOSE,'synthetic crypto unavailable')
class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);p=Path(self.temp.name)
        self.protect=storage._FixtureProtector();self.profiles=storage._FixtureFile(p/'profiles.bin')
        self.enrollment=_InstallationRecords(storage._FixtureFile(p/'installation.bin'),self.protect);host=self.enrollment.host()
        self.vault=_ProtectedSlotRecords(host,self.protect,self.profiles)
        signed.SyntheticIdentityTests.setUpClass()
        self.signer=signed.SyntheticIdentityTests()
        self.token_connections=[];self.issuer_connections=[];self.token_factory=Mock(side_effect=lambda *a,**kw:self.token_connections.pop(0))
        self.issuer_factory=Mock(side_effect=lambda *a,**kw:self.issuer_connections.pop(0))
        self.pin=patch('localfirst_siwc_identity.version',side_effect=lambda n:{'PyJWT':'2.15.1','cryptography':'51.0.1'}[n])
        self.pin.start();self.addCleanup(self.pin.stop)
        self.flow=_ReviewedManualFlowCandidate(host,self.vault,self.enrollment,confirmed=True,
            _token_connection_factory=self.token_factory,_issuer_connection_factory=self.issuer_factory)
        self.addCleanup(self.flow.cancel)
    def begin(self,slot=1):
        return self.flow.begin(slot,confirmed=True,plan_permission_confirmed=True)
    def prepare(self,start,client='oaiapp_dummy_one',subject='dummy-subject',scope=SCOPES,access_changes=None,access_key=None,**claims):
        nonce=parse_qs(urlsplit(start.authorization_url).query)['nonce'][0];now=int(time.time())
        data=dict(iss=ISSUER,aud=client,sub=subject,nonce=nonce,iat=now-1,exp=now+1200);data.update(claims)
        token=self.signer.token(data)
        access=dict(iss=ISSUER,aud=RESOURCE,sub=subject,client_id=client,scope=scope,iat=now-1,exp=now+550,nbf=now-1,jti='dummy-jti')
        access['https://api.openai.com/auth']={'per_user_salt':'opaque','encrypted_auth_metadata':'opaque'}
        access.update(access_changes or {})
        grant=json.dumps(dict(id_token=token,access_token=self.signer.token(access,key=access_key),refresh_token='synthetic-refresh' if 'offline_access' in scope.split() else None,
            token_type='Bearer',expires_in=600,scope=scope)).encode()
        self.token_connections.append(FakeConnection(FakeResponse(200,grant,[('Content-Type','application/json')])))
        self.issuer_connections.extend([FakeConnection(response(discovery())),FakeConnection(response(json.dumps({'keys':[self.signer.jwk]}).encode()))])
    def test_full_new_returning_and_scope_not_inference(self):
        s=self.begin();self.prepare(s)
        status,body,_=callback(s,client='oaiapp_dummy_one',extra={'iss':ISSUER})
        self.assertEqual(status,200);self.assertNotIn(b'synthetic-access',body);self.assertNotIn(b'oaiapp_dummy_one',body)
        self.assertEqual(self.flow.finish(),'fixture_record_saved')
        self.assertEqual(self.flow.status()['active_slot'],1);self.assertFalse(self.flow.status()['live_enabled'])
        self.assertTrue(self.vault.load_selected(1).plan_scope_granted)
        self.assertIsNone(self.enrollment.get_pending(1));self.assertEqual(self.token_factory.call_count,1)
        with self.assertRaises(ProfileFlowError):self.flow.finish()
        s=self.begin(1);self.assertEqual(parse_qs(urlsplit(s.authorization_url).query)['client_id'],['oaiapp_dummy_one'])
        self.prepare(s,scope='openid profile email')
        self.assertEqual(callback(s,client=None)[0],200)
        self.assertEqual(self.flow.finish(),'fixture_record_saved')
        self.assertFalse(self.vault.load_selected(1).plan_scope_granted)
        self.assertEqual(self.token_factory.call_count,2);self.assertEqual(self.issuer_factory.call_count,4)
        self.assertNotIn('dummy-subject',repr(self.flow.status()))
    def test_no_consent_wrong_state_issuer_and_no_exchange(self):
        with self.assertRaises(ProfileFlowError):self.flow.begin(1,confirmed=True,plan_permission_confirmed=False)
        s=self.begin();self.assertEqual(callback(s,state='wrong')[0],400)
        self.assertEqual(self.flow.finish(),'callback_not_ready')
        self.assertEqual(callback(s,extra={'iss':'https://wrong.invalid'})[0],400)
        self.assertEqual(self.flow.finish(),'denied_or_invalid')
        self.token_factory.assert_not_called();self.issuer_factory.assert_not_called()
        self.assertIsNone(self.vault.load_selected(1))
    def test_wrong_nonce_wrong_audience_and_saved_subject_refused(self):
        for invalid in ({'nonce':'wrong'},{'aud':'oaiapp_wrong'}):
            s=self.begin();self.prepare(s,**invalid)
            self.assertEqual(callback(s,client='oaiapp_dummy_one')[0],200)
            self.assertEqual(self.flow.finish(),'identity_or_storage_refused')
            self.assertIsNone(self.vault.load_selected(1))
        s=self.begin();self.prepare(s)
        callback(s,client='oaiapp_dummy_one');self.assertEqual(self.flow.finish(),'fixture_record_saved')
        prev=self.vault.load_registration(1)
        s=self.begin();self.prepare(s,subject='wrong-sub')
        callback(s,client=None);self.assertEqual(self.flow.finish(),'identity_or_storage_refused')
        self.assertEqual(self.vault.load_registration(1),prev)
    def test_duplicate_client_pre_exchange_and_wrong_returning_client(self):
        s=self.begin();self.prepare(s)
        callback(s,client='oaiapp_dummy_one');self.assertEqual(self.flow.finish(),'fixture_record_saved')
        count=self.token_factory.call_count
        s=self.begin(2);callback(s,client='oaiapp_dummy_one')
        self.assertEqual(self.flow.finish(),'duplicate_registration_refused');self.assertEqual(self.token_factory.call_count,count)
        s=self.begin(1);self.assertEqual(callback(s,client='oaiapp_wrong')[0],400)
        self.assertEqual(self.flow.finish(),'denied_or_invalid');self.assertEqual(self.token_factory.call_count,count)
        self.assertEqual(self.flow.status()['active_slot'],1)
    def test_cancel_during_exchange_no_metadata_or_persist(self):
        s=self.begin();self.prepare(s);callback(s,client='oaiapp_dummy_one')
        c=self.token_connections[0];old=c.getresponse;entered=threading.Event();release=threading.Event();result=[]
        def held():
            entered.set();release.wait(3);return old()
        c.getresponse=held
        worker=threading.Thread(target=lambda:result.append(self.flow.finish()));worker.start()
        try:
            self.assertTrue(entered.wait(2));self.flow.cancel()
        finally:release.set();worker.join(4)
        self.assertEqual(result,['profile_changed_or_cancelled']);self.issuer_factory.assert_not_called()
        self.assertIsNone(self.vault.load_selected(1));self.assertIsNone(self.flow.status()['active_slot'])
    def test_protected_persistence_failure_refuses_activation(self):
        s=self.begin();self.prepare(s)
        callback(s,client='oaiapp_dummy_one');self.profiles.fail=True
        self.assertEqual(self.flow.finish(),'identity_or_storage_refused')
        self.assertIsNone(self.flow.status()['active_slot']);self.assertFalse(self.flow.status()['storage_ready'])
        self.assertEqual(self.enrollment.get_pending(1),'oaiapp_dummy_one')
        with self.assertRaises(ProfileFlowError):begin_live_sign_in()

    def test_cancel_during_issuer_metadata_discards_verified_late_result(self):
        s=self.begin();self.prepare(s);callback(s,client='oaiapp_dummy_one')
        c=self.issuer_connections[1];old=c.getresponse;entered=threading.Event();release=threading.Event();results=[]
        def held():
            entered.set();release.wait(3);return old()
        c.getresponse=held
        worker=threading.Thread(target=lambda:results.append(self.flow.finish()));worker.start()
        try:
            self.assertTrue(entered.wait(2));self.flow.cancel()
        finally:release.set();worker.join(4)
        self.assertEqual(results,['profile_changed_or_cancelled'])
        self.assertIsNone(self.vault.load_selected(1))
        self.assertIsNone(self.flow.status()['active_slot'])

    def test_other_worker_quarantine_clears_active_status(self):
        s=self.begin();self.prepare(s)
        callback(s,client='oaiapp_dummy_one');self.assertEqual(self.flow.finish(),'fixture_record_saved')
        r=self.vault.load_selected(1)
        self.vault.begin_renewal(1,r.revision,now=r.tokens.access_expires_at-10)
        status=self.flow.status()
        self.assertIsNone(status['active_slot']);self.assertTrue(status['slots'][0].renewal_quarantined)
        with self.assertRaises(ProfileFlowError):self.flow.select(1,confirmed=True)

    def test_initial_access_binding_refused_before_persist(self):
        for changes in ({'sub':'wrong'},{'client_id':'oaiapp_wrong'},{'aud':'https://wrong.invalid'},
                        {'scope':'openid'},{'scope':SCOPES+' email'},{'nbf':int(time.time())+60},
                        {'https://api.openai.com/auth':'invalid'},{'exp':int(time.time())-1}):
            with self.subTest(changes=changes):
                s=self.begin();self.prepare(s,access_changes=changes)
                callback(s,client='oaiapp_dummy_one')
                self.assertEqual(self.flow.finish(),'identity_or_storage_refused')
                self.assertIsNone(self.vault.load_selected(1))
        s=self.begin();self.prepare(s,access_key=self.signer.other)
        callback(s,client='oaiapp_dummy_one')
        self.assertEqual(self.flow.finish(),'identity_or_storage_refused')
        self.assertIsNone(self.vault.load_selected(1))

    def test_signed_access_expiry_clamps_and_stale_revision_refused(self):
        s=self.begin();self.prepare(s)
        callback(s,client='oaiapp_dummy_one');self.assertEqual(self.flow.finish(),'fixture_record_saved')
        r=self.vault.load_selected(1)
        self.assertLess(r.tokens.access_expires_at,r.tokens.saved_at+600)
        s=self.begin();self.prepare(s);callback(s,client=None)
        c=self.issuer_connections[1];old=c.getresponse
        def changed():
            self.vault.begin_renewal(1,r.revision,now=r.tokens.access_expires_at-10)
            return old()
        c.getresponse=changed
        self.assertEqual(self.flow.finish(),'profile_changed_or_cancelled')
        self.assertIsNone(self.vault.load_selected(1))
