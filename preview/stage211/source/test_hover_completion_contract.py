"""Completion evidence: production adapters, injected responses, real local HTTP + Node reader.

No installed model, cloud request, account, or user data.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
import test_hover_continuation as continuation_fixture
from test_stream_models import packet
from localfirst_models import LoopbackModels

class CompletionContractTests(unittest.TestCase):
    def test_nonstream_local_stop_reason_missing_is_incomplete(self):
        m=LoopbackModels(local_model='sample:1b',offline_confirmed=True)
        m._installed=lambda _:None
        for reason in ({}, {'done_reason':None}, {'done_reason':'unsupported'}):
            with self.subTest(reason=reason):
                m._http=lambda *a,**k:{'message':{'content':'Unverified ending'},'model':'sample:1b',**reason}
                r=m.complete('Synthetic question','local')
                self.assertTrue(r.incomplete)
                self.assertEqual(r.finish_reason,'unknown')
                self.assertEqual(r.text,'Unverified ending')
        m._http=lambda *a,**k:{'message':{'content':'Complete part'},'model':'sample:1b','done_reason':'stop'}
        self.assertFalse(m.complete('Synthetic question','local').incomplete)

    def test_nonstream_gateway_stop_reason_missing_is_incomplete(self):
        m=LoopbackModels(key='synthetic-only')
        m._verify_gateway_scope=lambda:None
        for reason in ({}, {'finish_reason':None}, {'finish_reason':'unsupported'}):
            with self.subTest(reason=reason):
                m._http=lambda *a,**k:{'choices':[{'message':{'content':'Unverified ending'},**reason}]}
                r=m.complete('Synthetic question','gateway',allow_remote=True)
                self.assertTrue(r.incomplete)
                self.assertEqual(r.finish_reason,'unknown')
                self.assertEqual(r.model_identity,'gateway_alias_only')
        m._http=lambda *a,**k:{'choices':[{'message':{'content':'Complete part'},'finish_reason':'stop'}]}
        self.assertFalse(m.complete('Synthetic question','gateway',allow_remote=True).incomplete)

class HTTPCompletionTests(unittest.TestCase):
    setUp=continuation_fixture.HTTPContinuationTests.setUp
    req=continuation_fixture.HTTPContinuationTests.req

    def test_stream_done_without_stop_reason_is_incomplete_not_success(self):
        for reason in ({}, {'done_reason':None}, {'done_reason':'unrecognized'}):
            with self.subTest(reason=reason):
                self.opener.responses.append([packet('Partial தமிழ் ',model='qwen3.5:4b'),packet('ending',True,model='qwen3.5:4b',**reason)])
                events=self.req()
                result=events[-1]['result']
                self.assertFalse(result['ok']);self.assertTrue(result['incomplete'])
                self.assertEqual(result['finish_reason'],'unknown')
                self.assertEqual(result['text'],''.join(e['text'] for e in events[:-1]))
                self.assertEqual(result['task']['state'],'failed')
                self.assertNotIn('proposal',result)
        self.assertEqual(len(self.opener.calls),3)

    def test_actual_node_reader_preserves_final_only_gateway_partial(self):
        node=shutil.which('node')
        if not node:self.skipTest('Existing Node unavailable; no download')
        self.model.key='synthetic-only'
        self.model.status=lambda:{'local_available':True,'gateway_configured':True,'gateway_ready':True}
        self.model._verify_gateway_scope=lambda:None
        calls=[]
        def response(url,body,**kw):
            calls.append((url,body))
            return {'choices':[{'message':{'content':'Unfinished design தமிழ்'},'finish_reason':'length'}]}
        # Gateway implementation passes key positionally.
        def injected(url,body,key=None,**kw):return response(url,body,**kw)
        parser=Path(__file__).with_name('app.js').read_text(encoding='utf-8')
        parser=parser[parser.index('const INCOMPLETE_REASONS='):parser.index('async function streamChat(data,request,onDelta)')]
        script=parser+"""
(async()=>{
 const cfg=JSON.parse(require('fs').readFileSync(0,'utf8'));
 const r=await fetch(cfg.origin+'/api/chat-stream',{method:'POST',headers:{'Content-Type':'application/json','Origin':cfg.origin,'X-LocalFirst-Token':cfg.token},body:JSON.stringify(cfg.body)});
 let emitted=[];const result=await readChatStream(r,()=>true,t=>emitted.push(t),cfg.body.mode==="auto"&&cfg.body.allow_remote===true);
 console.log(JSON.stringify({result,emitted}));
})().catch(e=>{console.error(e.message);process.exitCode=1});
"""
        with patch.object(self.model,'_http',side_effect=injected):
            actual=subprocess.run([node,'-e',script],input=json.dumps({'origin':self.server.origin,'token':self.server.token,
                'body':{'project':'demo','prompt':'Design a synthetic model','mode':'auto','allow_remote':True,
                        'history':[{'role':'user','content':'Prior private context'},{'role':'assistant','content':'Prior answer'}]}}),
                text=True,capture_output=True,timeout=10)
        self.assertEqual(actual.returncode,0,actual.stderr)
        proof=json.loads(actual.stdout)
        result=proof['result']
        self.assertEqual(result['text'],'Unfinished design தமிழ்');self.assertFalse(result['ok']);self.assertTrue(result['incomplete'])
        self.assertEqual(result['finish_reason'],'length');self.assertEqual(result['task']['state'],'failed')
        self.assertNotIn('continuation_id',result);self.assertEqual(proof['emitted'],[])
        self.assertEqual(len(calls),1);self.assertEqual(calls[0][0],'http://127.0.0.1:20128/v1/chat/completions')
        self.assertEqual(calls[0][1]['messages'][-1]['content'],'Design a synthetic model')
        self.assertNotIn('Prior private context',json.dumps(calls[0][1]))
        print(json.dumps({'actual_local_http_node_reader':True,'gateway_partial_retained':True,'provider_calls':0,'injected_dispatches':len(calls),'history_transmitted':False}))

