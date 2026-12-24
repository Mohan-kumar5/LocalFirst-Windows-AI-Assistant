import base64,unittest
from localfirst_models import LoopbackModels,ModelError
class TestModels(unittest.TestCase):
 def test_no_remote_default(self):
    with self.assertRaises(ModelError):LoopbackModels(key='test').complete('hello','gateway')
 def test_no_remote_file_context(self):
    with self.assertRaises(ModelError):LoopbackModels(key='test').complete('hello','gateway',allow_remote=True,context='private')
 def test_cloud_alias_denied(self):
    with self.assertRaises(ModelError):LoopbackModels._name('example:cloud')
 def test_offline_opt_in(self):
    m=LoopbackModels(local_model='test:1b',offline_confirmed=False)
    with self.assertRaises(ModelError):m.complete('hello','local')
 def test_arbitrary_url_denied(self):
    m=LoopbackModels()
    with self.assertRaises(ModelError):m._http('https://evil.invalid/')
 def test_jpeg_validation(self):
    m=LoopbackModels()
    for frame in ('not base64',base64.b64encode(b'not a jpeg').decode()):
        with self.assertRaises(ModelError):m.vision(frame,'what')
 def test_gateway_scope_and_payload(self):
    m=LoopbackModels(key='synthetic-not-a-real-key');calls=[]
    def fake(url,body,**kwargs):
        calls.append((url,body));return {'choices':[{'message':{'content':'OK'}}],'usage':{'completion_tokens':1}}
    # positional key from the actual method
    m._http=lambda url,body=None,key=None,timeout=None: {'data':[{'id':'maus-free'}]} if body is None else fake(url,body)
    r=m.complete('public synthetic prompt','gateway',allow_remote=True)
    self.assertEqual(r.text,'OK');self.assertEqual(calls[0][1]['model'],'maus-free')
    self.assertEqual(calls[0][1]['messages'][-1]['content'],'public synthetic prompt')
 def test_local_only_vision_payload(self):
    m=LoopbackModels(vision_model='vision:1b',offline_confirmed=True);m._installed=lambda model:None;calls=[]
    def fake(url,body):calls.append((url,body));return {'message':{'content':'blue rectangle'}}
    m._http=fake;frame=base64.b64encode(b'\xff\xd8\xfftest\xff\xd9').decode()
    r=m.vision(frame,'describe');self.assertEqual(r.text,'blue rectangle')
    self.assertEqual(calls[0][0],'http://127.0.0.1:11434/api/chat')
    self.assertEqual(calls[0][1]['messages'][-1]['images'],[frame])
    self.assertIs(calls[0][1]['think'],False)
if __name__=="__main__":unittest.main()


