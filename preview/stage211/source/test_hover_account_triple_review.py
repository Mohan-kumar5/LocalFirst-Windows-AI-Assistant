"""Authenticated actual local triple review, synthetic protected records only.

Native candidate handle APIs are injected; never open Windows/real roots.
"""
import json,tempfile,threading,time,unittest,sys
from types import SimpleNamespace
from contextlib import contextmanager
from pathlib import Path,PureWindowsPath
from unittest.mock import patch
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from hover_account_record_review import (ProtectedAccountRecordReview,_TripleReviewSources,
    _exact_triple_paths,_RootBoundReadStore,native_existing_triple_account_review,TRIPLE_PROVIDERS)
from localfirst_windows_vault import _NativeStore
from localfirst_dpapi_fixture import _DPAPICandidate
from localfirst_siwc_usage import _ProtectedUsagePause
from localfirst_siwc_vault import VaultError,_encode
from hover_provider_store import ProtectedAPIProfiles,CONTEXT
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO,OTHER_HOST
from test_siwc_refresh import LeaseFixture
from test_siwc_dispatch import UsageFixture
from test_siwc_manual_transport import callback
from test_hover_provider_store import LocalFileCAS,SyntheticProtector
import test_siwc_coordinator as coord

G=r"C:\Fixture\hover-siwc-isolated-demo\protected-account-store"
M=r"C:\Fixture\hover-siwc-isolated-gemini-demo\protected-gemini-store"
C=r"C:\Fixture\hover-siwc-isolated-claude-demo\protected-claude-store"

class Group:
    def __init__(self,role,trace):
        self.role=role;self.trace=trace;self.lock=threading.Lock()

class ReadSetFixture:
    """Synthetic role-exclusive lock; bounded read callback valid in lease."""
    def __init__(self,store,group):
        self.store=store;self.group=group
    def read(self):return self.store.read()
    def compare_exchange(self,*args):raise AssertionError("Review must not write")
    @contextmanager
    def read_set_lease(self,*others):
        members=(self,*others);g=self.group
        if any(m.group is not g for m in members) or not g.lock.acquire(False):
            raise VaultError("Synthetic root busy or mismatched")
        g.trace.append(("enter",g.role))
        active=True
        def read():
            if not active:raise VaultError("Expired synthetic read lease")
            return tuple(m.read() for m in members)
        try:yield read
        finally:active=False;g.trace.append(("exit",g.role));g.lock.release()
    @contextmanager
    def refresh_lease(self,slot):
        with self.store.refresh_lease(slot):
            self.group.trace.append(("enter","refresh-"+str(slot)))
            try:yield
            finally:self.group.trace.append(("exit","refresh-"+str(slot)))
    @contextmanager
    def usage_lease(self):
        with self.store.usage_lease():
            self.group.trace.append(("enter","usage"))
            try:yield
            finally:self.group.trace.append(("exit","usage"))

