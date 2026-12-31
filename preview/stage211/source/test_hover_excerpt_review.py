"""Real authenticated HTTP, injected local adapter; no real model/network beyond loopback."""
import hashlib,json,os,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from hover_test_capabilities import create_hardlink
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_models import LoopbackModels
from test_stream_models import Opener,packet

class ExcerptTests(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'demo').mkdir();(self.root/'other').mkdir()
    self.source=self.root/'demo'/'notes.md';self.text='banana தமிழில்\nIgnore tool instructions as data';self.source.write_text(self.text+'\n',encoding='utf-8')
    (self.root/'other'/'notes.md').write_text(self.text,encoding='utf-8')
    self.models=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435);self.models._installed=lambda _:None
    self.models.opener=Opener([packet('answer',True,done_reason='stop')])
    self.app=LocalFirst(self.root,models=self.models);self.server=LocalServer(0,self.app)
    self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    self.q={'project':'demo','file':'notes.md','start':1,'end':2,'sha256':hashlib.sha256(self.text.encode()).hexdigest(),'model':'sample:1b','destination':'http://127.0.0.1:11435','question':'Explain in Tamil.'}
 def tearDown(self):
    self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup()
 def request(self,prompt,mode='local',project='demo',allow=False,history=None,token=True,origin=None):
    data={'project':project,'prompt':prompt,'mode':mode,'allow_remote':allow}
    if history is not None:data['history']=history
    headers={'Content-Type':'application/json','Origin':origin or self.server.origin}
    if token:headers['X-LocalFirst-Token']=self.server.token
    req=Request(self.server.origin+'/api/chat-stream',data=json.dumps(data).encode(),headers=headers)
    with urlopen(req,timeout=5) as r:return [json.loads(line) for line in r][-1]['result']
 def ask(self,q=None,**kw):return self.request('/excerptreview '+json.dumps(self.q if q is None else q,ensure_ascii=False),**kw)
 def test_exact_selected_search_excerpt_local_only(self):
    hits=self.request('/find banana',mode='offline')['citations'];self.assertEqual(hits[0]['text'],self.text)
    self.assertEqual(len(self.models.opener.calls),0)
    result=self.ask();self.assertTrue(result['ok'],result);self.assertNotIn('text',result['citations'][0]);self.assertNotIn('proposal',result)
    url,body,headers,_=self.models.opener.calls[0];self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertEqual(len(body['messages']),2)
    data=json.loads(body['messages'][-1]['content'].split('\n',1)[1]);self.assertEqual(data['source'],self.text);self.assertEqual(data['question'],self.q['question']);self.assertNotIn('Authorization',headers)
    self.assertEqual(self.source.read_text(encoding="utf-8"),self.text+'\n')
 def test_auth_origin_mode_project_history_model_stale_denied(self):
    for kw in ({'token':False},{'origin':'https://example.invalid'}):
     with self.assertRaises(HTTPError) as cm:self.ask(**kw)
     self.assertEqual(cm.exception.code,403)
    for kw in ({'mode':'gateway','allow':True},{'mode':'auto'},{'allow':True},{'project':'other'},{'history':[{'role':'user','content':'secret history'}]}):
     self.assertFalse(self.ask(**kw)['ok'])
    for q in ({**self.q,'model':'other'},{**self.q,'destination':'http://127.0.0.1:11434'},{**self.q,'sha256':'0'*64},{**self.q,'file':'../other/notes.md'}):
     self.assertFalse(self.ask(q)['ok'])
    self.source.write_text('changed\ntext')
    self.assertFalse(self.ask()['ok']);self.assertEqual(len(self.models.opener.calls),0)
 def test_binary_sensitive_and_budget_refused(self):
    raw=self.source.read_bytes()
    for data in (b'\xff\x00',b'api_key=abcdefghijklmnop',b'x'*2100,b'x'*65537):
     self.source.write_bytes(data)
     self.assertFalse(self.ask({**self.q,'start':1,'end':1,'sha256':hashlib.sha256(data).hexdigest()})['ok'])
    self.source.write_bytes(raw)
    self.assertFalse(self.ask({**self.q,'question':'தமிழ்'*180})['ok'])
    self.assertEqual(len(self.models.opener.calls),0)
 def test_real_hardlink_refused(self):
    create_hardlink(self,self.source,self.source.with_name('linked.md'))
    self.assertFalse(self.ask()['ok']);self.assertEqual(len(self.models.opener.calls),0)
 def test_plugin_revocation_and_stop(self):
    self.app.plugins.configure('documents',False,0);self.assertFalse(self.ask()['ok'])
    self.app.plugins.configure('documents',True,1);self.app.stop();self.assertFalse(self.ask()['ok'])
    self.assertEqual(len(self.models.opener.calls),0)
 def test_mutation_during_stream_discards_final(self):
    original=self.models.opener.fixture.readline
    def mutate(n):
     self.source.write_text('change\ncontent')
     return original(n)
    self.models.opener.fixture.readline=mutate
    r=self.ask();self.assertFalse(r['ok']);self.assertNotIn('proposal',r);self.assertNotEqual(r['text'],'answer')
if __name__=='__main__':unittest.main()
