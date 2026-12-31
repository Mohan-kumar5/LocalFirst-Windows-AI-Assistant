"""Actual authenticated read-only paired review of synthetic protected records."""
from contextlib import contextmanager
from pathlib import Path
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch,Mock
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from hover_account_record_review import (ProtectedAccountRecordReview,_ReviewSources,
    _RootBoundReadStore,_exact_paths,native_existing_account_review)
from hover_provider_store import ProtectedAPIProfiles
from localfirst_windows_vault import _NativeStore
from localfirst_siwc_usage import _ProtectedUsagePause
from localfirst_siwc_vault import VaultError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_manual_transport import callback
from test_siwc_refresh import LeaseFixture
from test_siwc_dispatch import UsageFixture
from test_hover_provider_store import LocalFileCAS,SyntheticProtector
import test_siwc_coordinator as coord


class ReadOnlyFixture:
    """Actual encrypted synthetic files; fail if code attempts mutation."""
    def __init__(self,store):self.store=store
    def read(self):return self.store.read()
    def compare_exchange(self,*args):raise AssertionError('Read-only review attempted write')
    def refresh_lease(self,slot):return self.store.refresh_lease(slot)
    def usage_lease(self):return self.store.usage_lease()


@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'Existing synthetic crypto unavailable')
class ExistingPairTests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        root=Path(self.f.temp.name)
        self.profile_store=LeaseFixture(root/'profiles.bin');self.f.vault._store=self.profile_store
        start=self.f.begin(3);self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.assertEqual(self.f.flow.finish(),'fixture_record_saved')
        self.usage_store=UsageFixture(root/'siwc-usage.bin')
        self.pause=_ProtectedUsagePause(self.f.enrollment.host(),self.usage_store,self.f.protect)
        self.pause.initialize_new_installation(confirmed=True);self.pause.begin()
        self.gemini_store=LocalFileCAS(root/'api-profiles.bin');self.gemini_protect=SyntheticProtector()
        self.api=ProtectedAPIProfiles(self.gemini_store,self.gemini_protect)
        self.api.save_selected('gemini',2,'gemini-helium','synthetic-gemini-key-two',expected_revision=0,authorized=True)
        self.now=int(time.time())
        self.s=_ReviewSources(ReadOnlyFixture(self.f.enrollment._store),ReadOnlyFixture(self.profile_store),
            ReadOnlyFixture(self.usage_store),ReadOnlyFixture(self.gemini_store),self.f.protect,self.gemini_protect)
        self.read_calls=0
        def reader():
            self.read_calls+=1;return self.s
        self.adapter=ProtectedAccountRecordReview(reader,fixture_only=True,clock=lambda:self.now)
        self.models=FakeModels();self.app=LocalFirst(root,models=self.models)
        self.server=LocalServer(0,self.app,account_record_review=self.adapter)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        self.assertEqual(self.models.calls,[])
    def call(self,data=None,path='/api/account-record-review',token=True,origin=True):
        h={'Content-Type':'application/json'}
        if token:h['X-LocalFirst-Token']=self.server.token
        if origin:h['Origin']=self.server.origin
        with build_opener(ProxyHandler({})).open(Request(self.server.origin+path,
            data=None if data is None else json.dumps(data).encode(),headers=h),timeout=5) as response:return json.load(response)
    def inspect(self):return self.call({'inspect':True})
    def raws(self):
        return tuple(x.read() for x in (self.f.enrollment._store,self.profile_store,self.usage_store,self.gemini_store))
    def test_pair_read_only_and_one_provider_hold_all_slots(self):
        before=self.raws();token_calls=self.f.token_factory.call_count
        readiness=self.call(path='/api/provider-connections')
        self.assertEqual(readiness['account_record_review'],{'fixture_only':True})
        self.assertEqual(self.read_calls,0);self.assertFalse(readiness['authorization_enabled'])
        result=self.inspect();self.assertEqual(result['state'],'available')
        self.assertEqual(result['provider_requests'],0)
        self.assertFalse(result['live_enabled'] or result['active'] or result['inference_verified'])
        gpt,gemini=result['providers']
        self.assertEqual(gpt['usage_state'],'pending')
        self.assertEqual(gpt['slots'][2],{'slot':3,'record_state':'local_record_saved','stored_plan_scope':True})
        self.assertEqual(gpt['slots'][0],{'slot':1,'record_state':'empty','stored_plan_scope':False})
        self.assertEqual(gemini['usage_state'],'unverified')
        self.assertEqual(gemini['slots'][1],{'slot':2,'record_state':'local_key_saved','stored_plan_scope':False})
        self.assertEqual(gemini['slots'][3]['record_state'],'no_local_key')
        self.assertEqual(self.raws(),before);self.assertEqual(self.f.token_factory.call_count,token_calls)
        self.assertEqual(self.pause.status().state,'pending')
        for secret in ('oaiapp_dummy_one','dummy-subject','synthetic-gemini-key-two','revision','identity','access_token','refresh_token','client_id'):
            self.assertNotIn(secret,json.dumps(result))
        self.now=self.f.vault.load_selected(3).tokens.access_expires_at+1
        self.assertEqual(self.inspect()['providers'][0]['slots'][2]['record_state'],'access_expired')
        self.assertEqual(self.inspect()['providers'][0]['usage_state'],'pending')
        self.assertEqual(self.raws(),before)
        print(json.dumps({'fixture_only':True,'actual_authenticated_read_only_pair':True,'openai_provider_usage':'pending',
            'gpt3_saved_then_expired_by_fixture_clock':True,'gemini2_stored_key_not_entitlement':True,
            'five_slots_each':True,'exact_ciphertext_unchanged':True,'provider_requests':0}))
    def test_absent_corrupt_wrong_host_or_busy_pair_never_reports_empty(self):
        before=self.raws()
        for path,raw in ((self.profile_store.path,before[1]),(self.usage_store.path,before[2]),(self.gemini_store.path,before[3])):
            path.unlink()
            try:self.assertEqual(self.inspect()['providers'],[]);self.assertFalse(path.exists())
            finally:path.write_bytes(raw)
            path.write_bytes(b'invalid')
            try:self.assertEqual(self.inspect()['state'],'unavailable')
            finally:path.write_bytes(raw)
        # A valid encrypted "ready" record bound to a different installation
        # must not replace this installation's pending provider-wide hold.
        from test_siwc_vault import OTHER_HOST
        other=UsageFixture(self.usage_store.path.parent/'other-host-usage.bin')
        _ProtectedUsagePause(OTHER_HOST,other,self.f.protect).initialize_new_installation(confirmed=True)
        self.usage_store.path.write_bytes(other.read())
        try:self.assertEqual(self.inspect()['state'],'unavailable')
        finally:self.usage_store.path.write_bytes(before[2])
        # The exact dedicated Gemini root cannot silently render a different
        # valid provider store as five empty Gemini records.
        self.api.save_selected('claude',1,'claude-sonnet-5-6','synthetic-claude-wrong-root',expected_revision=0,authorized=True)
        try:self.assertEqual(self.inspect()['state'],'unavailable')
        finally:self.gemini_store.path.write_bytes(before[3])
        with self.usage_store.usage_lease():self.assertEqual(self.inspect()['state'],'unavailable')
        with self.profile_store.refresh_lease(3):self.assertEqual(self.inspect()['state'],'unavailable')
        self.assertEqual(self.raws(),before)
    def test_changed_snapshot_refused_no_mutation(self):
        prior=self.raws();calls=[0];original=self.s.gemini.read
        def changed():
            calls[0]+=1
            if calls[0]==2:
                # Synthetic concurrent legitimate local edit by another fixture.
                self.api.save_selected('gemini',4,'gemini-helium','synthetic-gemini-key-four',expected_revision=0,authorized=True)
            return original()
        with patch.object(self.s.gemini,'read',side_effect=changed):
            self.assertEqual(self.inspect()['state'],'unavailable')
        self.assertEqual(self.raws()[:3],prior[:3])
        self.assertEqual(self.inspect()['providers'][1]['slots'][3]['record_state'],'local_key_saved')
    def test_auth_root_injection_stop_and_default_no_review(self):
        for token,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as ex:self.call({'inspect':True},token=token,origin=origin)
            self.assertEqual(ex.exception.code,403)
        self.assertEqual(self.call({'inspect':True,'root':'dummy'})['state'],'unavailable');self.assertEqual(self.read_calls,0)
        self.assertEqual(self.call({'inspect':False})['state'],'unavailable')
        for path in ('/api/chat','/api/chat-stream','/api/siwc-account-ui','/api/siwc-enrollment-status','/api/native-composer-launch','/api/agent-preferences'):
            with self.assertRaises(HTTPError) as ex:self.call({},path=path)
            self.assertEqual(ex.exception.code,403)
        self.call({},path='/api/stop');self.assertEqual(self.inspect()['state'],'unavailable')
        self.assertEqual(self.read_calls,0)
        self.call({},path='/api/resume');self.assertEqual(self.inspect()['state'],'available')
        self.server.account_record_review=None
        with self.assertRaises(HTTPError) as ex:self.inspect()
        self.assertEqual(ex.exception.code,404)