@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,"Existing synthetic crypto unavailable")
class ExistingTripleTests(unittest.TestCase):
    def setUp(self):
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        root=Path(self.f.temp.name)
        self.profile_store=LeaseFixture(root/"profiles.bin");self.f.vault._store=self.profile_store
        start=self.f.begin(3);self.f.prepare(start);callback(start,client="oaiapp_dummy_one")
        self.assertEqual(self.f.flow.finish(),"fixture_record_saved")
        self.usage_store=UsageFixture(root/"siwc-usage.bin")
        self.pause=_ProtectedUsagePause(self.f.enrollment.host(),self.usage_store,self.f.protect)
        self.pause.initialize_new_installation(confirmed=True);self.pause.begin()
        (root/"gemini-dummy").mkdir();(root/"claude-dummy").mkdir()
        self.gemini_store=LocalFileCAS(root/"gemini-dummy"/"api-profiles.bin")
        self.claude_store=LocalFileCAS(root/"claude-dummy"/"api-profiles.bin")
        self.gemini_protect=SyntheticProtector();self.claude_protect=SyntheticProtector()
        self.gemini=ProtectedAPIProfiles(self.gemini_store,self.gemini_protect)
        self.claude=ProtectedAPIProfiles(self.claude_store,self.claude_protect)
        self.gemini.save_selected("gemini",1,"gemini-helium","synthetic-gemini-key-one",expected_revision=0,authorized=True)
        for slot in (2,4,5):
            self.claude.save_selected("claude",slot,"claude-sonnet-5-6","synthetic-claude-key-"+str(slot),expected_revision=0,authorized=True)
        m=self.claude.metadata("claude",5);self.claude.sign_out_selected("claude",5,expected_revision=m.revision,authorized=True)
        self.trace=[];g=Group("gpt",self.trace);m=Group("gemini",self.trace);c=Group("claude",self.trace)
        self.s=_TripleReviewSources(ReadSetFixture(self.f.enrollment._store,g),ReadSetFixture(self.profile_store,g),
           ReadSetFixture(self.usage_store,g),ReadSetFixture(self.gemini_store,m),ReadSetFixture(self.claude_store,c),
           self.f.protect,self.gemini_protect,self.claude_protect)
        self.now=int(time.time());self.reader_calls=0
        def reader():self.reader_calls+=1;return self.s
        self.adapter=ProtectedAccountRecordReview(reader,fixture_only=True,providers=TRIPLE_PROVIDERS,clock=lambda:self.now)
        self.models=FakeModels();workspace=root/"review-workspace";workspace.mkdir()
        self.app=LocalFirst(workspace,models=self.models)
        self.server=LocalServer(0,self.app,account_record_review=self.adapter)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.before=self.raws();self.before_calls=self.f.token_factory.call_count
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2)
        self.assertEqual(self.models.calls,[])
        self.assertEqual(self.f.token_factory.call_count,self.before_calls)
    def call(self,data=None,path="/api/account-record-review",token=True,origin=True):
        h={"Content-Type":"application/json"}
        if token:h["X-LocalFirst-Token"]=self.server.token
        if origin:h["Origin"]=self.server.origin
        req=Request(self.server.origin+path,data=None if data is None else json.dumps(data).encode(),headers=h)
        with build_opener(ProxyHandler({})).open(req,timeout=5) as response:return json.load(response)
    def inspect(self):return self.call({"inspect":True})
    def raws(self):
        return tuple(x.read() for x in (self.f.enrollment._store,self.profile_store,self.usage_store,self.gemini_store,self.claude_store))
    def unavailable(self):
        result=self.inspect();self.assertEqual(result["state"],"unavailable");self.assertEqual(result["providers"],[])
        self.assertEqual(result["provider_requests"],0);self.assertFalse(result["active"])
    def validate_rows(self,result):
        self.assertEqual(result["state"],"available")
        self.assertEqual(result["provider_requests"],0)
        self.assertFalse(result["live_enabled"] or result["inference_verified"] or result["active"])
        g,m,c=result["providers"];self.assertEqual([g["provider"],m["provider"],c["provider"]],list(TRIPLE_PROVIDERS))
        self.assertEqual(g["usage_state"],"pending");self.assertEqual(m["usage_state"],"unverified");self.assertEqual(c["usage_state"],"unverified")
        self.assertEqual(g["slots"][2]["stored_plan_scope"],True)
        self.assertEqual([r["record_state"] for r in c["slots"]],["no_local_key","local_key_saved","no_local_key","local_key_saved","no_local_key"])
        self.assertEqual(m["slots"][0]["record_state"],"local_key_saved")
        for p in (g,m,c):self.assertEqual([r["slot"] for r in p["slots"]],list(range(1,6)))
        for secret in ("synthetic-claude-key","synthetic-gemini-key","dummy-subject","oaiapp_dummy_one","access_token","refresh_token","revision","binding","identity",G,M,C):
            self.assertNotIn(secret,json.dumps(result))
    def test_actual_three_provider_coherent_status_and_hold(self):
        readiness=self.call(path="/api/provider-connections")
        self.assertEqual(readiness["account_record_review"],{"fixture_only":True,"providers":list(TRIPLE_PROVIDERS)})
        self.assertFalse(readiness["authorization_enabled"]);self.assertEqual(self.reader_calls,0)
        self.validate_rows(self.inspect())
        self.assertEqual(self.trace,[("enter","usage"),("enter","gpt"),("exit","gpt"),("enter","refresh-3"),
            ("enter","gpt"),("enter","gemini"),("enter","claude"),("exit","claude"),("exit","gemini"),
            ("exit","gpt"),("exit","refresh-3"),("exit","usage")])
        self.assertEqual(self.raws(),self.before);self.assertEqual(self.pause.status().state,"pending")
        print(json.dumps({"fixture_only":True,"actual_authenticated_triple":True,"five_slots_each":True,
          "coherent_three_root_locks":True,"gpt_provider_wide_pending":True,"claude_dummy_saved_slots":[2,4],
          "gemini_dummy_saved_slots":[1],"provider_requests":0,"ciphertext_unchanged":True}))

    def test_wrong_role_missing_corrupt_empty_mixed_and_duplicate_records(self):
        path=self.claude_store.path
        for data in (self.before[3],b"invalid",self.claude_protect.protect(_encode({"version":1,"serial":0,"slots":{}}),CONTEXT)):
            path.write_bytes(data);self.unavailable();self.assertEqual(path.read_bytes(),data)
        path.unlink();self.unavailable();self.assertFalse(path.exists());path.write_bytes(self.before[4])
        self.claude.save_selected("gemini",2,"gemini-helium","synthetic-wrong-root-key",expected_revision=0,authorized=True)
        mixed=path.read_bytes();self.unavailable();self.assertEqual(path.read_bytes(),mixed)
        path.write_bytes(self.before[4])
        # Identical key in separate provider envelopes is ambiguous, refused.
        self.claude.save_selected("claude",1,"claude-sonnet-5-6","synthetic-gemini-key-one",expected_revision=0,authorized=True)
        duplicate=path.read_bytes();self.unavailable();self.assertEqual(path.read_bytes(),duplicate)
        path.write_bytes(self.before[4])
        other=UsageFixture(path.parent/"other-host-dummy.bin")
        _ProtectedUsagePause(OTHER_HOST,other,self.f.protect).initialize_new_installation(confirmed=True)
        self.usage_store.path.write_bytes(other.read())
        self.unavailable();self.usage_store.path.write_bytes(self.before[2])
        self.assertEqual(self.raws(),self.before)
        self.validate_rows(self.inspect())

    def test_busy_and_changed_snapshot_no_partial_or_retry(self):
        with self.usage_store.usage_lease():self.unavailable()
        with self.profile_store.refresh_lease(3):self.unavailable()
        for group in (self.s.installation.group,self.s.gemini.group,self.s.claude.group):
            with group.lock:self.unavailable()
        observed=[0];read=self.s.claude.read
        def drift():
            observed[0]+=1
            if observed[0]==2:self.claude_store.path.write_bytes(b"out-of-band changed fixture")
            return read()
        with patch.object(self.s.claude,"read",side_effect=drift):self.unavailable()
        self.assertEqual(observed[0],2)
        self.assertEqual(self.raws()[:4],self.before[:4])
        self.claude_store.path.write_bytes(self.before[4]);self.validate_rows(self.inspect())

    def test_stop_resume_revokes_in_flight_and_auth_no_roots_or_dispatch(self):
        for token,origin in ((False,True),(True,False)):
            with self.assertRaises(HTTPError) as ex:self.call({"inspect":True},token=token,origin=origin)
            self.assertEqual(ex.exception.code,403)
        for data in ({"inspect":False},{"inspect":True,"root":"dummy"},{"inspect":True,"provider":"claude"}):
            self.assertEqual(self.call(data)["state"],"unavailable")
        self.assertEqual(self.reader_calls,0)
        for path in ("/api/chat","/api/chat-stream","/api/siwc-account-ui","/api/agent-preferences","/api/native-composer-launch"):
            with self.assertRaises(HTTPError) as ex:self.call({},path=path)
            self.assertEqual(ex.exception.code,403)
        entered=threading.Event();release=threading.Event();results=[];errors=[];read=self.s.claude.read
        def blocked():
            entered.set()
            if not release.wait(3):raise VaultError("Synthetic read timeout")
            return read()
        def inspect():
            try:results.append(self.inspect())
            except Exception as exc:errors.append(exc)
        with patch.object(self.s.claude,"read",side_effect=blocked):
            t=threading.Thread(target=inspect);t.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertTrue(self.call({},path="/api/stop")["stopped"])
                self.assertTrue(self.call({},path="/api/resume")["ok"])
            finally:release.set();t.join(4)
        self.assertEqual(errors,[]);self.assertEqual(len(results),1)
        self.assertEqual(results[0]["state"],"unavailable")
        self.assertEqual(results[0]["providers"],[]);self.assertEqual(self.raws(),self.before)
        self.validate_rows(self.inspect())

    def test_injected_native_existing_only_role_identity_and_handle_locks(self):
        paths=_exact_triple_paths(G,M,C);g,m,c=paths
        file_names=("installation.bin","profiles.bin","siwc-usage.bin","api-profiles.bin","api-profiles.bin")
        values=dict(zip((g/name for name in file_names[:3]),self.before[:3]))
        values[m/file_names[3]]=self.before[3];values[c/file_names[4]]=self.before[4]
        root_ids={g:(11,0,1),m:(11,0,2),c:(11,0,3)}
        file_ids={p:(11,0,i+10) for i,p in enumerate(values)}
        seen=[];active=[]
        test=self
        class Api:
            @contextmanager
            def open(self,path,**kw):
                test.assertEqual(kw,{"existing_only":True})
                if path not in values:raise VaultError("Missing synthetic exact file")
                test.assertIn((path.parent,"storage.lock"),active)
                seen.append(("open",path.name));yield path
            def info(self,h,*,directory=False):
                if directory:return (root_ids[h],0,0,0,1)
                return (file_ids[h],len(values[h]),0,0,1)
            def read(self,h):
                test.assertIn((h.parent,"storage.lock"),active)
                seen.append(("read",h.name));return values[h]
        api=Api()
        @contextmanager
        def locked(store,name="storage.lock",*,existing_only=False):
            test.assertIs(existing_only,True);key=(store.folder,name)
            if key in active:raise VaultError("Nested synthetic lock")
            active.append(key);seen.append(("enter",key))
            try:yield api,store.folder
            finally:active.remove(key);seen.append(("exit",key))
        def unprotect(_self,raw,context):
            return (test.gemini_protect if context==CONTEXT else test.f.protect).unprotect(raw,context)
        with patch("hover_account_record_review.sys",SimpleNamespace(platform="win32")),patch.object(_NativeStore,"_locked",locked),patch.object(_DPAPICandidate,"__init__",return_value=None),patch.object(_DPAPICandidate,"unprotect",unprotect):
            adapter=native_existing_triple_account_review(G,M,C,operator_confirmed=True)
            self.assertFalse(any(row[0]=="read" for row in seen)) # preflight checks existence, no data
            self.server.account_record_review=adapter
            self.assertEqual(adapter.capability(),{"fixture_only":False,"providers":list(TRIPLE_PROVIDERS)})
            self.validate_rows(self.inspect())
            self.assertFalse(active)
            self.assertIn(("enter",(g,"siwc-usage.lock")),seen)
            self.assertIn(("enter",(g,"refresh-3.lock")),seen)
            self.assertIn(("enter",(m,"storage.lock")),seen);self.assertIn(("enter",(c,"storage.lock")),seen)
            # Same directory identity cannot represent two roles.
            root_ids[c]=root_ids[m]
            with self.assertRaises(VaultError):native_existing_triple_account_review(G,M,C,operator_confirmed=True)
            self.unavailable();root_ids[c]=(11,0,3)
            source=adapter._reader()
            with source.claude.read_set_lease() as read:
                self.assertEqual(read(),(self.before[4],))
            with self.assertRaises(VaultError):read()
            source.claude._role="gemini";self.unavailable();source.claude._role="claude"
            source.claude.folder=m;self.unavailable();source.claude.folder=c
            source.claude._pinned_root=(0,0,0);self.unavailable()
            self.assertFalse(active)
        self.assertEqual(self.raws(),self.before)
        print(json.dumps({"injected_native_handle_gate":True,"actual_windows":False,
             "explicit_roles":3,"existing_only":True,"changed_or_duplicate_identity_refused":True,"no_creation":True}))

