"""Release gate: actual authenticated server, injected local responses only.
No real model, accounts, source execution, desktop input/capture or app launch.
"""
import hashlib,json,tempfile,threading,unittest,os
from unittest.mock import patch
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_models import LoopbackModels
from test_stream_models import Fixture,packet

MODEL='sample:1b'
DEST='http://127.0.0.1:11435'
ROUTE='local Ollama (operator-confirmed offline)'
sha=lambda b:hashlib.sha256(b).hexdigest()

class QueueTransport:
 def __init__(self,answers):self.answers=list(answers);self.calls=[]
 def open(self,req,timeout):
    if req.full_url!=DEST+'/api/chat':raise AssertionError('Unexpected nonlocal destination')
    if any(k.casefold()=='authorization' for k,v in req.header_items()):raise AssertionError('Unexpected credential')
    if not self.answers:raise AssertionError('Unexpected hidden inference')
    data=json.loads(req.data);self.calls.append(data)
    return Fixture([packet(self.answers.pop(0),True,done_reason='stop')])

class ReleaseWorkflow(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    self.demo=self.root/'demo';self.demo.mkdir();(self.root/'other').mkdir()
    self.cpp=b'int difference(int a,int b){\n return a-b;\n}\n// outside selection\n'
    self.py=b'raise RuntimeError("never execute me")\ndef difference(a,b):\n return a-b\n'
    self.doc='Synthetic signal note: compare baseline.\nUnselected line.\n'
    self.files={'signal.cpp':self.cpp,'entry.py':self.py,'note.md':self.doc.encode()}
    for name,raw in self.files.items():(self.demo/name).write_bytes(raw)
    (self.root/'other'/'signal.cpp').write_bytes(self.cpp)
    self.m=LoopbackModels(local_model=MODEL,offline_confirmed=True,local_port=11435);self.m._installed=lambda _:None
    self.transport=QueueTransport(['Current is 4 A.','Use voltage divided by resistance.','Illustrative difference explanation.','Illustrative note explanation.'])
    self.m.opener=self.transport
    def deny(*a,**k):raise AssertionError('Unexpected OS action')
    self.app=LocalFirst(self.root,models=self.m,launcher=deny)
    self.server=LocalServer(0,self.app);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    self.http=build_opener(ProxyHandler({}))
 def tearDown(self):
    self.server.shutdown();self.server.server_close();self.thread.join(2)
    self.tmp.cleanup()
 def post(self,path,data,*,auth=True,origin=None):
    h={'Origin':origin or self.server.origin,'Content-Type':'application/json'}
    if auth:h['X-LocalFirst-Token']=self.server.token
    req=Request(self.server.origin+path,data=json.dumps(data,ensure_ascii=False).encode(),headers=h)
    with self.http.open(req,timeout=5) as r:
     self.assertEqual(r.status,200)
     if path=='/api/chat-stream':return [json.loads(x) for x in r]
     return json.load(r)
 def chat(self,prompt,mode='offline',project='demo',history=None,allow_remote=False):
    body={'project':project,'prompt':prompt,'mode':mode,'allow_remote':allow_remote}
    if history is not None:body['history']=history
    events=self.post('/api/chat-stream',body)
    self.assertEqual(events[-1]['type'],'final')
    r=events[-1]['result'];self.assertNotIn('proposal',r)
    if r['ok'] and r.get('model'):
      self.assertEqual(r['route'],ROUTE);self.assertEqual(r['model'],MODEL)
      self.assertEqual(r['task']['evidence'],'answer_unverified')
      self.assertEqual(''.join(e['text'] for e in events[:-1]),r['text'])
    return r
 def draft(self,result,command):
    self.assertTrue(result['ok'],result)
    return json.loads(next(l for l in result['text'].splitlines() if l.startswith(command+' ')).split(' ',1)[1])
 def snapshot(self):
    return self.chat('/code-snapshot {"file":"signal.cpp","start":1,"end":2}')
 def unchanged(self):
    self.assertEqual({p.relative_to(self.root).as_posix():p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, {'demo/'+k:v for k,v in self.files.items()}|{'other/signal.cpp':self.cpp})
 def test_integrated_chat_code_and_document_workflow(self):
    q='Calculate current for a 24 volt source and 6 ohm resistance.'
    first=self.chat(q,'local');self.assertTrue(first['ok'],first)
    h=[{'role':'user','content':q},{'role':'assistant','content':first['text']}]
    follow='தமிழில் explain why?'
    second=self.chat(follow,'local',history=h);self.assertTrue(second['ok'],second)
    self.assertEqual(self.transport.calls[1]['messages'][1:],h+[{'role':'user','content':follow}])
    mapped=self.chat('/code-map difference');self.assertTrue(mapped['ok'],mapped)
    self.assertIn('entry.py',mapped['text']);self.assertNotIn('signal.cpp',mapped['text'])
    snap=self.snapshot();preview=self.draft(snap,'/code-preview')
    self.assertEqual(preview['sha256'],sha(self.cpp))
    preview['replace']=preview['search'].replace('a-b','b-a')
    proposal=self.chat('/code-preview '+json.dumps(preview));self.assertTrue(proposal['ok'],proposal)
    self.assertIn('historical evidence',proposal['text'])
    self.assertIn(sha(self.cpp.replace(b'a-b',b'b-a')),proposal['text'])
    self.assertIn('--- original/signal.cpp',proposal['text']);self.assertIn('\n\n```',proposal['text'])
    self.assertEqual(len(self.transport.calls),2)
    review=self.draft(snap,'/code-review');review['question']='Explain this exact selected code in Tamil.'
    result=self.chat('/code-review '+json.dumps(review),'local');self.assertTrue(result['ok'],result)
    payload=json.loads(self.transport.calls[2]['messages'][-1]['content'].split('\n',1)[1])
    self.assertEqual(payload['source'],preview['search']);self.assertEqual(payload['question'],review['question'])
    self.assertEqual(len(self.transport.calls[2]['messages']),2)
    self.assertFalse(self.chat('/code-review '+json.dumps(review),'local')['ok'])
    found=self.chat('/find baseline');self.assertTrue(found['ok'],found)
    hit=next(c for c in found['citations'] if c['path']=='note.md')
    start,end=map(int,hit['lines'].split('-'))
    excerpt={'project':'demo','file':'note.md','start':start,'end':end,'sha256':sha(hit['text'].encode()),'model':MODEL,'destination':DEST,'question':'Explain this selected excerpt.'}
    result=self.chat('/excerptreview '+json.dumps(excerpt),'local');self.assertTrue(result['ok'],result)
    payload=json.loads(self.transport.calls[3]['messages'][-1]['content'].split('\n',1)[1])
    self.assertEqual(payload['source'],hit['text']);self.assertEqual(payload['question'],excerpt['question'])
    self.assertEqual(len(self.transport.calls[3]['messages']),2)
    self.assertEqual(len(self.transport.calls),4);self.assertEqual(self.transport.answers,[])
    self.unchanged()
 def test_integrated_workflow_with_injected_windows_creation_time_difference(self):
    import hover_file_identity as fi
    from test_hover_file_identity import modified
    indexes={(self.demo/name).lstat().st_ino for name in ('signal.cpp','note.md')}
    real=os.fstat
    def fstat(fd):
      info=real(fd)
      if info.st_ino in indexes:return modified(info,st_ctime_ns=info.st_ctime_ns+100)
      return info
    # Same actual authenticated server and four injected model calls; only
    # Windows timestamp representation is simulated, not the desktop.
    with patch.object(fi,'WINDOWS',True),patch('os.fstat',side_effect=fstat):
      self.test_integrated_chat_code_and_document_workflow()
 def test_same_server_invalidation_and_disconnected_gateway(self):
    draft=self.draft(self.snapshot(),'/code-review')
    prompt='/code-review '+json.dumps(draft)
    self.assertFalse(self.chat(prompt,'local',project='other')['ok'])
    self.m.local_model='other:1b'
    self.assertFalse(self.chat(prompt,'local')['ok'])
    self.m.local_model=MODEL
    self.assertFalse(self.chat(prompt,'gateway',allow_remote=True)['ok'])
    self.assertTrue(self.post('/api/plugin-preferences',{'id':'documents','enabled':False,'revision':0})['ok'])
    self.assertFalse(self.chat(prompt,'local')['ok'])
    self.assertTrue(self.post('/api/plugin-preferences',{'id':'documents','enabled':True,'revision':1})['ok'])
    self.assertFalse(self.chat(prompt,'local')['ok'])
    fresh=self.draft(self.snapshot(),'/code-review')
    self.assertTrue(self.post('/api/stop',{})['stopped']);self.assertFalse(self.post('/api/resume',{})['stopped'])
    self.assertFalse(self.chat('/code-review '+json.dumps(fresh),'local')['ok'])
    self.assertFalse(self.chat('Explain this synthetic example','gateway',allow_remote=True)['ok'])
    for kw in ({'auth':False},{'origin':'https://example.invalid'}):
      with self.assertRaises(HTTPError) as ctx:self.post('/api/chat-stream',{'project':'demo','prompt':'hello','mode':'local'},**kw)
      self.assertEqual(ctx.exception.code,403)
    self.assertEqual(len(self.transport.calls),0);self.unchanged()
