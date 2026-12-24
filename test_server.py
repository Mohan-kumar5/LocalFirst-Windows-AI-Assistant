import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class ServerTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.tmp=tempfile.TemporaryDirectory();root=Path(cls.tmp.name);(root/'demo'/'notes').mkdir(parents=True)
    (root/'demo'/'data.md').write_text('copper 3 feeder demo',encoding='utf-8')
    cls.app=LocalFirst(root,FakeModels(),launcher=lambda a:'launched')
    cls.server=LocalServer(0,cls.app);cls.t=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.t.start()
 @classmethod
 def tearDownClass(cls):
    cls.server.shutdown();cls.server.server_close();cls.t.join(2);cls.tmp.cleanup()
 def call(self,path,body=None,token=True,origin=True,host=None):
    headers={}
    if token:headers['X-LocalFirst-Token']=self.server.token
    if origin:headers['Origin']=self.server.origin
    if host:headers['Host']=host
    if body is not None:headers['Content-Type']='application/json';data=json.dumps(body).encode()
    else:data=None
    try:
        with urlopen(Request(self.server.origin+path,data=data,headers=headers),timeout=5) as r:return r.status,r.read()
    except HTTPError as e:return e.code,e.read()
 def test_ui_html(self):
    status,body=self.call('/');self.assertEqual(status,200);self.assertIn(b'LocalFirst',body);self.assertNotIn(b'__SESSION_TOKEN__',body)
 def test_calc(self):
    status,body=self.call('/api/chat',{'project':'demo','prompt':'/calc 7*8'})
    self.assertEqual(json.loads(body)['text'],'56')
 def test_host(self):self.assertEqual(self.call('/',host='evil.invalid')[0],403)
 def test_missing_token(self):self.assertEqual(self.call('/api/status',token=False)[0],403)
 def test_cross_origin_post(self):
    self.assertEqual(self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'},origin=False)[0],403)
 def test_no_arbitrary_file(self):self.assertEqual(self.call('/LICENSE')[0],404)
 def test_api_workflow(self):
    _,b=self.call('/api/chat',{'project':'demo','prompt':'/note API-Test | synthetic content'});p=json.loads(b)['proposal']
    _,b=self.call('/api/approval',{'project':'demo','id':p['id'],'digest':p['digest'],'approve':True});self.assertTrue(json.loads(b)['ok'])
    _,b=self.call('/api/approval',{'project':'demo','id':p['id'],'digest':p['digest'],'approve':True});self.assertFalse(json.loads(b)['ok'])
 def test_stop_resume(self):
    self.call('/api/stop',{});_,b=self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'});self.assertFalse(json.loads(b)['ok'])
    self.call('/api/resume',{});_,b=self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'});self.assertTrue(json.loads(b)['ok'])
if __name__=="__main__":unittest.main()

