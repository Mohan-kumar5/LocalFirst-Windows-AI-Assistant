"""Selected sign-out candidate: protected dummy store and injected HTTPS only."""
import tempfile,time,threading,unittest
from pathlib import Path
from urllib.parse import parse_qs
from unittest.mock import Mock
from localfirst_siwc import SCOPES,TOKEN_ENDPOINT
from localfirst_siwc_identity import ISSUER,VerifiedIdentity
from localfirst_siwc_vault import _ProtectedSlotRecords,TokenBundle,VaultError
from localfirst_siwc_https import ExactHTTPSExchangeTransport,REVOCATION_ENDPOINT
from localfirst_siwc_exchange import ExchangeRequest,ExchangeError,ExchangeResponse
from localfirst_siwc_signout import _SelectedSignoutCandidate
from test_siwc_manual_transport import FakeConnection,FakeResponse
from test_siwc_refresh import LeaseFixture
import test_siwc_vault as storage

@unittest.skipUnless(storage.HAVE_CRYPTO,'fixture crypto unavailable')
class SignoutTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=LeaseFixture(Path(self.temp.name)/'profiles.bin');self.protector=storage._FixtureProtector()
        self.vault=_ProtectedSlotRecords(storage.HOST,self.protector,self.store);self.now=int(time.time())
        self.identity=VerifiedIdentity(1,'oaiapp_dummy_signout',ISSUER,'dummy-sub',self.now+600,None,True)
        self.rev=self.vault.save(self.identity,TokenBundle('dummy-id','dummy-access','dummy-refresh',self.now+100,self.now-10,SCOPES))
        self.other=self.vault.save(VerifiedIdentity(2,'oaiapp_other',ISSUER,'other',self.now+600,None,True),
            TokenBundle('other-id','other-access','other-refresh',self.now+100,self.now-10,SCOPES))
        self.queue=[];self.factory=Mock(side_effect=lambda *a,**k:self.queue.pop(0))
        self.transport=ExactHTTPSExchangeTransport(_connection_factory=self.factory)
        self.flow=_SelectedSignoutCandidate(self.vault,confirmed=True,transport=self.transport,wall_clock=lambda:self.now)
        self.flow.select(1,confirmed=True)
    def response(self,status=200,body=b'',headers=()):
        c=FakeConnection(FakeResponse(status,body,headers));self.queue.append(c);return c
    def out(self):return self.flow.sign_out(1,expected_revision=self.rev,confirmed=True)
    def marker(self):
        r=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        self.assertIsNone(r.load_selected(1))
        b=r.load_registration(1);self.assertTrue(b.revocation_pending)
        self.assertTrue(r.status(self.now)[0].revocation_pending)
        from localfirst_siwc_refresh import VerifiedAccessRenewal
        impossible=VerifiedAccessRenewal(1,self.identity.client_id,self.identity.subject,TokenBundle('dummy-id','new-access','new-refresh',self.now+200,self.now,SCOPES))
        with self.assertRaises(VaultError):r.rotate_verified(impossible,expected_revision=b.revision)
        self.assertEqual(r.load_selected(2).revision,self.other)
        return b.revision
    def local_out(self):
        self.assertIsNone(self.vault.load_selected(1));b=self.vault.load_registration(1)
        self.assertFalse(b.revocation_pending);self.assertFalse(b.signed_in);self.assertEqual(b.client_id,self.identity.client_id)
        self.assertEqual(self.vault.load_selected(2).revision,self.other)
    def test_exact_form_and_empty_200(self):
        c=self.response();old=c.connect
        def checked():self.marker();old()
        c.connect=checked
        self.assertEqual(self.out(),'local_and_remote_signed_out');self.local_out()
        self.assertEqual(c.calls[0][0],('POST','/api/accounts/oauth/revoke'))
        self.assertEqual(parse_qs(c.calls[0][1]['body'].decode()),{'token':['dummy-refresh'],'token_type_hint':['refresh_token'],'client_id':[self.identity.client_id]})
        self.assertTrue(c.closed);self.assertNotIn('Authorization',c.calls[0][1]['headers'])
        self.assertEqual(self.out(),'signout_storage_or_readiness_refused');self.assertEqual(self.factory.call_count,1)
    def test_false_success_and_transport_failure_local_only(self):
        for status,body in ((200,b'{"success":true}'),(204,b''),(302,b''),(503,b'')):
            c=self.response(status,body);self.assertEqual(self.out(),'local_signed_out_remote_unconfirmed');self.local_out()
            self.now+=2;binding=self.vault.load_registration(1)
            self.rev=self.vault.reauthorize_selected(self.identity,TokenBundle('dummy-id','dummy-access','dummy-refresh',self.now+100,self.now,SCOPES),expected_revision=binding.revision,authorization_started_at=self.now)
        c=self.response()
        def fail():raise OSError('dummy')
        c.connect=fail;self.assertEqual(self.out(),'local_signed_out_remote_unconfirmed');self.local_out()
    def test_no_consent_wrong_slot_and_bad_scope(self):
        self.assertEqual(self.flow.sign_out(1,expected_revision=self.rev,confirmed=False),'signout_refused')
        self.assertEqual(self.flow.sign_out(2,expected_revision=self.other,confirmed=True),'signout_refused')
        self.assertEqual(self.flow.sign_out(1,expected_revision=self.other,confirmed=True),'signout_storage_or_readiness_refused')
        self.factory.assert_not_called();self.assertEqual(self.vault.load_selected(1).revision,self.rev)
        # Identity-only registration without refresh is local-only signout.
        i=VerifiedIdentity(3,'oaiapp_identity_only',ISSUER,'identity-only',self.now+600,None,False)
        rev=self.vault.save(i,TokenBundle('id','access',None,self.now+100,self.now-10,'openid'))
        self.flow.select(3,confirmed=True)
        self.assertEqual(self.flow.sign_out(3,expected_revision=rev,confirmed=True),'local_signed_out_no_renewable_token')
        self.assertIsNone(self.vault.load_selected(3));self.factory.assert_not_called()
        bad=VerifiedIdentity(4,'oaiapp_bad_scope',ISSUER,'bad',self.now+600,None,False)
        bad_rev=self.vault.save(bad,TokenBundle('id','access','unexpected-refresh',self.now+100,self.now-10,'openid'))
        self.flow.select(4,confirmed=True)
        self.assertEqual(self.flow.sign_out(4,expected_revision=bad_rev,confirmed=True),'signout_storage_or_readiness_refused')
        self.factory.assert_not_called()

    def test_concurrent_lease_and_new_revision_survives_late_reply(self):
        c=self.response();old=c.getresponse;entered=threading.Event();release=threading.Event();results=[]
        def hold():entered.set();release.wait(3);return old()
        c.getresponse=hold;worker=threading.Thread(target=lambda:results.append(self.out()));worker.start()
        try:
            self.assertTrue(entered.wait(2));marker=self.marker()
            second=_SelectedSignoutCandidate(self.vault,confirmed=True,transport=self.transport,wall_clock=lambda:self.now)
            second.select(1,confirmed=True);self.assertEqual(second.sign_out(1,expected_revision=marker,confirmed=True),'signout_storage_or_readiness_refused')
            self.now+=2;new=self.vault.reauthorize_selected(self.identity,TokenBundle('fresh-id','fresh-access','fresh-refresh',self.now+100,self.now,SCOPES),expected_revision=marker,authorization_started_at=self.now)
            self.flow.select(2,confirmed=True)
        finally:release.set();worker.join(4)
        self.assertEqual(results,['stale_signout_result_discarded'])
        self.assertEqual(self.vault.load_selected(1).revision,new);self.assertEqual(self.vault.load_selected(2).revision,self.other)
        self.assertEqual(self.factory.call_count,1)
    def test_final_commit_failure_marker_reopens_and_retry_explicit(self):
        c=self.response();old=c.getresponse
        def fail_commit():self.store.fail=True;return old()
        c.getresponse=fail_commit
        self.assertEqual(self.out(),'local_signout_unconfirmed_recovery_required')
        self.store.fail=False;marker=self.marker()
        reopened=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        f=_SelectedSignoutCandidate(reopened,confirmed=True,transport=self.transport,wall_clock=lambda:self.now)
        f.select(1,confirmed=True);self.response()
        self.assertEqual(f.sign_out(1,expected_revision=marker,confirmed=True),'local_and_remote_signed_out')
        self.assertIsNone(reopened.load_selected(1));self.assertFalse(reopened.load_registration(1).revocation_pending)
    def test_marker_failure_no_network_and_renewal_marker_cannot_rotate(self):
        self.store.conflict=True;self.assertEqual(self.out(),'signout_storage_or_readiness_refused')
        self.factory.assert_not_called();self.store.conflict=False
        self.assertEqual(self.vault.load_selected(1).revision,self.rev)
        marker=self.vault.begin_renewal(1,self.rev,now=self.now)
        self.response();self.assertEqual(self.flow.sign_out(1,expected_revision=marker,confirmed=True),'local_and_remote_signed_out')
        self.local_out()

class RevocationFormTests(unittest.TestCase):
    def test_wrong_form_or_url_refused_before_connection(self):
        factory=Mock();t=ExactHTTPSExchangeTransport(_connection_factory=factory)
        def request(url,body):return ExchangeRequest(url,'POST','application/x-www-form-urlencoded',body)
        valid=b'token=dummy&token_type_hint=refresh_token&client_id=oaiapp_dummy'
        for url,body in [('https://evil.invalid/revoke',valid),(TOKEN_ENDPOINT,valid),(REVOCATION_ENDPOINT,valid+b'&resource=x'),
                         (REVOCATION_ENDPOINT,valid.replace(b'refresh_token',b'access_token')),
                         (REVOCATION_ENDPOINT,valid+b'&client_id=oaiapp_other')]:
            with self.assertRaises(ExchangeError):t.send(request(url,body))
        factory.assert_not_called()