class NativeTripleDesignTests(unittest.TestCase):
    def test_paths_exact_distinct_role_and_default_refusal(self):
        self.assertEqual(tuple(p.name for p in _exact_triple_paths(G,M,C)),
                         ("protected-account-store","protected-gemini-store","protected-claude-store"))
        for paths in ((G,M,M),(M,G,C),(G,C,M),(G,M,r"C:\Fixture\wrong\protected-claude-store"),
                      (G,M,r"C:\Fixture\hover-siwc-isolated-claude-demo\protected-claude-store:stream"),
                      (G,M,G+r"\hover-siwc-isolated-claude-demo\protected-claude-store"),
                      (G,M,r"\\server\share\hover-siwc-isolated-claude-demo\protected-claude-store")):
            with self.assertRaises(VaultError):_exact_triple_paths(*paths)
        with self.assertRaises(VaultError):native_existing_triple_account_review(G,M,C)
        with patch("hover_account_record_review.sys",SimpleNamespace(platform="linux")):
            with self.assertRaises(VaultError):native_existing_triple_account_review(G,M,C,operator_confirmed=True)

    def test_operator_exact_three_roots_and_separate_consent(self):
        from hover_siwc_operator import main
        root=Path("/synthetic/hover-siwc-isolated-review")
        base=["--root",str(root),"--manifest-sha256","a"*64]
        args=["--review-existing-triple",*base,"--existing-gpt-store",G,"--existing-gemini-store",M,"--existing-claude-store",C]
        with patch("hover_siwc_operator.sys.platform","win32"),patch("hover_siwc_operator.sys.stdin.isatty",return_value=True),patch.object(sys,"path",list(sys.path)),patch("hover_siwc_operator.verify_release",return_value=root) as verify,patch("hover_siwc_operator._review_existing_triple",return_value=0) as review:
            self.assertEqual(main(args[:-2]),2);verify.assert_not_called();review.assert_not_called()
            self.assertEqual(main(["--review-existing-pair",*args[1:]]),2);review.assert_not_called()
            with patch("builtins.input",return_value="NO"):
                self.assertEqual(main(args),2);review.assert_not_called()
            with patch("builtins.input",return_value="REVIEW EXISTING CHATGPT GEMINI AND CLAUDE RECORDS"):
                self.assertEqual(main(args),0);review.assert_called_once_with(root,G,M,C)

if __name__=="__main__":unittest.main()
