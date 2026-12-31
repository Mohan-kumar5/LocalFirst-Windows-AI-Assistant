"""Authenticated loopback NDJSON endpoint tests; no real provider/model or private input."""
import json,threading,tempfile,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_models import Reply,ModelError

class SyntheticModels:
    def __init__(self):
        self.calls=[];self.pause=None;self.first=None;self.fail=False;self.incomplete=False
    def status(self):return {'local_available':True,'gateway_configured':True}
    def complete(self,prompt,mode,**kwargs):
        self.calls.append(('nonstream',prompt,mode,kwargs))
        return Reply('ordinary response','opt-in free gateway (may use cloud)' if mode=='gateway' else 'local Ollama synthetic',1,'sample',2)
    def complete_local_stream(self,prompt,*,on_delta,should_continue,**kwargs):
        self.calls.append(('stream',prompt,'local',kwargs))
        if not should_continue():raise ModelError('Request stopped; response discarded')
        on_delta('First ')
        if self.first:self.first.set()
        if self.pause:self.pause.wait(3)
        if self.fail:raise ModelError('Model stream ended without completion')
        if not should_continue():raise ModelError('Request stopped; response discarded')
        on_delta('second')
        if self.incomplete:return Reply('First second','local Ollama synthetic',2,'sample',256,incomplete=True,finish_reason='length',generation_settings={'num_predict':256})
        return Reply('First second','local Ollama synthetic',2,'sample',2)

class StreamServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();root=Path(cls.tmp.name)
        (root/'demo'/'notes').mkdir(parents=True);(root/'demo'/'facts.md').write_text('synthetic copper evidence',encoding='utf-8')
        cls.models=SyntheticModels();cls.app=LocalFirst(root,cls.models,launcher=lambda a:'should not launch')
        cls.server=LocalServer(0,cls.app);cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join(2);cls.tmp.cleanup()
    def setUp(self):
        self.models.calls.clear();self.models.pause=None;self.models.first=None;self.models.fail=False;self.models.incomplete=False;self.app.resume()
    def request(self,body,path='/api/chat-stream',token=True,origin=True,ct='application/json'):
        headers={'Content-Type':ct}
        if token:headers['X-LocalFirst-Token']=self.server.token
        if origin:headers['Origin']=self.server.origin
        return urlopen(Request(self.server.origin+path,data=json.dumps(body).encode(),headers=headers),timeout=5)
    def events(self,body,**kw):
        with self.request(body,**kw) as res:
            self.assertEqual(res.headers.get_content_type(),'application/x-ndjson')
            self.assertEqual(res.headers.get('Cache-Control'),'no-store')
            self.assertEqual(res.headers.get('X-Content-Type-Options'),'nosniff')
            return [json.loads(line) for line in res]
    def natural(self,**kw):return {'project':'demo','prompt':'synthetic question','mode':'local',**kw}
    def test_explicit_local_continuation_single_use(self):
        from unittest.mock import patch
        original=self.models.complete_local_stream
        self.models.local_model='sample';self.models.local_base='http://127.0.0.1:11435';self.models.offline_confirmed=True
        def exact(*args,**kwargs):
            from dataclasses import replace
            return replace(original(*args,**kwargs),route='local Ollama (operator-confirmed offline)')
        try:
            with patch.object(self.models,'complete_local_stream',side_effect=exact):
                self.models.incomplete=True
                first=self.events(self.natural(prompt='Explain a synthetic concept'))[-1]['result'];self.assertTrue(first['incomplete']);ticket=first['continuation_id'];self.assertEqual(len(ticket),48);self.assertEqual(len(self.models.calls),1)
                self.models.incomplete=False
                body=self.natural(prompt='Continue previous incomplete answer',continuation_id=ticket)
                second=self.events(body)[-1]['result'];self.assertTrue(second['ok']);self.assertEqual(second['text'],'First second');self.assertEqual(len(self.models.calls),2)
                self.assertIn('Continue the incomplete answer',self.models.calls[-1][1]);self.assertEqual(self.models.calls[-1][3]['history'],[{'role':'user','content':'Explain a synthetic concept'},{'role':'assistant','content':'First second'}]);self.assertTrue(self.models.calls[-1][3]['continuation']);self.assertFalse(second['continuation_context']['original_answer_complete'])
                self.assertFalse(self.events(body)[-1]['result']['ok']);self.assertEqual(len(self.models.calls),2)
                self.models.incomplete=True;ticket=self.events(self.natural())[-1]['result']['continuation_id'];self.app.stop();self.app.resume()
                self.assertFalse(self.events(self.natural(prompt='Continue previous incomplete answer',continuation_id=ticket))[-1]['result']['ok']);self.assertEqual(len(self.models.calls),3)
                ticket=self.events(self.natural())[-1]['result']['continuation_id'];self.assertFalse(self.events(self.natural(mode='gateway',allow_remote=True,prompt='Continue previous incomplete answer',continuation_id=ticket))[-1]['result']['ok']);self.assertEqual(len(self.models.calls),4)
        finally:
            for key in ('local_model','local_base','offline_confirmed'):delattr(self.models,key)

    def test_progressive_transport_before_final(self):
        self.models.pause=threading.Event()
        try:
            with self.request(self.natural()) as res:
                self.assertEqual(json.loads(res.readline()),{'type':'delta','text':'First '})
                # Upstream is explicitly blocked until the client receives its first event.
                self.models.pause.set()
                self.assertEqual(json.loads(res.readline()),{'type':'delta','text':'second'})
                final=json.loads(res.readline())
                self.assertEqual(final['type'],'final');self.assertEqual(final['result']['text'],'First second');self.assertTrue(final['result']['ok'])
                self.assertEqual(res.readline(),b'')
        finally:self.models.pause.set()
    def test_actual_node_reader_cancels_after_valid_delta_and_no_hidden_followup(self):
        import shutil,subprocess
        node=shutil.which('node')
        if not node:self.skipTest('Existing Node unavailable; no download')
        source=Path(__file__).with_name('app.js').read_text(encoding='utf-8')
        parser=source[source.index('const INCOMPLETE_REASONS='):source.index('async function streamChat(data,request,onDelta)')]
        script=parser+"""
(async()=>{
 const cfg=JSON.parse(require('fs').readFileSync(0,'utf8'));
 const controller=new AbortController();let received="",final=false,error=null;
 const r=await fetch(cfg.origin+'/api/chat-stream',{method:"POST",headers:{"Content-Type":"application/json","Origin":cfg.origin,"X-LocalFirst-Token":cfg.token},body:JSON.stringify(cfg.body),signal:controller.signal});
 try{await readChatStream(r,()=>!controller.signal.aborted,prefix=>{received=prefix;controller.abort()});final=true}catch(e){error=e.name}
 console.log(JSON.stringify({status:r.status,received,final,error,local_abort:controller.signal.aborted}));
})().catch(e=>{console.error(e.name);process.exitCode=1});
"""
        self.models.pause=threading.Event()
        try:
            result=subprocess.run([node,'-e',script],input=json.dumps({'origin':self.server.origin,'token':self.server.token,'body':self.natural(prompt='bounded synthetic stream')}),text=True,capture_output=True,timeout=5,check=True)
            proof=json.loads(result.stdout)
            self.assertEqual(proof,{'status':200,'received':'First ','final':False,'error':'AbortError','local_abort':True})
            self.assertEqual(len(self.models.calls),1)
        finally:self.models.pause.set()
        # Explicit deterministic follow-up; no second model call, no partial
        # authority, history or continuation token supplied.
        ev=self.events(self.natural(prompt='what is 19*23',mode='offline'))
        self.assertEqual(ev[-1]['result']['text'],'437')
        self.assertEqual(len(self.models.calls),1)
        print(json.dumps({'real_http_node_reader':proof,'injected_model_calls':1,'explicit_deterministic_followup':'437','automatic_followup':False,'provider_cancellation_confirmed':False,'provider_requests':0}))
    def test_http_incomplete_exact_text_not_success_or_approval(self):
        self.models.incomplete=True
        ev=self.events(self.natural(prompt='Write a long C++ example.'))
        result=ev[-1]['result'];self.assertFalse(result['ok']);self.assertTrue(result['incomplete'])
        self.assertEqual(result['finish_reason'],'length')
        self.assertEqual(result['text'],''.join(e['text'] for e in ev[:-1]))
        self.assertEqual(result['completion_tokens'],256);self.assertNotIn('proposal',result)
        self.assertEqual(result['task']['state'],'failed')
        self.assertEqual(result['generation_settings'],{'num_predict':256})
    def test_auth_and_origin(self):
        for kw in ({'token':False},{'origin':False}):
            with self.assertRaises(HTTPError) as err:self.request(self.natural(),**kw)
            self.assertEqual(err.exception.code,403)
        self.assertEqual(self.models.calls,[])
    def test_calculator_keeps_deterministic_route_no_model(self):
        ev=self.events(self.natural(prompt='what is 19*23',mode='auto'))
        self.assertEqual(len(ev),1);self.assertEqual(ev[0]['result']['text'],'437');self.assertEqual(self.models.calls,[])
    def test_local_conversion_real_http_final_only(self):
        for prompt,answer in (("Convert 2.5 kW to W","2.5 kW = 2500 W"),
                              ("/convert 2200 uF to mF","2200 uF = 2.2 mF"),
                              ("what is 5 MW in watts?","5 MW = 5000000 W")):
            ev=self.events(self.natural(prompt=prompt,mode="gateway",allow_remote=True))
            self.assertEqual(len(ev),1)
            self.assertEqual(ev[0]["type"],"final")
            self.assertEqual(ev[0]["result"]["route"],"local unit conversion")
            self.assertEqual(ev[0]["result"]["text"],answer)
        ev=self.events(self.natural(prompt="Convert 2 kVA to W",mode="auto",allow_remote=True))
        self.assertFalse(ev[0]["result"]["ok"])
        self.assertEqual(self.models.calls,[])
    def test_final_natural_app_review_from_actual_http(self):
        initial=self.events(self.natural(prompt='open calculator?',mode='offline'))
        self.assertNotIn('proposal',initial[0]['result'])
        ev=self.events(self.natural(prompt='open calculator',mode='auto',allow_remote=True))
        self.assertEqual(len(ev),1)
        p=ev[0]['result']['proposal'];self.assertEqual(p['payload'],{'app':'calculator'})
        self.assertEqual(self.models.calls,[])
        with self.request({'project':'demo','id':p['id'],'digest':p['digest'],'approve':False},
                          path='/api/approval') as res:
            self.assertEqual(json.load(res)['route'],'denied')
        with self.request({'project':'demo','id':p['id'],'digest':p['digest'],'approve':True},
                          path='/api/approval') as res:
            self.assertFalse(json.load(res)['ok'])
    def test_gateway_unchanged_and_consent(self):
        denied=self.events(self.natural(mode='gateway'))
        self.assertFalse(denied[0]['result']['ok']);self.assertEqual(self.models.calls,[])
        accepted=self.events(self.natural(mode='gateway',allow_remote=True,history=[{'role':'user','content':'synthetic local history'}]))
        self.assertEqual(len(accepted),1);self.assertEqual(accepted[0]['result']['text'],'ordinary response')
        self.assertEqual(self.models.calls[0],('nonstream','synthetic question','gateway',{'allow_remote':True}))
    def test_auto_local_and_history(self):
        ev=self.events(self.natural(mode='auto',history=[{'role':'user','content':'earlier synthetic text'},{'role':'assistant','content':'earlier reply'}]))
        self.assertEqual(len(ev),3);self.assertEqual(self.models.calls[0][3]['history'],[{'role':'user','content':'earlier synthetic text'},{'role':'assistant','content':'earlier reply'}])
    def test_bounded_whole_local_pairs_and_exact_mixed_prompt(self):
        old=[{'role':'user','content':'long previous '+('x'*2200)},{'role':'assistant','content':'older'}]
        recent=[{'role':'user','content':'24 V supply, 6 ohm resistance.'},{'role':'assistant','content':'4 A'}]
        prompt='  தமிழில் current எப்படி கிடைத்தது?  '
        final=self.events(self.natural(prompt=prompt,history=old+recent))[-1]['result']
        self.assertTrue(final['ok']);self.assertEqual(self.models.calls[-1][1],prompt)
        self.assertEqual(self.models.calls[-1][3]['history'],recent)
        self.assertEqual(final['context_selection'],{'included_pairs':1,'omitted_pairs':1,'budget_utf8_bytes':2400})
        before=len(self.models.calls)
        for bad in (self.natural(prompt='அ'*801),self.natural(history=recent[:1]),self.natural(history=[{'role':'user','content':'/calc 2+2'},{'role':'assistant','content':'4'}])):
            self.assertFalse(self.events(bad)[-1]['result']['ok'])
        self.assertEqual(len(self.models.calls),before)

    def test_actual_adapter_body_selected_pairs_no_remote(self):
        from test_stream_models import Opener,packet
        from localfirst_models import LoopbackModels
        m=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435)
        m._installed=lambda _:None;m.opener=Opener([packet('4A',True,done_reason='stop')])
        recent=[{'role':'user','content':'24 V, 6 ohm.'},{'role':'assistant','content':'Current is 4 A.'}]
        older=[{'role':'user','content':'x'*2300},{'role':'assistant','content':'old'}]
        question=' தமிழில் why? '
        with tempfile.TemporaryDirectory() as d:
            w=Path(d);(w/'demo'/'notes').mkdir(parents=True)
            with LocalServer(0,LocalFirst(w,models=m)) as server:
                th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
                try:
                    body=self.natural(prompt=question,history=older+recent)
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps(body).encode(),headers={'Content-Type':'application/json','Origin':server.origin,'X-LocalFirst-Token':server.token})
                    with urlopen(req,timeout=5) as resp:final=[json.loads(x) for x in resp][-1]['result']
                    self.assertTrue(final['ok']);self.assertEqual(final['context_selection']['omitted_pairs'],1)
                    self.assertEqual(len(m.opener.calls),1);url,data,headers,_=m.opener.calls[0]
                    self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertNotIn('Authorization',headers)
                    self.assertEqual(data['messages'][1:],recent+[{'role':'user','content':question}]);self.assertEqual(data['options']['num_ctx'],2048)
                finally:server.shutdown();th.join(2)

    def test_validation_stays_in_core(self):
        for body in (self.natural(project='missing'),self.natural(mode='unsupported'),self.natural(history=[{'role':'system','content':'blocked'}]),
                     self.natural(prompt=''),self.natural(prompt='x'*8001)):
            ev=self.events(body);self.assertEqual(len(ev),1);self.assertFalse(ev[0]['result']['ok'])
        self.assertEqual(self.models.calls,[])
    def test_rg_local_context_only_and_citations_are_final(self):
        ev=self.events(self.natural(prompt='/ask copper',mode='local'))
        self.assertEqual(ev[0]['type'],'delta');self.assertTrue(ev[-1]['result']['citations'])
        self.assertIn('synthetic copper evidence',self.models.calls[0][3]['context'])
        self.assertEqual(self.models.calls[0][0],'stream')
    def test_proposal_no_writes(self):
        ev=self.events(self.natural(prompt='/note Example | synthetic body'))
        self.assertEqual(len(ev),1);self.assertIn('proposal',ev[0]['result'])
        self.assertFalse((Path(self.tmp.name)/'demo'/'notes'/'Example.md').exists())
        self.assertEqual(self.models.calls,[])
    def test_partial_error_never_reported_as_success(self):
        self.models.fail=True;ev=self.events(self.natural())
        self.assertEqual(ev[0]['type'],'delta');self.assertFalse(ev[-1]['result']['ok'])
    def test_global_stop_resume_during_stream(self):
        self.models.pause=threading.Event()
        try:
            with self.request(self.natural()) as res:
                self.assertEqual(json.loads(res.readline())['type'],'delta')
                with self.request({},path='/api/stop') as r:self.assertTrue(json.load(r)['stopped'])
                with self.request({},path='/api/resume') as r:self.assertFalse(json.load(r)['stopped'])
                self.models.pause.set();final=json.loads(res.readline())
                self.assertEqual(final['type'],'final');self.assertFalse(final['result']['ok']);self.assertEqual(res.readline(),b'')
        finally:self.models.pause.set()
    def test_ordinary_chat_still_nonstream(self):
        with self.request(self.natural(),path='/api/chat') as r:
            self.assertEqual(r.headers.get_content_type(),'application/json');self.assertEqual(json.load(r)['text'],'ordinary response')
        self.assertEqual(self.models.calls[0][0],'nonstream')
if __name__=='__main__':unittest.main()
