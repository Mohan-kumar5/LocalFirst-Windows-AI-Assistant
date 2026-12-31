"""Deterministic limited-order current THD from synthetic RMS CSV."""
import hashlib,json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_jobs import summarize_current_thd
from localfirst_workspace import Workspace
from localfirst_policy import PolicyError
from test_core import FakeModels
class CSVTHD(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'demo';self.project.mkdir()
        self.csv=self.project/'harmonics.csv';self.initial=b'order,current_rms_a\n1,10\n5,3\n7,4\n';self.csv.write_bytes(self.initial)
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
        self.command='/csv-thd {"file":"harmonics.csv","orders":[5,7]}'
    def tearDown(self):self.temp.cleanup()
    def test_actual_authenticated_http_three_generated_cases(self):
        cases=[(self.initial,50),(b'order,current_rms_a\n1,10\n5,0.6\n7,0.8\n',10),(b'order,current_rms_a\n1,10\n5,1.5\n7,2\n',25)]
        proofs=[]
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for raw,expected in cases:
                    self.csv.write_bytes(raw)
                    body={'project':'demo','prompt':self.command,'mode':'gateway','allow_remote':True}
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps(body).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=5) as response:
                        self.assertEqual(response.status,200);events=[json.loads(line) for line in response]
                    self.assertEqual(len(events),1);r=events[0]['result'];self.assertTrue(r['ok'],r);self.assertEqual(r['route'],'local limited-order current THD')
                    self.assertIn(f'Limited-order current THD: {expected} %',r['text'])
                    self.assertIn(hashlib.sha256(raw).hexdigest(),r['text']);self.assertIn('unlisted orders are unknown, not zero',r['text'])
                    self.assertEqual(self.csv.read_bytes(),raw);self.assertEqual(list(self.project.iterdir()),[self.csv])
                    proofs.append({'actual_authenticated_http':200,'expected_percent':expected,'result':r['text'],'latency_ms':r.get('latency_ms'),'file_unchanged':True})
                self.assertEqual(self.models.calls,[])
                print(json.dumps({'generated_rms_harmonics_only':True,'cases':proofs,'model_calls':0,'actual_grid_or_standard_validation':False}))
            finally:server.shutdown();thread.join(2)
    def test_invalid_units_order_negative_and_zero_fundamental_no_fallback(self):
        for raw in ('order,current_peak_a\n1,10\n5,3\n7,4\n','order,current_rms_v\n1,10\n5,3\n7,4\n','order,current_rms_a\n1,0\n5,3\n7,4\n','order,current_rms_a\n1,10\n5,-3\n7,4\n','order,current_rms_a\n1,10\n5,3\n5,4\n','order,current_rms_a\n1,10\n5,3\n','order,current_rms_a\n1,10\n5,3\n7,4\n9,1\n','order,current_rms_a\n1,10\n5.0,3\n7,4\n','order,current_rms_a\n1,10\n5,=3\n7,4\n'):
            self.csv.write_text(raw,encoding='utf-8');self.assertFalse(self.app.chat('demo',self.command,'gateway',True)['ok'],raw)
        self.csv.write_bytes(self.initial)
        for payload in ('{"file":"harmonics.csv","orders":[5,5]}','{"file":"harmonics.csv","orders":[0,5]}','{"file":"harmonics.csv","orders":[true,7]}','{"file":"harmonics.csv","orders":[1,5,7]}','{"file":"../harmonics.csv","orders":[5,7]}'):
            self.assertFalse(self.app.chat('demo','/csv-thd '+payload,'gateway',True)['ok'])
        self.assertEqual(self.models.calls,[])
    def test_file_edit_between_observations_fails(self):
        import hover_code_preview
        original=hover_code_preview._read_file;calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            v=original(*args,**kwargs);calls+=1
            if calls==1:self.csv.write_bytes(b'order,current_rms_a\n1,10\n5,1.5\n7,2\n')
            return v
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
            self.assertFalse(self.app.chat('demo',self.command)['ok'])
        self.assertEqual(calls,2);self.assertEqual(self.models.calls,[])
        self.assertIn('Limited-order current THD: 25 %',self.app.chat('demo',self.command)['text'])
    def test_irrational_and_zero_distortion(self):
        self.csv.write_text('order,current_rms_a\n1,10\n5,1\n7,1\n',encoding='utf-8')
        self.assertIn('Limited-order current THD: approximately 14.14213',self.app.chat('demo',self.command)['text'])
        self.csv.write_text('order,current_rms_a\n1,10\n5,0\n7,0\n',encoding='utf-8')
        self.assertIn('Limited-order current THD: 0 %',self.app.chat('demo',self.command)['text'])
    def test_stop_and_permission(self):
        with self.assertRaises(PolicyError):
            summarize_current_thd('{"file":"harmonics.csv","orders":[5,7]}',Workspace(self.project),should_continue=lambda:False)
        self.app.plugins.configure('verification',False,0);self.assertFalse(self.app.chat('demo',self.command,'gateway',True)['ok'])
        self.app.stop();self.assertFalse(self.app.chat('demo',self.command)['ok']);self.assertEqual(self.models.calls,[])
if __name__=='__main__':unittest.main()
