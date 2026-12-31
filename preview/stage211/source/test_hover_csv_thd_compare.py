"""Actual authenticated local before/after harmonic CSV comparison."""
import hashlib,json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
class CSVTHDCompare(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'demo';self.project.mkdir()
        self.before=self.project/'before.csv';self.after=self.project/'after.csv'
        self.base=b'order,current_rms_a\n1,10\n5,3\n7,4\n';self.changed=b'order,current_rms_a\n1,10\n5,0.6\n7,0.8\n'
        self.before.write_bytes(self.base);self.after.write_bytes(self.changed)
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
        self.cmd='/csv-thd {"before_file":"before.csv","after_file":"after.csv","orders":[5,7]}'
    def tearDown(self):self.temp.cleanup()
    def test_actual_authenticated_comparison_and_revised_source(self):
        cases=[(self.changed,10,40,80),(b'order,current_rms_a\n1,10\n5,1.5\n7,2\n',25,25,50)]
        proofs=[]
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for raw,after,delta,relative in cases:
                    self.after.write_bytes(raw)
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':self.cmd,'mode':'gateway','allow_remote':True}).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=5) as response:
                        self.assertEqual(response.status,200);events=[json.loads(line) for line in response]
                    self.assertEqual(len(events),1);r=events[0]['result'];self.assertTrue(r['ok'],r)
                    for phrase in ('Before · Limited-order current THD: 50 %',f'After · Limited-order current THD: {after} %',f'Before minus after: {delta} percentage points.',f'Relative reduction versus before: {relative} %.',hashlib.sha256(self.base).hexdigest(),hashlib.sha256(raw).hexdigest(),'sequential, not simultaneous'):
                        self.assertIn(phrase,r['text'])
                    self.assertEqual(self.before.read_bytes(),self.base);self.assertEqual(self.after.read_bytes(),raw)
                    proofs.append({'http':200,'result':r['text'],'latency_ms':r.get('latency_ms'),'both_files_unchanged':True})
                self.assertEqual(self.models.calls,[]);self.assertEqual(set(self.project.iterdir()),{self.before,self.after})
                print(json.dumps({'generated_input_only':True,'cases':proofs,'model_calls':0,'physical_validation':False}))
            finally:server.shutdown();thread.join(2)
    def test_changed_either_source_rejected_after_pair_calculation(self):
        import hover_code_preview
        original=hover_code_preview._read_file
        for file in (self.before,self.after):
            self.before.write_bytes(self.base);self.after.write_bytes(self.changed);calls=0
            def mutate(*args,**kwargs):
                nonlocal calls
                v=original(*args,**kwargs);calls+=1
                if calls==2:file.write_bytes(b'order,current_rms_a\n1,10\n5,1.5\n7,2\n')
                return v
            with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
                r=self.app.chat('demo',self.cmd)
                self.assertFalse(r['ok'],r);self.assertNotIn('percentage points',r['text'])
            self.assertGreaterEqual(calls,3)
    def test_same_file_extra_fields_mismatched_order_and_no_fallback(self):
        for raw in ('{"before_file":"before.csv","after_file":"before.csv","orders":[5,7]}','{"before_file":"before.csv","after_file":"../other.csv","orders":[5,7]}','{"before_file":"before.csv","after_file":"after.csv","orders":[5,9]}','{"before_file":"before.csv","after_file":"after.csv","orders":[5,7],"assume":true}'):
            self.assertFalse(self.app.chat('demo','/csv-thd '+raw,'gateway',True)['ok'])
        self.assertEqual(self.models.calls,[])
    def test_zero_baseline_different_fundamental_and_increase(self):
        self.before.write_text('order,current_rms_a\n1,10\n5,0\n7,0\n',encoding='utf-8')
        self.after.write_text('order,current_rms_a\n1,20\n5,3\n7,4\n',encoding='utf-8')
        r=self.app.chat('demo',self.cmd);self.assertTrue(r['ok'],r)
        for part in ('THD increased','Before minus after: -25 percentage points.','Relative reduction undefined','Fundamental RMS currents differ'):
            self.assertIn(part,r['text'])
    def test_same_distortion_irrational_and_stop(self):
        raw=b'order,current_rms_a\n1,10\n5,1\n7,1\n';self.before.write_bytes(raw);self.after.write_bytes(raw)
        r=self.app.chat('demo',self.cmd);self.assertTrue(r['ok'],r);self.assertIn('THD unchanged',r['text']);self.assertIn('approximately',r['text'])
        self.app.stop();self.assertFalse(self.app.chat('demo',self.cmd)['ok']);self.assertEqual(self.models.calls,[])
if __name__=='__main__':unittest.main()