class NativeRootDesignTests(unittest.TestCase):
    G=r'C:\Fixture\hover-siwc-isolated-demo\protected-account-store'
    M=r'C:\Fixture\hover-siwc-isolated-gemini-demo\protected-gemini-store'
    def test_exact_path_ambiguity_refused_and_native_gate_closed(self):
        self.assertEqual(_exact_paths(self.G,self.M)[0].name,'protected-account-store')
        for g,m in ((self.G,self.G),(self.M,self.G),(r'\\server\share\hover-siwc-isolated-demo\protected-account-store',self.M),
                    (r'C:\Fixture\..\hover-siwc-isolated-demo\protected-account-store',self.M),
                    (r'C:\Fixture\hover-siwc-isolated-demo.\protected-account-store',self.M),
                    (r'C:\Fixture\hover-siwc-isolated-demo\protected-account-store:stream',self.M),
                    (self.G,r'C:\Fixture\wrong\protected-gemini-store')):
            with self.subTest(g=g,m=m),self.assertRaises(VaultError):_exact_paths(g,m)
        with self.assertRaises(VaultError):native_existing_account_review(self.G,self.M)
    def test_operator_candidate_needs_exact_paths_and_separate_explicit_confirmation(self):
        from hover_siwc_operator import main
        import sys
        root=Path('/synthetic/hover-siwc-isolated-review');base=['--root',str(root),'--manifest-sha256','a'*64]
        args=['--review-existing-pair',*base,'--existing-gpt-store',self.G,'--existing-gemini-store',self.M]
        with patch('hover_siwc_operator.sys.platform','win32'),patch('hover_siwc_operator.sys.stdin.isatty',return_value=True),patch.object(sys,'path',list(sys.path)),patch('hover_siwc_operator.verify_release',return_value=root) as verify,patch('hover_siwc_operator._review_existing_pair',return_value=0) as review:
            self.assertEqual(main(['--review-existing-pair',*base]),2);review.assert_not_called();verify.assert_not_called()
            self.assertEqual(main(['--review-status',*base,'--existing-gpt-store',self.G]),2);review.assert_not_called()
            with patch('builtins.input',return_value='NO'):
                self.assertEqual(main(args),2);review.assert_not_called()
            with patch('builtins.input',return_value='REVIEW EXISTING CHATGPT AND GEMINI RECORDS'):
                self.assertEqual(main(args),0);review.assert_called_once_with(root,self.G,self.M)

    def test_bound_existing_reads_and_leases_never_create_and_changed_root_refused(self):
        seen=[];identity=[(11,22,33)];api=Mock();root=object();handle=object()
        @contextmanager
        def locked(own,name='storage.lock',*,existing_only=False):
            seen.append((name,existing_only));yield api,root
        @contextmanager
        def open_file(path,**kwargs):
            self.assertFalse(kwargs.get('create',False));yield handle
        api.open.side_effect=open_file
        api.info.side_effect=lambda h,**kw:(identity[0],8,0,0,1)
        with patch.object(_NativeStore,'_locked',locked),patch.object(_NativeStore,'_read',return_value=b'dummy'):
            p=_RootBoundReadStore(self.G,'profiles.bin')
            self.assertEqual(p.read(),b'dummy')
            with p.refresh_lease(3):pass
            u=_RootBoundReadStore(self.G,'siwc-usage.bin',root_identity=p._pinned_root)
            with u.usage_lease():pass
            self.assertTrue(all(existing for _,existing in seen))
            self.assertIn(('refresh-3.lock',True),seen);self.assertIn(('siwc-usage.lock',True),seen)
            with self.assertRaises(VaultError):p.compare_exchange(None,b'x')
            identity[0]=(11,22,44)
            with self.assertRaises(VaultError):p.read()
        with patch.object(_NativeStore,'_locked',locked),patch.object(_NativeStore,'_read',return_value=None):
            q=_RootBoundReadStore(self.G,'profiles.bin')
            with self.assertRaises(VaultError):q.read()


if __name__=='__main__':unittest.main()
