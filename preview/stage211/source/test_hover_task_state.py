"""Production chat/approval path and isolated real HTTP tests, no OS control."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from hover_task_state import TaskLedger
from localfirst_core import LocalFirst
from localfirst_models import Reply
from localfirst_server import LocalServer
from test_core import FakeModels

class TaskLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name);(self.root/'demo'/'notes').mkdir(parents=True);(self.root/'other').mkdir()
        self.launched=[]
        self.models=FakeModels()
        self.app=LocalFirst(self.root,self.models,launcher=lambda app:self.launched.append(app) or 'submitted')
    def tearDown(self):self.tmp.cleanup()
    def task(self,r):
        self.assertIn('task',r);return r['task']
    def test_actual_calculation_has_task(self):
        r=self.app.chat('demo','/calc 2+2','auto')
        t=self.task(r);self.assertEqual(r['text'],'4');self.assertEqual(t['state'],'done')
        self.assertEqual(t['evidence'],'tool_result');self.assertEqual(t['requested_mode'],'auto')
        self.assertEqual(t,self.app.tasks.snapshot()[0])
    def test_note_approval_wait_verify_same_task(self):
        r=self.app.chat('demo','/note Synthetic | hello')
        t=self.task(r);self.assertEqual(t['state'],'waiting_for_user')
        p=r['proposal'];self.assertFalse((self.root/'demo'/'notes'/'Synthetic.md').exists())
        approved=self.app.approve('demo',p['id'],p['digest'],True)
        self.assertTrue(approved['ok']);a=self.task(approved)
        self.assertEqual(a['id'],t['id']);self.assertEqual(a['state'],'done')
        self.assertEqual(a['evidence'],'verified')
        self.assertEqual((self.root/'demo'/'notes'/'Synthetic.md').read_bytes(),b'hello\n')
    def test_wrong_project_digest_and_duplicate_no_task_corruption(self):
        r=self.app.chat('demo','/note Scoped | hello');p=r['proposal'];tid=self.task(r)['id']
        for project,digest in [('other',p['digest']),('demo','bad')]:
            a=self.app.approve(project,p['id'],digest,True)
            self.assertFalse(a['ok']);self.assertNotIn('task',a)
            self.assertEqual(self.app.tasks.snapshot()[0]['state'],'waiting_for_user')
        yes=self.app.approve('demo',p['id'],p['digest'],True);self.assertEqual(self.task(yes)['id'],tid)
        again=self.app.approve('demo',p['id'],p['digest'],True);self.assertFalse(again['ok'])
        self.assertEqual(self.app.tasks.snapshot()[0]['evidence'],'verified')
    def test_launch_request_not_verified(self):
        r=self.app.chat('demo','/open calculator');p=r['proposal']
        a=self.app.approve('demo',p['id'],p['digest'],True)
        self.assertTrue(a['ok']);self.assertEqual(self.launched,['calculator'])
        self.assertEqual(self.task(a)['state'],'unverified')
        self.assertEqual(self.task(a)['id'],self.task(r)['id'])
    def test_deny_never_launches(self):
        r=self.app.chat('demo','/open calculator');p=r['proposal']
        a=self.app.approve('demo',p['id'],p['digest'],False)
        self.assertEqual(self.task(a)['state'],'cancelled')
        self.assertEqual(self.task(a)['evidence'],'denied');self.assertEqual(self.launched,[])
    def test_failed_chat_not_done(self):
        self.models.status=lambda:{'local_available':False}
        r=self.app.chat('demo','Normal conversational sentence?','auto')
        self.assertFalse(r['ok']);self.assertEqual(self.task(r)['state'],'failed')
    def test_generated_model_answer_not_fact_verified(self):
        self.models.complete=lambda *a,**k:Reply('I verified everything', 'local Ollama (operator-confirmed offline)',1,'synthetic')
        r=self.app.chat('demo','What happened?','local')
        self.assertEqual(self.task(r)['evidence'],'answer_unverified')
    def test_public_search_handoff_not_retrieval(self):
        r=self.app.chat('demo','/web sample')
        self.assertEqual(self.task(r)['evidence'],'handoff_only')
    def test_status_omits_raw_goal_project_and_approval_secrets(self):
        r=self.app.chat('demo','/note PrivateName | synthetic-private-message')
        p=r['proposal'];tasks=json.dumps(self.app.status()['tasks'])
        for secret in ('PrivateName','synthetic-private-message','demo',p['id'],p['digest']):
            self.assertNotIn(secret,tasks)
    def test_disabled_plugin_revokes_waiting_task(self):
        r=self.app.chat('demo','/open calculator');p=r['proposal']
        self.assertTrue(self.app.plugin_preferences('app-launcher',False,0)['ok'])
        self.assertEqual(self.app.tasks.snapshot()[0]['state'],'cancelled')
        self.assertFalse(self.app.approve('demo',p['id'],p['digest'],True)['ok'])
        self.assertEqual(self.launched,[])
    def test_stop_resume_drops_late_response_and_preserves_completed(self):
        self.app.chat('demo','/calc 4+5')
        entered=threading.Event();release=threading.Event();result=[]
        def completion(*a,**k):
            entered.set()
            if not release.wait(3):raise RuntimeError('fixture wait timed out')
            return Reply('late answer','local Ollama synthetic',1,'synthetic')
        self.models.complete=completion
        worker=threading.Thread(target=lambda:result.append(self.app.chat('demo','Question?','local')))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.app.tasks.snapshot()[0]['state'],'active')
            self.app.stop();self.app.resume()
            self.assertEqual(self.app.tasks.snapshot()[0]['state'],'cancelled')
        finally:release.set();worker.join(3)
        self.assertFalse(worker.is_alive());self.assertFalse(result[0]['ok'])
        self.assertNotIn('late answer',result[0]['text']);self.assertEqual(self.task(result[0])['state'],'cancelled')
        self.assertEqual(self.app.tasks.snapshot()[1]['state'],'done')
    def test_stream_callback_interrupt_marks_cancelled(self):
        def fake(*a,on_delta,**k):on_delta('part');return Reply('part','local Ollama synthetic',1,'fixture')
        self.models.complete_local_stream=fake
        def abort(_):raise RuntimeError('client disconnected fixture')
        with self.assertRaises(RuntimeError):self.app.chat('demo','hello','local',on_delta=abort)
        self.assertEqual(self.app.tasks.snapshot()[0]['state'],'cancelled')
        self.assertNotIn('part',json.dumps(self.app.tasks.snapshot()))
    def test_approval_expiry_ledger_no_pending_evidence(self):
        now=[0.]
        l=TaskLedger(clock=lambda:now[0]);tid=l.start('offline')
        l.wait(tid,'opaque','new_note',3.0);now[0]=4.0
        self.assertEqual(l.snapshot()[0]['state'],'cancelled');self.assertIsNone(l.claim_approval('opaque'))
    def test_capacity_never_evicts_active_and_bound_history(self):
        l=TaskLedger(capacity=2);a=l.start('auto');b=l.start('local');self.assertIsNone(l.start('auto'))
        l.finish(a,{'ok':True,'route':'local calculator'});c=l.start('auto')
        self.assertIsNotNone(c);self.assertEqual({row['id'] for row in l.snapshot()},{b,c})
    def test_real_http_status_and_scoped_approval(self):
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(path,data=None,authenticated=True):
                headers={'Origin':server.origin}
                if authenticated:headers['X-LocalFirst-Token']=server.token
                raw=None
                if data is not None:headers['Content-Type']='application/json';raw=json.dumps(data).encode()
                try:
                    with urlopen(Request(server.origin+path,data=raw,headers=headers),timeout=5) as response:return response.status,json.load(response)
                except HTTPError as err:return err.code,json.load(err)
            try:
                self.assertEqual(call('/api/status',authenticated=False)[0],403)
                _,r=call('/api/chat',{'project':'demo','prompt':'/note HTTP | safe','mode':'offline'})
                p=r['proposal'];tid=r['task']['id'];self.assertEqual(call('/api/status')[1]['tasks'][0]['state'],'waiting_for_user')
                _,a=call('/api/approval',{'project':'demo','id':p['id'],'digest':p['digest'],'approve':True})
                self.assertEqual(a['task']['id'],tid);self.assertEqual(a['task']['evidence'],'verified')
                self.assertEqual(call('/api/status')[1]['tasks'][0]['evidence'],'verified')
            finally:server.shutdown();thread.join(2)

if __name__=='__main__':unittest.main()
