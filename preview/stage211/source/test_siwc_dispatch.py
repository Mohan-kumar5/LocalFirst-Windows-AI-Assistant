"""Actual fixed injected HTTPS transport + selected protected synthetic store."""
import json,tempfile,time,threading,unittest
from contextlib import contextmanager
from localfirst_siwc_usage import _ProtectedUsagePause
from pathlib import Path
from unittest.mock import Mock,patch
from localfirst_siwc_dispatch import _SelectedDispatchCandidate,_InjectedResponsesHTTPS,DispatchError,_Request
from localfirst_siwc import SCOPES,RESOURCE
from localfirst_siwc_issuer import ExactIssuerMetadataTransport
import test_siwc_identity as signed
from test_siwc_issuer import discovery,response
from localfirst_siwc_identity import ISSUER,VerifiedIdentity
from localfirst_siwc_vault import _ProtectedSlotRecords,TokenBundle,VaultError
from test_siwc_manual_transport import FakeConnection,FakeResponse
from test_siwc_refresh import LeaseFixture
import test_siwc_vault as storage

def encoded(*items):
    return ''.join('data: '+json.dumps(x)+'\n\n' for x in items).encode()
DONE={'type':'response.completed','response':{'status':'completed'}}
DELTA={'type':'response.output_text.delta','delta':'Synthetic answer'}
LIMIT={'type':'response.failed','response':{'error':{'code':'subscription_sharing_usage_limit_exceeded'}}}

class UsageFixture(storage._FixtureFile):
    def __init__(self,path):
        super().__init__(path);self.provider_lock=threading.Lock()
    @contextmanager
    def usage_lease(self):
        if not self.provider_lock.acquire(False):raise VaultError('provider busy')
        try:yield
        finally:self.provider_lock.release()

