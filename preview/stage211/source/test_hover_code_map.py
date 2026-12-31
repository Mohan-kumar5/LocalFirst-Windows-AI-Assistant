import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen,build_opener,ProxyHandler
from urllib.error import HTTPError

from hover_code_map import build_code_map,MAX_OUTPUT
from localfirst_workspace import Workspace
from localfirst_policy import PolicyError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class CodeMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.demo=self.root/'demo'
        self.demo.mkdir()
        self.ws=Workspace(self.demo)
        self.write('engine.py','def calculate_power(x, *, unit="default-literal-should-not-leak"):\n    return x\n')
        self.write('main.py','from engine import calculate_power\ndef launch():\n    return calculate_power(1)\n')
        self.write('other.py','def unrelated():\n    return 1\n')
    def tearDown(self):self.tmp.cleanup()
    def write(self,name,body):
        p=self.demo/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(body,encoding='utf-8')
    def test_query_and_no_source_values(self):
        out=build_code_map(self.ws,'calculate power')
        self.assertIn('engine.py:1  def calculate_power(x, *, unit)',out)
        self.assertIn('main.py',out)
        self.assertNotIn('default-literal-should-not-leak',out)
        self.assertNotIn('return ',out)
        self.assertEqual(out,build_code_map(self.ws,'calculate power'))
    def test_mixed_language_and_methods(self):
        self.write('தமிழ்.py','class Battery:\n    async def charging(self, level, /, *options, **settings):\n        pass\n')
        r=build_code_map(self.ws,'Battery charging தமிழ்')
        self.assertIn('async def Battery.charging(self, level, /, *options, **settings)',r)
        self.assertIn('தமிழ்.py:2',r)
    def test_skips_no_execution_secrets_and_invalid(self):
        self.write('broken.py','def invalid(')
        self.write('private/hidden.py','def calculate_power_hidden(): pass')
        self.write('credentials.py','def calculate_power_credential(): pass')
        self.write('secret_content.py','def calculate_power_hidden(): pass')
        self.write('sensitive.py','password="ABCDEFGHIJKLMNOPQRSTUV"\ndef calculate_power_private(): pass')
        self.write('evil.py','raise RuntimeError("must never execute project source")\ndef calculate_power_allowed(): pass')
        self.write('outside.v','def calculate_power_verilog(): pass')
        result=build_code_map(self.ws,'calculate power')
        for text in ('broken.py','hidden.py','credentials.py','secret_content.py','sensitive.py','ABCDEFGHIJKLMNOPQRSTUV','outside.v'):
            self.assertNotIn(text,result)
        self.assertIn('evil.py:2',result)
    def test_symlink(self):
        outside=self.root/'outside.py'
        outside.write_text('def calculate_power_external(): pass')
        try:(self.demo/'linked.py').symlink_to(outside)
        except OSError:self.skipTest('Symlink permission unavailable')
        self.assertNotIn('calculate_power_external',build_code_map(self.ws,'calculate power'))
    def test_hardlink(self):
        import os
        outside=self.root/'outside.py'
        outside.write_text('def calculate_power_external(): pass')
        try:os.link(outside,self.demo/'linked.py')
        except OSError:self.skipTest('Hardlink permission unavailable')
        self.assertNotIn('calculate_power_external',build_code_map(self.ws,'calculate power'))
    def test_budget(self):
        for i in range(65):
            self.write(f'calculate_{i:03}.py',f'def calculate_{i}(a,b,c,d): pass\n')
        r=build_code_map(self.ws,'calculate')
        self.assertLessEqual(len(r),MAX_OUTPUT)
        self.assertIn('Scan limit reached',r)
        self.assertIn('Additional symbols omitted',r)
    def test_bad_query(self):
        for q in ('',' '*9,'x'*301,'password=ABCDEFGHIJKLMNOPQRSTUV'):
            with self.assertRaises(PolicyError):build_code_map(self.ws,q)
    def test_cancel_before_read(self):
        with patch.object(self.ws,'read',side_effect=AssertionError('must not read')):
            with self.assertRaisesRegex(PolicyError,'stopped'):build_code_map(self.ws,'power',should_continue=lambda:False)
    def test_changed_read_discarded(self):
        orig=self.ws.read
        def change(path):
            r=orig(path)
            if path=='engine.py':self.write(path,'def fresh_changed_power(): pass\n')
            return r
        with patch.object(self.ws,'read',side_effect=change):
            r=build_code_map(self.ws,'calculate power')
        self.assertNotIn('def calculate_power(',r)
        self.assertIn('skipped',r)
        self.assertIn('fresh_changed_power',build_code_map(self.ws,'fresh changed power'))
    def test_project_and_mode_and_plugin(self):
        other=self.root/'other'
        other.mkdir()
        (other/'x.py').write_text('def calculate_power_elsewhere(): pass')
        models=FakeModels()
        app=LocalFirst(self.root,models)
        for mode in ('offline','local','gateway','auto'):
            r=app.chat('demo','/code-map calculate power',mode,True)
            self.assertTrue(r['ok'])
            self.assertNotIn('elsewhere',r['text'])
        self.assertEqual(models.calls,[])
        app.plugins.configure('documents',False,0)
        self.assertFalse(app.chat('demo','/code-map calculate power')['ok'])
        app.plugins.configure('documents',True,1)
        app.approvals.stop()
        self.assertFalse(app.chat('demo','/code-map calculate power')['ok'])
    def test_http_auth_and_read_only(self):
        models=FakeModels()
        app=LocalFirst(self.root,models)
        before={p.name:p.read_bytes() for p in self.demo.glob('*.py')}
        svr=LocalServer(0,app)
        thread=threading.Thread(target=svr.serve_forever,daemon=True);thread.start()
        opener=build_opener(ProxyHandler({}))
        try:
            body=json.dumps({'project':'demo','prompt':'/code-map calculate power','mode':'gateway','allow_remote':True}).encode()
            def call(headers):
                try:
                    with opener.open(Request(svr.origin+'/api/chat',data=body,headers=headers),timeout=5) as r:return r.status,json.loads(r.read())
                except HTTPError as e:return e.code,json.loads(e.read())
            headers={'Content-Type':'application/json','Origin':svr.origin}
            self.assertEqual(call(headers)[0],403)
            headers['X-LocalFirst-Token']=svr.token
            status,r=call(headers)
            self.assertEqual(status,200);self.assertTrue(r['ok'])
            self.assertIn('engine.py:1',r['text'])
            self.assertFalse(models.calls)
            self.assertEqual(before,{p.name:p.read_bytes() for p in self.demo.glob('*.py')})
        finally:
            svr.shutdown();svr.server_close();thread.join(2)
