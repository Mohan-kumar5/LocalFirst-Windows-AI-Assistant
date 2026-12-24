import tempfile,time,unittest
from pathlib import Path
from localfirst_policy import *

class PolicyTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'notes').mkdir()
    (self.root/'hello.md').write_text('sample content',encoding='utf-8')
 def tearDown(self):self.tmp.cleanup()
 def test_path(self):self.assertEqual(read_text(self.root,'hello.md'),'sample content')
 def test_traversal(self):
    for p in ('../hello.md','/hello.md','C:/Windows/a.txt','a\\b.txt','notes/../../other','notes//a.md','.env','private/info.md','COM1.txt','name.'):
        with self.subTest(path=p),self.assertRaises(PolicyError):safe_segments(p)
 def test_secret_content(self):
    (self.root/'data.txt').write_text('api_key: sk-fakeEXAMPLE123456789012345')
    with self.assertRaises(PolicyError):read_text(self.root,'data.txt')
 def test_size_limit(self):
    (self.root/'big.txt').write_text('x'*100)
    with self.assertRaises(PolicyError):read_text(self.root,'big.txt',50)
 def test_binary_and_filetype(self):
    (self.root/'raw.txt').write_bytes(b'\0x')
    (self.root/'data.exe').write_bytes(b'x')
    for n in ('raw.txt','data.exe'):
        with self.assertRaises(PolicyError):read_text(self.root,n)
 def test_symlink(self):
    p=self.root/'linked.md'
    try:p.symlink_to(self.root/'hello.md')
    except OSError:self.skipTest("Symlink privilege unavailable")
    with self.assertRaises(PolicyError):read_text(self.root,'linked.md')
 def test_write_once(self):
    rel=write_new_note(self.root,'Plan','First')
    self.assertEqual(rel,'notes/Plan.md')
    with self.assertRaises(FileExistsError):write_new_note(self.root,'Plan','Second')
    self.assertEqual((self.root/'notes'/'Plan.md').read_text(),'First\n')
 def test_approval_exact_and_once(self):
    a=ApprovalStore();p=a.propose('p','new_note',{'title':'safe','body':'A'})
    with self.assertRaises(PolicyError):a.take(p.id,'other',True,p.digest)
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,'bad')
    self.assertEqual(a.take(p.id,'p',True,p.digest).payload['body'],'A')
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,p.digest)
 def test_approval_denied(self):
    a=ApprovalStore();p=a.propose('p','open_app',{'app':'notepad'})
    self.assertIsNone(a.take(p.id,'p',False,p.digest))
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,p.digest)
 def test_expiry(self):
    a=ApprovalStore(ttl=0);p=a.propose('p','open_app',{'app':'notepad'})
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,p.digest)
 def test_stop_revokes(self):
    a=ApprovalStore();p=a.propose('p','open_app',{'app':'notepad'});a.stop()
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,p.digest)
    a.resume()
    with self.assertRaises(PolicyError):a.take(p.id,'p',True,p.digest)
 def test_calculator(self):
    self.assertEqual(calculate('19*23'),437)
    self.assertEqual(calculate('-2**3+10/2'),-3)
 def test_no_code_eval(self):
    for expr in ("__import__('os')",'open("secret")','[1,2]','3**99999','2/0','True','1j','1e999'):
        with self.subTest(expr=expr),self.assertRaises(PolicyError):calculate(expr)
if __name__=="__main__":unittest.main()

