"""Real authenticated loopback chat endpoint + injected Ollama NDJSON only."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,urlopen
from hover_continuation import build_continuation,FOLLOWUP
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels,ModelError
from localfirst_server import LocalServer
from test_stream_models import packet,Fixture
from unittest.mock import patch

QUESTION='Write a C++ rolling-average example. Explain threshold, show 16 values, and give two edge cases.'
PARTIAL='Initial design and constants.\n'+('x'*3800)+'\nint unfinished('
PRIOR=[{'role':'user','content':'Use short variable names.'},{'role':'assistant','content':'I will.'}]
class QueueOpener:
    def __init__(self):self.calls=[];self.responses=[]
    def open(self,request,timeout):
        self.calls.append((request.full_url,json.loads(request.data),timeout))
        if not self.responses:raise AssertionError('unexpected model call')
        return Fixture(self.responses.pop(0))
class PlanTests(unittest.TestCase):
    def test_exact_full_draft_qwen_and_prior_role(self):
        p=build_continuation('qwen3.5:4b',QUESTION,PARTIAL,PRIOR)
        self.assertEqual(p['history'],PRIOR+[{'role':'user','content':QUESTION},{'role':'assistant','content':PARTIAL}])
        self.assertEqual(p['followup'],FOLLOWUP)
        self.assertEqual(p['metadata']['prior_answer_utf8_bytes'],p['metadata']['retained_answer_utf8_bytes'])
        self.assertEqual(p['metadata']['num_ctx'],4096)
        self.assertFalse(p['metadata']['original_answer_complete'])
    def test_mixed_utf8_head_tail_bounded_and_no_wrong_model_context(self):
        s='தொடக்கம் '+('ஓம் மின்னழுத்தம் '*200)+' இறுதி'
        r=build_continuation('sample',QUESTION,s,PRIOR)
        self.assertIsNotNone(r);h=r['history'][-1]['content']
        self.assertTrue(h.startswith('தொடக்கம் '));self.assertTrue(h.endswith(' இறுதி'))
        self.assertIn('omitted',h);self.assertNotIn('\ufffd',h)
        self.assertLess(r['metadata']['retained_answer_utf8_bytes'],len(s.encode('utf-8')))
        self.assertLessEqual(r['metadata']['estimated_payload_utf8_bytes'],2400)
        self.assertEqual(r['metadata']['num_ctx'],2048)
        self.assertIsNone(build_continuation('sample','x'*2400,'some answer',[]))
    def test_adapter_rejects_malformed_or_large_before_dispatch(self):
        m=LoopbackModels(local_model='qwen3.5:4b',offline_confirmed=True);m.opener=QueueOpener()
        for h in ([{'role':'assistant','content':'a'},{'role':'user','content':'b'}],
                  [{'role':'user','content':'a'},{'role':'assistant','content':'x'*6000}]):
            with self.assertRaises(ModelError):m.complete_local_stream(FOLLOWUP,history=h,continuation=True,on_delta=lambda x:None)
        self.assertEqual(m.opener.calls,[])
class HTTPContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name);(root/'demo').mkdir();(root/'other').mkdir()
        self.model=LoopbackModels(local_model='qwen3.5:4b',offline_confirmed=True,local_port=11435)
        self.model._installed=lambda name:None
        self.opener=QueueOpener();self.model.opener=self.opener
        self.app=LocalFirst(root,self.model,launcher=lambda a:(_ for _ in ()).throw(AssertionError('no launch')))
        self.server=LocalServer(0,self.app);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.temp.cleanup);self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
    def req(self,prompt=QUESTION,**kw):
        data={'mode':'local','project':'demo','prompt':prompt,**kw}
        with urlopen(Request(self.server.origin+'/api/chat-stream',data=json.dumps(data).encode(),
            headers={'Content-Type':'application/json','Origin':self.server.origin,'X-LocalFirst-Token':self.server.token}),timeout=5) as r:
            return [json.loads(line) for line in r]
    def first(self):
        self.opener.responses.append([packet(PARTIAL,True,done_reason='length',eval_count=1024,model='qwen3.5:4b')])
        events=self.req(history=PRIOR);initial=events[-1]['result']
        self.assertEqual(initial['text'],PARTIAL);self.assertTrue(initial['incomplete']);self.assertEqual(initial['task']['state'],'failed')
        self.assertEqual(initial['continuation_context']['phase'],'available')
        return initial
    def test_real_endpoint_exact_role_payload_and_stop_is_part_only(self):
        first=self.first();token=first['continuation_id']
        self.opener.responses.append([packet('Remaining examples and edge cases.',True,done_reason='stop',eval_count=15,model='qwen3.5:4b')])
        events=self.req('Continue previous incomplete answer',continuation_id=token)
        r=events[-1]['result'];self.assertTrue(r['ok']);self.assertFalse(r['continuation_context']['original_answer_complete'])
        self.assertEqual(r['continuation_context']['part_end'],'stop');self.assertNotIn('continuation_id',r)
        self.assertEqual(r['text'],''.join(x['text'] for x in events[:-1]))
        self.assertEqual(len(self.opener.calls),2)
        url,body,deadline=self.opener.calls[1]
        self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertEqual(body['model'],'qwen3.5:4b')
        self.assertEqual(body['messages'][1:],PRIOR+[{'role':'user','content':QUESTION},{'role':'assistant','content':PARTIAL},{'role':'user','content':FOLLOWUP}])
        self.assertEqual(body['options']['num_ctx'],4096);self.assertEqual(body['options']['num_predict'],1024)
        self.assertEqual(self.opener.calls[0][1]['options']['num_ctx'],2048)
        self.assertEqual(deadline,130);self.assertIs(body['think'],False)
        self.assertFalse(self.req('Continue previous incomplete answer',continuation_id=token)[-1]['result']['ok'])
        self.assertEqual(len(self.opener.calls),2)
    def test_continuation_length_preserves_partial_and_not_completed(self):
        t=self.first()['continuation_id']
        self.opener.responses.append([packet('More unfinished code',True,done_reason='length',eval_count=1024,model='qwen3.5:4b')])
        r=self.req('Continue previous incomplete answer',continuation_id=t)[-1]['result']
        self.assertTrue(r['incomplete']);self.assertFalse(r['ok'])
        self.assertEqual(r['finish_reason'],'length');self.assertEqual(r['continuation_context']['part_end'],'incomplete')
        self.assertNotIn('continuation_id',r);self.assertEqual(len(self.opener.calls),2)
    def test_wrong_destination_project_and_stop_refuse_before_call(self):
        t=self.first()['continuation_id']
        self.model.local_base='http://127.0.0.1:11434'
        self.assertFalse(self.req('Continue previous incomplete answer',continuation_id=t)[-1]['result']['ok'])
        self.model.local_base='http://127.0.0.1:11435'
        t=self.first()['continuation_id']
        self.assertFalse(self.req('Continue previous incomplete answer',continuation_id=t,project='other')[-1]['result']['ok'])
        t=self.first()['continuation_id'];self.app.stop();self.app.resume()
        self.assertFalse(self.req('Continue previous incomplete answer',continuation_id=t)[-1]['result']['ok'])
        self.assertEqual(len(self.opener.calls),3)

    def test_stop_during_continuation_discards_late_result(self):
        t=self.first()['continuation_id']
        entered=threading.Event();release=threading.Event()
        class Held(Fixture):
            def __init__(self):super().__init__([packet('Visible first',model='qwen3.5:4b'),packet('Late result',True,done_reason='stop',model='qwen3.5:4b')]);self.n=0
            def readline(self,n):
                self.n+=1
                if self.n==2:entered.set();release.wait(3)
                return super().readline(n)
        held=Held();real=self.opener.open
        def open_held(req,timeout):
            self.opener.calls.append((req.full_url,json.loads(req.data),timeout));return held
        events=[];error=[]
        def request():
            try:events.extend(self.req('Continue previous incomplete answer',continuation_id=t))
            except Exception as exc:error.append(exc)
        with patch.object(self.opener,'open',side_effect=open_held):
            worker=threading.Thread(target=request,daemon=True);worker.start()
            try:
                self.assertTrue(entered.wait(3));self.app.stop()
            finally:release.set();worker.join(4)
        self.assertFalse(worker.is_alive());self.assertFalse(error)
        self.assertEqual(events[-1]['result']['route'],'cancelled')
        self.assertNotIn('Late result',''.join(e.get('text','') for e in events[:-1]))
        self.assertEqual(len(self.opener.calls),2)
        self.assertTrue(held.closed)
