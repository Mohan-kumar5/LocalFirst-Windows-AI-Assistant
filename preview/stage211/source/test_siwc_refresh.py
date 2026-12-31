"""Selected renewal through injected concrete HTTPS, real dummy signatures."""
from contextlib import contextmanager
import json,tempfile,time,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.parse import parse_qs
from localfirst_siwc import SCOPES,RESOURCE,TOKEN_ENDPOINT
from localfirst_siwc_identity import ISSUER,VerifiedIdentity
from localfirst_siwc_refresh import _SelectedRefreshCandidate
from localfirst_siwc_vault import _ProtectedSlotRecords,TokenBundle,VaultError
from localfirst_siwc_https import ExactHTTPSExchangeTransport
from test_siwc_manual_transport import FakeConnection,FakeResponse
import test_siwc_vault as storage
import test_siwc_identity as signed

class LeaseFixture(storage._FixtureFile):
    def __init__(self,path):super().__init__(path);self.leases=[threading.Lock() for _ in range(5)]
    @contextmanager
    def refresh_lease(self,slot):
        lock=self.leases[slot-1]
        if not lock.acquire(False):raise VaultError('busy')
        try:yield
        finally:lock.release()

@unittest.skipUnless(storage.HAVE_CRYPTO and signed.HAVE_JOSE,'fixture crypto unavailable')
class RenewalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=LeaseFixture(Path(self.temp.name)/'profiles.bin')
        self.protector=storage._FixtureProtector();self.vault=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        self.now=int(time.time());self.client='oaiapp_refresh_dummy';self.subject='dummy-subject'
        self.ident=VerifiedIdentity(1,self.client,ISSUER,self.subject,self.now+1,None,True)
        self.revision=self.vault.save(self.ident,TokenBundle('old-id','old-access','old-refresh',self.now+10,self.now-100,SCOPES))
        # Another valid slot must never be touched.
        self.other=self.vault.save(VerifiedIdentity(2,'oaiapp_other',ISSUER,'other-subject',self.now+500,None,True),
            TokenBundle('other-id','other-access','other-refresh',self.now+10,self.now-100,SCOPES))
        signed.SyntheticIdentityTests.setUpClass();self.signer=signed.SyntheticIdentityTests()
        self.issuer=Mock();self.issuer.fetch.return_value=json.dumps({'keys':[self.signer.jwk]}).encode()
        self.connections=[];self.factory=Mock(side_effect=lambda *a,**k:self.connections.pop(0))
        self.transport=ExactHTTPSExchangeTransport(_connection_factory=self.factory)
        self.pin=patch('localfirst_siwc_identity.version',side_effect=lambda n:{'PyJWT':'2.15.1','cryptography':'51.0.1'}[n])
        self.pin.start();self.addCleanup(self.pin.stop)
        self.flow=_SelectedRefreshCandidate(self.vault,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
        self.flow.select(1,confirmed=True)
    def data(self,**changes):
        claims=dict(iss=ISSUER,aud=RESOURCE,sub=self.subject,client_id=self.client,scope=SCOPES,
                    iat=self.now-1,exp=self.now+3500,nbf=self.now-1,jti="dummy-refresh-jti")
        claims["https://api.openai.com/auth"]={"per_user_salt":"opaque","encrypted_auth_metadata":"opaque"}
        claims.update(changes)
        return dict(access_token=self.signer.token(claims),refresh_token='new-refresh',token_type='Bearer',expires_in=3600,scope=SCOPES)
    def enqueue(self,status,data):
        c=FakeConnection(FakeResponse(status,json.dumps(data).encode(),[('Content-Type','application/json')]))
        self.connections.append(c);return c
    def renew(self):return self.flow.renew(1,expected_revision=self.revision,confirmed=True)
    def assert_quarantined(self):
        reopened=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        self.assertIsNone(reopened.load_selected(1))
        binding=reopened.load_registration(1)
        self.assertTrue(binding.renewal_quarantined);self.assertFalse(binding.signed_in)
        self.assertEqual(binding.client_id,self.client);self.assertNotEqual(binding.revision,self.revision)
        self.assertTrue(reopened.status(self.now)[0].renewal_quarantined)
        self.assertEqual(reopened.load_selected(2).revision,self.other)
        self.assertNotIn(b'old-refresh',self.store.read())
        return binding.revision
    def rearm(self):
        marker=self.assert_quarantined();self.now+=2
        ident=VerifiedIdentity(1,self.client,ISSUER,self.subject,self.now+1000,None,True)
        tokens=TokenBundle('old-id','old-access','old-refresh',self.now+10,self.now,SCOPES)
        with self.assertRaises(VaultError):self.vault.save(ident,tokens,expected_revision=marker)
        self.revision=self.vault.reauthorize_selected(ident,tokens,expected_revision=marker,authorization_started_at=self.now)
    def test_rotation_exact_form_and_retained_expired_id(self):
        self.now+=5 # prior ID expired; only historical retained hint
        c=self.enqueue(200,self.data());self.assertEqual(self.renew(),'selected_renewal_saved')
        actual=parse_qs(c.calls[0][1]['body'].decode())
        self.assertEqual(actual,{'grant_type':['refresh_token'],'client_id':[self.client],
            'refresh_token':['old-refresh'],'resource':[RESOURCE]})
        self.assertEqual(c.calls[0][0],('POST','/api/accounts/oauth/token'));self.assertTrue(c.closed)
        r=self.vault.load_selected(1);self.assertNotEqual(r.revision,self.revision);self.assertEqual(r.tokens.id_token,'old-id')
        self.assertEqual(r.tokens.refresh_token,'new-refresh');self.assertEqual(r.tokens.access_expires_at,self.now+3500)
        self.assertEqual(self.vault.load_selected(2).revision,self.other)
        self.assertEqual(self.renew(),'renewal_not_due_or_stale')
        self.assertEqual(self.factory.call_count,1)
    def test_terminal_clears_only_selected_tokens_and_retains_binding(self):
        self.enqueue(400,{'error':'invalid_grant'})
        self.assertEqual(self.renew(),'unusable_tokens_cleared_reauthorize')
        self.assertIsNone(self.vault.load_selected(1));r=self.vault.load_registration(1)
        self.assertEqual(r.client_id,self.client);self.assertEqual(r.subject,self.subject)
        self.assertEqual(self.vault.load_selected(2).revision,self.other);self.issuer.fetch.assert_not_called()
    def test_invalid_client_and_transient_preserve_prior(self):
        self.enqueue(400,{'error':'invalid_client'})
        self.assertEqual(self.renew(),'client_configuration_blocked_quarantined')
        self.assert_quarantined()
        self.assertEqual(self.renew(),'renewal_refused')
        self.issuer.fetch.assert_not_called()
        self.rearm()
        f=_SelectedRefreshCandidate(self.vault,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
        f.select(1,confirmed=True);self.enqueue(503,{'error':'temporary'})
        self.assertEqual(f.renew(1,expected_revision=self.revision,confirmed=True),'temporary_failure_quarantined')
        self.assert_quarantined()
    def test_wrong_signed_binding_and_malformed_rotation_preserve(self):
        for changes in ({'client_id':'oaiapp_wrong'},{'sub':'wrong'},{'aud':'https://wrong.invalid'},{'scope':'openid'}):
            f=_SelectedRefreshCandidate(self.vault,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
            f.select(1,confirmed=True);self.enqueue(200,self.data(**changes))
            self.assertEqual(f.renew(1,expected_revision=self.revision,confirmed=True),'unverified_replacement_quarantined')
            self.rearm()
        d=self.data();d['refresh_token']='old-refresh';self.enqueue(200,d)
        self.assertEqual(self.renew(),'unverified_replacement_quarantined')
    def test_cancel_switch_parallel_and_stale_revision(self):
        c=self.enqueue(200,self.data());old=c.getresponse;entered=threading.Event();release=threading.Event();results=[]
        def held():
            entered.set();release.wait(3);return old()
        c.getresponse=held
        th=threading.Thread(target=lambda:results.append(self.renew()));th.start()
        try:
            self.assertTrue(entered.wait(2));self.assertEqual(self.renew(),'renewal_refused')
            other=_SelectedRefreshCandidate(self.vault,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
            other.select(1,confirmed=True)
            self.assertEqual(other.renew(1,expected_revision=self.revision,confirmed=True),'renewal_storage_or_readiness_refused')
            self.flow.select(2,confirmed=True)
        finally:release.set();th.join(4)
        self.assertEqual(results,['stale_renewal_discarded']);self.issuer.fetch.assert_not_called()
        self.assert_quarantined()
        self.assertEqual(self.vault.load_selected(2).revision,self.other)
    def test_not_due_or_wrong_selection_and_explicit_consent(self):
        self.now-=1000
        self.assertEqual(self.renew(),'renewal_not_due_or_stale')
        self.assertEqual(self.flow.renew(1,expected_revision=self.revision,confirmed=False),'renewal_refused')
        self.flow.cancel();self.assertEqual(self.renew(),'renewal_refused');self.factory.assert_not_called()

    def test_transport_uncertain_no_retry_and_stale_revision_during_jwks(self):
        c=self.enqueue(200,self.data())
        def failed():raise OSError('dummy transport failure')
        c.connect=failed
        self.assertEqual(self.renew(),'transport_uncertain_quarantined')
        self.assertEqual(self.renew(),'renewal_refused');self.assertEqual(self.factory.call_count,1)
        self.rearm()
        f=_SelectedRefreshCandidate(self.vault,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
        f.select(1,confirmed=True);self.enqueue(200,self.data())
        entered=threading.Event();release=threading.Event();results=[];actual=self.issuer.fetch.return_value
        def hold():
            entered.set();release.wait(3);return actual
        self.issuer.fetch.side_effect=hold
        t=threading.Thread(target=lambda:results.append(f.renew(1,expected_revision=self.revision,confirmed=True)));t.start()
        try:
            self.assertTrue(entered.wait(2));new_rev=self.vault.sign_out_selected(1,self.assert_quarantined(),now=self.now)
        finally:release.set();t.join(4)
        self.assertEqual(results,['stale_renewal_discarded']);self.assertIsNone(self.vault.load_selected(1))
        self.assertEqual(self.vault.load_registration(1).revision,new_rev)

    def test_persistent_pre_dispatch_marker_and_failed_final_commit(self):
        c=self.enqueue(200,self.data());old=c.connect
        def checked():
            self.assert_quarantined()
            old()
        c.connect=checked
        old_fetch=self.issuer.fetch.return_value
        def fail_commit():
            self.store.fail=True
            return old_fetch
        self.issuer.fetch.side_effect=fail_commit
        self.assertEqual(self.renew(),'renewal_storage_or_readiness_refused')
        self.store.fail=False
        marker=self.assert_quarantined()
        reopened=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        other=_SelectedRefreshCandidate(reopened,confirmed=True,transport=self.transport,issuer=self.issuer,wall_clock=lambda:self.now)
        other.select(1,confirmed=True)
        self.assertEqual(other.renew(1,expected_revision=marker,confirmed=True),'renewal_not_due_or_stale')
        self.assertEqual(self.factory.call_count,1)

    def test_marker_failure_never_contacts_provider_and_wrong_slot_refused(self):
        with self.assertRaises(VaultError):self.vault.begin_renewal(2,self.revision,now=self.now)
        self.store.conflict=True
        self.assertEqual(self.renew(),'renewal_storage_or_readiness_refused')
        self.factory.assert_not_called()
        self.store.conflict=False
        reopened=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        self.assertEqual(reopened.load_selected(1).revision,self.revision)
        self.assertEqual(reopened.load_selected(2).revision,self.other)


    def test_crash_window_marker_reopens_without_dispatch_and_requires_fresh_reauth(self):
        # Simulate process exit after durable marker but before request.
        marker=self.vault.begin_renewal(1,self.revision,now=self.now)
        self.assertEqual(marker,self.assert_quarantined())
        self.factory.assert_not_called()
        reopened=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        future=VerifiedIdentity(1,self.client,ISSUER,self.subject,self.now+300,None,True)
        tokens=TokenBundle('dummy-fresh-id','dummy-fresh-access','dummy-fresh-refresh',self.now+100,self.now,SCOPES)
        with self.assertRaises(VaultError):reopened.reauthorize_selected(future,tokens,expected_revision=marker,authorization_started_at=self.now)
        self.rearm()
        self.assertIsNotNone(reopened.load_selected(1))
        self.assertFalse(reopened.load_registration(1).renewal_quarantined)
        self.factory.assert_not_called()


class NativeLeaseDesignTests(unittest.TestCase):
    def test_refresh_lease_uses_independent_store_mutex(self):
        from localfirst_windows_vault import _NativeStore
        store=_NativeStore(r'C:\Users\Dummy\Vault','profiles.bin');seen=[]
        @contextmanager
        def locked(own,name):
            seen.append((own,name))
            yield
        with patch.object(_NativeStore,'_locked',locked):
            with store.refresh_lease(2):
                self.assertIsNot(seen[0][0],store)
                self.assertIsNot(seen[0][0]._thread,store._thread)
                self.assertEqual(seen[0][1],'refresh-2.lock')
