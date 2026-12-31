"""Actual scoped CSV tool, generated samples and authenticated HTTP only."""
import hashlib,json,os,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_workspace import Workspace
from localfirst_jobs import summarize_csv
from localfirst_policy import PolicyError
from test_core import FakeModels
class CSVSummary(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'demo';self.project.mkdir()
        self.csv=self.project/'samples.csv';self.raw=b'sample,voltage,current\n1,-24,2\n2,24,3\n3,-24,4\n4,24,5\n';self.csv.write_bytes(self.raw)
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
        self.command='/csv-summary '+json.dumps({'file':'samples.csv','column':'voltage'})
    def tearDown(self):self.temp.cleanup()
    def test_actual_authenticated_http_exact_summary_no_model_or_write(self):
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                body={'project':'demo','prompt':self.command,'mode':'gateway','allow_remote':True}
                req=Request(server.origin+'/api/chat-stream',data=json.dumps(body).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                with build_opener(ProxyHandler({})).open(req,timeout=5) as response:
                    self.assertEqual(response.status,200);events=[json.loads(line) for line in response]
                self.assertEqual(len(events),1);r=events[0]['result'];self.assertTrue(r['ok'],r);self.assertEqual(r['route'],'local CSV sample summary')
                for text in ('Data rows: 4','Minimum: -24','Maximum: 24','Mean: 0','Median: 0','Peak-to-peak: 48','Maximum absolute sample: 24','Sample RMS (includes DC): 24',hashlib.sha256(self.raw).hexdigest()):
                    self.assertIn(text,r['text'])
                self.assertEqual(self.models.calls,[]);self.assertEqual(self.csv.read_bytes(),self.raw);self.assertEqual(list(self.project.iterdir()),[self.csv])
                print(json.dumps({'synthetic_csv':True,'actual_authenticated_http':200,'route':r['route'],'exact_result':r['text'],'latency_ms':r.get('latency_ms'),'model_calls':0,'bytes_unchanged':True}))
            finally:server.shutdown();thread.join(2)
    def test_irrational_rms_and_median(self):
        self.csv.write_text('v\n3\n4\n',encoding='utf-8')
        r=self.app.chat('demo','/csv-summary {"file":"samples.csv","column":"v"}')
        self.assertTrue(r['ok'],r);self.assertIn('Median: 3.5',r['text']);self.assertIn('Sample RMS (includes DC): approximately 3.5355339',r['text'])
    def test_malformed_unknown_and_no_fallback(self):
        for raw in ('v,v\n1,2\n','v\n=1+2\n','v\nNaN\n','v\n','v\n1,2\n','v\n1\n\n','v\n1e999\n'):
            self.csv.write_text(raw,encoding='utf-8')
            self.assertFalse(self.app.chat('demo','/csv-summary {"file":"samples.csv","column":"v"}','auto',True)['ok'],raw)
        self.assertEqual(self.models.calls,[])
        self.csv.write_bytes(self.raw)
        for payload in ('{"file":"../samples.csv","column":"voltage"}','{"file":"samples.csv","column":"voltage","formula":"x"}','{"file":"samples.csv","column":"missing"}','{"file":"samples.csv","file":"other.csv","column":"voltage"}'):
            self.assertFalse(self.app.chat('demo','/csv-summary '+payload,'gateway',True)['ok'])
        self.assertEqual(self.models.calls,[])
    def test_link_guards_and_change_and_cancel(self):
        copy=self.project/'linked.csv'
        try:os.link(self.csv,copy)
        except (OSError,NotImplementedError):pass
        else:
            self.assertFalse(self.app.chat('demo',self.command)['ok']);copy.unlink()
        import hover_code_preview
        original=hover_code_preview._read_file
        calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            v=original(*args,**kwargs);calls+=1
            if calls==1:self.csv.write_bytes(self.raw+b'5,24,6\n')
            return v
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
            self.assertFalse(self.app.chat('demo',self.command)['ok'])
        self.assertEqual(calls,2)
        with self.assertRaises(PolicyError):
            summarize_csv(json.dumps({'file':'samples.csv','column':'voltage'}),Workspace(self.project),should_continue=lambda:False)
        self.app.stop();self.assertFalse(self.app.chat('demo',self.command)['ok'])
        self.assertEqual(self.models.calls,[])
    def test_plugin_disabled_refuses(self):
        self.app.plugins.configure('verification',False,0)
        self.assertFalse(self.app.chat('demo',self.command,'gateway',True)['ok']);self.assertEqual(self.models.calls,[])
if __name__=='__main__':unittest.main()
