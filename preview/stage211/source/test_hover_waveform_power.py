"""Actual authenticated CSV sample power calculation; generated inputs only."""
import hashlib,json,math,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

HEADER='time_s,voltage_v,current_a\n'
COMMAND='/csv-wavepower {"file":"waveform.csv"}'
def waveform(v,i):
    return (HEADER+''.join(f'{n/1000:.3f},{x:.15g},{y:.15g}\n' for n,(x,y) in enumerate(zip(v,i)))).encode()

class WaveformPower(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.project=self.root/'demo';self.project.mkdir();self.file=self.project/'waveform.csv'
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def test_actual_authenticated_analytical_waveforms(self):
        # Uniform integer-index sample sets; exact square and quarter-cycle cases,
        # and 64 samples of analytic orthogonal sinusoids at k=1 and k=3.
        t=[2*math.pi*n/64 for n in range(64)]
        cases=[
          ("in-phase",waveform([24,-24]*4,[2,-2]*4),(24,2,48,48,1)),
          ("quarter-cycle",waveform([2,0,-2,0]*2,[0,1,0,-1]*2),(math.sqrt(2),math.sqrt(.5),0,1,0)),
          ("lagging",waveform([2,0,-2,0]*2,[1,1,-1,-1]*2),(math.sqrt(2),1,1,math.sqrt(2),1/math.sqrt(2))),
          ("harmonic-current",waveform([120*math.sqrt(2)*math.sin(x) for x in t],[math.sqrt(2)*(3*math.sin(x)+4*math.sin(3*x)) for x in t]),(120,5,360,600,.6)),
          ("reverse-reference",waveform([24,-24]*4,[-2,2]*4),(24,2,-48,48,-1)),
        ]
        proofs=[]
        with LocalServer(0,self.app) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            try:
                for name,raw,expected in cases:
                    self.file.write_bytes(raw)
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':COMMAND,'mode':'offline','allow_remote':False}).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=7) as r:
                        self.assertEqual(r.status,200);result=[json.loads(x) for x in r][-1]['result']
                    self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local synchronized waveform power')
                    text=result['text'];labels=['Sample voltage RMS','Sample current RMS','Mean instantaneous active power','Sample apparent power','Signed true sample PF = P/S']
                    numbers=[]
                    for label,want in zip(labels,expected):
                        val=float(re.search(re.escape(label)+r': (?:approximately )?([+-]?[0-9.]+(?:[Ee][+-]?[0-9]+)?)(?: [VAW]|\.$)',text,re.M).group(1).rstrip('.'))
                        self.assertAlmostEqual(val,want,places=10);numbers.append(val)
                    self.assertIn(hashlib.sha256(raw).hexdigest(),text)
                    self.assertEqual(self.file.read_bytes(),raw);self.assertEqual(set(self.project.iterdir()),{self.file})
                    proofs.append({'fixture':name,'analytical_ground_truth':expected,'server_result':numbers,'raw_sha256':hashlib.sha256(raw).hexdigest(),'latency_ms':result.get('latency_ms')})
            finally:server.shutdown();th.join(2)
        print(json.dumps({'actual_authenticated_http':True,'generated_waveform_only':True,'proofs':proofs,'model_requests':0,'physical_validation':False}))
    def test_strict_bad_input_units_time_nan_zero_and_route(self):
        invalid=[
         HEADER+'0,1,1\n0,1,1\n',HEADER+'1,1,1\n0,1,1\n',
         HEADER+'0,1,1\n0.001,2,2\n0.004,3,3\n',
         'time_ms,voltage_v,current_a\n0,1,2\n1,2,3\n',
         'time_s,voltage_v,current_ma\n0,1,2\n1,2,3\n',
         HEADER+'0,NaN,1\n1,1,1\n',HEADER+'0,inf,1\n1,1,1\n',
         HEADER+'0,1,1\n',HEADER+'0,0,1\n1,0,1\n',
         HEADER+'0,1,0\n1,1,0\n',HEADER+'0,1,1\n1,1\n',
         HEADER+'0,1,1,2\n1,1,1,3\n',HEADER+'0,1000000001,1\n1,1,1\n',
        ]
        for raw in invalid:
            self.file.write_text(raw,encoding='utf-8');self.assertFalse(self.app.chat('demo',COMMAND)['ok'],raw)
        self.file.write_bytes(waveform([1,-1],[1,-1]))
        for cmd in ('/csv-wavepower {"file":"../waveform.csv"}','/csv-wavepower {"file":"waveform.csv","units":"A"}','/csv-wavepower {"file":"waveform.csv","file":"other.csv"}','/csv-wavepower {"file":"waveform.txt"}'):
            self.assertFalse(self.app.chat('demo',cmd)['ok'])
        self.assertFalse(self.app.chat('demo',COMMAND,'gateway',True)['ok'])
        self.assertFalse(self.app.chat('demo',COMMAND,'local',False)['ok'])
        self.assertFalse(self.app.chat('demo',COMMAND,'offline',True)['ok'])
    def test_exact_readback_and_stop(self):
        import hover_code_preview
        original=hover_code_preview._read_file;raw=waveform([24,-24],[2,-2]);self.file.write_bytes(raw);calls=0
        def mutate(*a,**kw):
            nonlocal calls
            v=original(*a,**kw);calls+=1
            if calls==1:self.file.write_bytes(waveform([12,-12],[2,-2]))
            return v
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
            self.assertFalse(self.app.chat('demo',COMMAND)['ok'])
        self.assertGreaterEqual(calls,2);self.file.write_bytes(raw)
        def stop(*a,**kw):
            v=original(*a,**kw);self.app.stop();return v
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):
            result=self.app.chat('demo',COMMAND);self.assertFalse(result['ok']);self.assertNotIn('Signed true sample PF',result['text'])
        self.app.resume();self.assertTrue(self.app.chat('demo',COMMAND)['ok'])
    def test_scope_and_link_refused(self):
        raw=waveform([1,-1],[1,-1]);outside=self.root/'waveform.csv';outside.write_bytes(raw)
        try:self.file.symlink_to(outside)
        except (OSError,NotImplementedError):self.skipTest("Symlink capability unavailable")
        self.assertFalse(self.app.chat('demo',COMMAND)['ok']);self.assertEqual(outside.read_bytes(),raw)
if __name__=='__main__':unittest.main()
