import tempfile,unittest
from pathlib import Path
from localfirst_core import LocalFirst
from localfirst_models import Reply,LoopbackModels,ModelError
from localfirst_web import check_url
from localfirst_policy import PolicyError

class FakeModels:
 def __init__(self):self.calls=[]
 def status(self):return {'offline':True,'local_available':True,'vision_available':True,'gateway_configured':True}
 def complete(self,prompt,mode,**kwargs):
    self.calls.append((prompt,mode,kwargs));return Reply('model reply',mode,1,'fake')
 def vision(self,frame,prompt):
    self.calls.append(('vision',prompt));return Reply('frame described','local vision only',2,'fake')

class CoreTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name)
    self.root=root; self.opened=[];self.models=FakeModels()
    for p in ('one','two'):(root/p/'notes').mkdir(parents=True)
    (root/'one'/'doc.md').write_text('banana project. தமிழ் ஆவணம்.',encoding='utf-8')
    (root/'two'/'doc.md').write_text('other project apple confidential text',encoding='utf-8')
    self.a=LocalFirst(root,self.models,launcher=lambda a:self.opened.append(a) or 'opened')
 def tearDown(self):self.tmp.cleanup()
 def test_retrieval_isolated(self):
    r=self.a.chat('one','/find banana');self.assertTrue(r['ok']);self.assertEqual(r['citations'][0]['path'],'doc.md')
    self.assertEqual(self.a.chat('two','/find banana')['citations'],[])
 def test_tamil(self):self.assertTrue(self.a.chat('one','/find தமிழ்')['citations'])
 def test_gateway_no_implicit_remote(self):
    self.assertFalse(self.a.chat('one','public prompt','gateway')['ok']);self.assertFalse(self.models.calls)
 def test_gateway_no_history_or_files(self):
    r=self.a.chat('one','public prompt','gateway',True,[{'role':'user','content':'private'}]);self.assertTrue(r['ok'])
    self.assertEqual(self.models.calls[-1],('public prompt','gateway',{'allow_remote':True}))
    r=self.a.chat('one','/find banana','gateway',True);self.assertTrue(r['ok']);self.assertEqual(len(self.models.calls),1)
 def test_local_rag(self):
    r=self.a.chat('one','/ask banana','local');self.assertTrue(r['ok'])
    self.assertIn('banana project',self.models.calls[-1][2]['context'])
 def test_no_retrieval_to_remote(self):
    r=self.a.chat('one','/ask banana','gateway',True);self.assertTrue(r['ok']);self.assertEqual(self.models.calls,[])
 def test_secret_not_sent(self):
    r=self.a.chat('one','password=abcdefghijklmnop','gateway',True);self.assertFalse(r['ok']);self.assertEqual(self.models.calls,[])
 def test_note_requires_approval(self):
    r=self.a.chat('one','/note Test | hello');p=r['proposal'];self.assertFalse((self.root/'one'/'notes'/'Test.md').exists())
    r=self.a.approve('one',p['id'],p['digest'],True);self.assertTrue(r['ok']);self.assertEqual((self.root/'one'/'notes'/'Test.md').read_text(),'hello\n')
    self.assertFalse(self.a.approve('one',p['id'],p['digest'],True)['ok'])
 def test_app_allowlist(self):
    self.assertFalse(self.a.chat('one','/open powershell')['ok']);self.assertEqual(self.opened,[])
    p=self.a.chat('one','/open calculator')['proposal'];self.assertEqual(self.opened,[])
    self.assertTrue(self.a.approve('one',p['id'],p['digest'],True)['ok']);self.assertEqual(self.opened,['calculator'])
 def test_stop(self):
    p=self.a.chat('one','/note X | hello')['proposal'];self.a.stop()
    self.assertFalse(self.a.approve('one',p['id'],p['digest'],True)['ok'])
    self.assertFalse(self.a.chat('one','/calc 2+2')['ok'])
    self.a.resume();self.assertFalse(self.a.approve('one',p['id'],p['digest'],True)['ok'])
 def test_browser_links(self):
    r=self.a.chat('one','/web weak grid & harmonics');self.assertIn('https://www.google.com/search?q=weak+grid+%26+harmonics',r['links'][0]['url'])
 def test_source_url_boundaries(self):
    self.assertEqual(check_url('https://docs.python.org/3/'),'https://docs.python.org/3/')
    for u in ('http://docs.python.org','https://127.0.0.1/','https://docs.python.org.evil.invalid/','https://docs.python.org@evil.invalid/','https://docs.python.org:80/','https://docs.python.org/?token=xyz'):
        with self.assertRaises(PolicyError):check_url(u)
 def test_vision_consent(self):
    self.assertFalse(self.a.vision('fake','describe',False)['ok']);self.assertEqual(self.models.calls,[])
    self.assertTrue(self.a.vision('fake','describe',True)['ok']);self.assertEqual(self.models.calls,[('vision','describe')])
 def test_no_transcript_in_audit(self):
    self.a.chat('one','/note X | sensitive sentence here')
    self.assertNotIn('sensitive sentence',str(self.a.audit))
 def test_model_output_not_executed(self):
    self.models.complete=lambda *a,**k:Reply('/open calculator','fake',1,'fake')
    r=self.a.chat('one','hello','local');self.assertTrue(r['ok']);self.assertEqual(self.opened,[])
    self.assertNotIn('proposal',r)
if __name__=="__main__":unittest.main()