@unittest.skipUnless(storage.HAVE_CRYPTO and signed.HAVE_JOSE,'fixture crypto unavailable')
class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.now=int(time.time())
        self.store=LeaseFixture(Path(self.tmp.name)/'profiles.bin');self.protector=storage._FixtureProtector()
        self.vault=_ProtectedSlotRecords(storage.HOST,self.protector,self.store)
        self.usage_store=UsageFixture(Path(self.tmp.name)/'usage.bin');self.pause=_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector)
        self.pause.initialize_new_installation(confirmed=True)
        signed.SyntheticIdentityTests.setUpClass();self.signer=signed.SyntheticIdentityTests()
        self.pin=patch('localfirst_siwc_identity.version',side_effect=lambda n:{'PyJWT':'2.15.1','cryptography':'51.0.1'}[n])
        self.pin.start();self.addCleanup(self.pin.stop)
        # Fixed injected HTTPS factory with exact path-dependent metadata.
        def connection(*a,**k):
            c=FakeConnection(response(discovery()))
            old=c.request
            def request(method,path,*a,**k):
                if path.endswith('jwks.json'):c.response=response(json.dumps({'keys':[self.signer.jwk]}).encode())
                return old(method,path,*a,**k)
            c.request=request
            return c
        self.issuer=ExactIssuerMetadataTransport(_connection_factory=connection)
        self.ids=[];self.revs=[];self.access=[]
        for slot in (1,2):
            i=VerifiedIdentity(slot,'oaiapp_dummy'+str(slot),ISSUER,'subject'+str(slot),self.now+500,None,True)
            claims=dict(iss=ISSUER,aud=RESOURCE,sub=i.subject,client_id=i.client_id,scope=SCOPES,
                iat=self.now-10,exp=self.now+90,nbf=self.now-10,jti='dummy-jti')
            claims['https://api.openai.com/auth']={'per_user_salt':'opaque','encrypted_auth_metadata':'opaque'}
            self.access.append(self.signer.token(claims))
            self.ids.append(i);self.revs.append(self.vault.save(i,TokenBundle('id'+str(slot),self.access[-1],'refresh'+str(slot),self.now+90,self.now-10,SCOPES)))
        self.queue=[];self.factory=Mock(side_effect=lambda *a,**k:self.queue.pop(0))
        self.transport=_InjectedResponsesHTTPS(connection_factory=self.factory)
        self.flow=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=self.pause,issuer=self.issuer,wall_clock=lambda:self.now)
        self.select(1)
    def select(self,slot):
        self.flow.select(slot,self.ids[slot-1].client_id,self.revs[slot-1],confirmed=True)
    def packet(self,body,status=200,ct='application/json'):
        c=FakeConnection(FakeResponse(status,body,[('Content-Type',ct)]));self.queue.append(c);return c
    def catalog(self,slug='dummy-model'):
        c=self.packet(json.dumps({'models':[{'slug':slug,'visibility':'list'},{'slug':'hidden','visibility':'hidden'}]}).encode())
        self.assertEqual(self.flow.catalog(confirmed=True),('catalog_fixture',(slug,)))
        return c
    def ticket(self,slug='dummy-model'):
        return self.flow.prepare(slug,'Synthetic request',confirmed=True,plan_permission_confirmed=True)
    def test_exact_selected_catalog_and_single_inference(self):
        cat=self.catalog();ticket=self.ticket();res=self.packet(encoded(DELTA,DONE),ct='text/event-stream')
        self.assertEqual(self.flow.dispatch(ticket,confirmed=True),('completed_fixture','Synthetic answer'))
        self.assertEqual(cat.calls[0][0],('GET','/v1/models'))
        self.assertEqual(res.calls[0][0],('POST','/v1/responses'))
        self.assertEqual(res.calls[0][1]['headers']['Authorization'],'Bearer '+self.access[0])
        self.assertEqual(json.loads(res.calls[0][1]['body']),{'model':'dummy-model','input':[{'role':'user','content':'Synthetic request'}],'store':False,'stream':True})
        self.assertNotIn('access1',repr(ticket));self.assertEqual(self.flow.dispatch(ticket,confirmed=True),('dispatch_refused',None))
        self.assertEqual(self.factory.call_count,2)
    def test_no_plan_no_model_wrong_selection_quarantine(self):
        self.catalog()
        for kwargs in ({'confirmed':False,'plan_permission_confirmed':True},{'confirmed':True,'plan_permission_confirmed':False}):
            with self.assertRaises(DispatchError):self.flow.prepare('dummy-model','dummy',**kwargs)
        with self.assertRaises(DispatchError):self.ticket('hidden')
        t=self.ticket()
        self.vault.begin_renewal(1,self.revs[0],now=self.now)
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('dispatch_refused',None));self.assertEqual(self.factory.call_count,1)
        self.select(2);c=self.catalog('other-model');self.assertEqual(c.calls[0][1]['headers']['Authorization'],'Bearer '+self.access[1])
    def test_switch_invalidates_ticket_and_catalog(self):
        self.catalog();t=self.ticket();self.select(2)
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('dispatch_refused',None))
        with self.assertRaises(DispatchError):self.ticket()
        self.catalog('other-model');self.assertEqual(self.factory.call_count,2)
    def test_rate_limit_no_slot_fallback(self):
        self.catalog();t=self.ticket()
        self.packet(encoded(LIMIT),ct='text/event-stream')
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('paused_limit',None))
        self.select(2);self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.assertEqual(self.factory.call_count,2)
    def test_no_terminal_no_text_and_signout_late_discard(self):
        self.catalog();t=self.ticket();self.packet(encoded(DELTA),ct='text/event-stream')
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('provider_incomplete',''))
        marker=self.pause.status();self.assertEqual(marker.state,'uncertain')
        self.pause.reset_after_verified_recovery(marker.revision,confirmed=True,provider_usage_reviewed=True,recovery_confirmed=True)
        self.flow=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=self.pause,issuer=self.issuer,wall_clock=lambda:self.now)
        self.select(1);self.catalog()
        t=self.ticket();c=self.packet(encoded(DELTA,DONE),ct='text/event-stream')
        old=c.getresponse;entered=threading.Event();release=threading.Event();result=[]
        def held():
            entered.set();release.wait(3);return old()
        c.getresponse=held
        worker=threading.Thread(target=lambda:result.append(self.flow.dispatch(t,confirmed=True)));worker.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(VaultError):
                with self.vault.refresh_lease(1):pass
            # A legacy direct caller that bypasses lease invalidates revision.
            self.vault.sign_out_selected(1,self.revs[0],now=self.now)
            self.flow.cancel()
        finally:release.set();worker.join(4)
        self.assertEqual(result,[('stale_or_cancelled',None)])
        self.assertIsNone(self.vault.load_selected(1))
        self.assertEqual(self.vault.load_selected(2).revision,self.revs[1])
    def test_exact_preflight_reloads_after_connection_and_refuses_stale(self):
        self.catalog();t=self.ticket();c=self.packet(encoded(DELTA,DONE),ct='text/event-stream')
        old=c.connect
        def changed():
            self.vault.sign_out_selected(1,self.revs[0],now=self.now)
            old()
        c.connect=changed
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('dispatch_refused',None))
        self.assertEqual(c.calls,[]);self.assertEqual(self.vault.load_selected(2).revision,self.revs[1])
    def test_transport_wrong_path_and_body_refused_before_factory(self):
        with self.assertRaises(DispatchError):self.transport.send(_Request('/other','dummy'),lambda:True)
        with self.assertRaises(DispatchError):self.transport.send(_Request('/v1/responses','dummy',b'{"store":true}'),lambda:True)
        self.factory.assert_not_called()

    def test_stored_plan_scope_and_expired_access_refused(self):
        identity=VerifiedIdentity(3,'oaiapp_identity_only',ISSUER,'identity-only',self.now+500,None,False)
        rev=self.vault.save(identity,TokenBundle('id','access',None,self.now+100,self.now,'openid'))
        self.flow.select(3,identity.client_id,rev,confirmed=True)
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.select(1);self.now+=100
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.factory.assert_not_called()
    def test_http_limit_and_redirect_no_retry(self):
        self.packet(b'{}',429)
        self.assertEqual(self.flow.catalog(confirmed=True),('paused_limit',None))
        self.select(2);self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.assertEqual(self.factory.call_count,1)

    def test_durable_limit_survives_reopen_and_legitimate_recovery_only(self):
        self.catalog();t=self.ticket();self.packet(encoded(LIMIT),ct='text/event-stream')
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('paused_limit',None))
        reopened=_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector)
        state=reopened.status();self.assertEqual(state.state,'limit')
        other=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=reopened,issuer=self.issuer,wall_clock=lambda:self.now)
        other.select(2,self.ids[1].client_id,self.revs[1],confirmed=True)
        self.assertEqual(other.catalog(confirmed=True),('usage_paused',None))
        self.assertEqual(self.factory.call_count,2)
        with self.assertRaises(VaultError):reopened.initialize_new_installation(confirmed=True)
        for flags in ({'confirmed':True,'provider_usage_reviewed':False,'recovery_confirmed':True},
                      {'confirmed':True,'provider_usage_reviewed':True,'recovery_confirmed':False}):
            with self.assertRaises(VaultError):reopened.reset_after_verified_recovery(state.revision,**flags)
        with self.assertRaises(VaultError):reopened.reset_after_verified_recovery('stale',confirmed=True,provider_usage_reviewed=True,recovery_confirmed=True)
        reopened.reset_after_verified_recovery(state.revision,confirmed=True,provider_usage_reviewed=True,recovery_confirmed=True)
        self.packet(json.dumps({'models':[{'slug':'other-model','visibility':'list'}]}).encode())
        self.assertEqual(other.catalog(confirmed=True),('catalog_fixture',('other-model',)))
        self.assertEqual(self.factory.call_count,3)
    def test_pending_marker_crash_and_concurrent_other_slot_refusal(self):
        self.catalog();t=self.ticket();c=self.packet(encoded(DELTA,DONE),ct='text/event-stream')
        old=c.getresponse;entered=threading.Event();release=threading.Event();results=[]
        def hold():
            entered.set();release.wait(3);return old()
        c.getresponse=hold
        worker=threading.Thread(target=lambda:results.append(self.flow.dispatch(t,confirmed=True)));worker.start()
        try:
            self.assertTrue(entered.wait(2))
            reopened=_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector)
            self.assertEqual(reopened.status().state,'pending')
            other=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=reopened,issuer=self.issuer,wall_clock=lambda:self.now)
            other.select(2,self.ids[1].client_id,self.revs[1],confirmed=True)
            self.assertEqual(other.catalog(confirmed=True),('dispatch_refused',None))
            self.flow.cancel()
        finally:release.set();worker.join(4)
        self.assertEqual(results,[('stale_or_cancelled',None)])
        self.assertEqual(reopened.status().state,'pending')
        self.assertEqual(other.catalog(confirmed=True),('usage_paused',None))
        self.assertEqual(self.factory.call_count,2)
    def test_marker_write_failure_no_provider_and_unavailable_persists(self):
        self.usage_store.conflict=True
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None));self.factory.assert_not_called()
        self.usage_store.conflict=False
        reopened=_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector)
        self.assertEqual(reopened.status().state,'ready')
        second=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=reopened,issuer=self.issuer,wall_clock=lambda:self.now)
        second.select(1,self.ids[0].client_id,self.revs[0],confirmed=True)
        self.packet(b'{}',503)
        self.assertEqual(second.catalog(confirmed=True),('paused_unavailable',None))
        self.assertEqual(_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector).status().state,'unavailable')
    def test_missing_or_tampered_usage_state_blocks_dispatch(self):
        missing=_ProtectedUsagePause(storage.HOST,UsageFixture(Path(self.tmp.name)/'missing.bin'),self.protector)
        f=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=missing,issuer=self.issuer,wall_clock=lambda:self.now)
        f.select(1,self.ids[0].client_id,self.revs[0],confirmed=True)
        self.assertEqual(f.catalog(confirmed=True),('usage_paused',None))
        self.usage_store.path.write_bytes(b'tampered')
        self.assertEqual(self.flow.catalog(confirmed=True),('usage_paused',None))
        self.factory.assert_not_called()

    def test_final_usage_commit_failure_pending_prevents_restart(self):
        self.catalog();t=self.ticket();c=self.packet(encoded(DELTA,DONE),ct='text/event-stream')
        old=c.getresponse
        def failed_commit():
            self.usage_store.fail=True
            return old()
        c.getresponse=failed_commit
        self.assertEqual(self.flow.dispatch(t,confirmed=True),('dispatch_refused',None))
        self.usage_store.fail=False
        reopen=_ProtectedUsagePause(storage.HOST,self.usage_store,self.protector)
        self.assertEqual(reopen.status().state,'pending')
        second=_SelectedDispatchCandidate(self.vault,confirmed=True,transport=self.transport,usage_pause=reopen,issuer=self.issuer,wall_clock=lambda:self.now)
        second.select(2,self.ids[1].client_id,self.revs[1],confirmed=True)
        self.assertEqual(second.catalog(confirmed=True),('usage_paused',None))
        self.assertEqual(self.factory.call_count,2)

    def test_legacy_unsigned_access_never_dispatched(self):
        i=self.ids[0]
        rev=self.vault.save(i,TokenBundle('id','unsigned-dummy-access','refresh',self.now+90,self.now-10,SCOPES),expected_revision=self.revs[0])
        self.flow.select(1,i.client_id,rev,confirmed=True)
        self.assertEqual(self.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.factory.assert_not_called()
        self.assertEqual(self.pause.status().state,'ready')

class UsageLeaseDesignTests(unittest.TestCase):
    def test_native_usage_lease_uses_independent_mutex_and_fixed_name(self):
        from localfirst_windows_vault import _NativeStore
        from unittest.mock import patch
        store=_NativeStore(r'C:\Users\Dummy\Vault','siwc-usage.bin');seen=[]
        @contextmanager
        def locked(own,name):
            seen.append((own,name));yield
        with patch.object(_NativeStore,'_locked',locked):
            with store.usage_lease():
                self.assertIsNot(seen[0][0],store)
                self.assertIsNot(seen[0][0]._thread,store._thread)
                self.assertEqual(seen[0][1],'siwc-usage.lock')

