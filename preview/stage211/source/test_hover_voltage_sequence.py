"""Analytical positive/negative/zero components injected as sampled CSV."""
import cmath,hashlib,json,math,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def samples(f,n,positive=230,negative=11.5,zero=4,dt=100):
    a=cmath.exp(2j*math.pi/3)
    p=positive*cmath.exp(.37j);q=negative*cmath.exp(-.8j);z=zero*cmath.exp(.62j)
    phasors=[p+q+z,a*a*p+a*q+z,a*p+a*a*q+z]
    rows=["time_s,phase_a_v,phase_b_v,phase_c_v"]
    for k in range(n):
        t=math.tau*f*k*dt/1_000_000
        v=[math.sqrt(2)*(c*cmath.exp(1j*t)).real+3+j+math.sqrt(2)*12*math.cos(5*t+j) for j,c in enumerate(phasors)]
        rows.append(f"{(100000+k*dt)/1_000_000:.6f},"+",".join(f"{x:.15g}" for x in v))
    return ("\n".join(rows)+"\n").encode()

class VoltageSequence(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.project=self.root/'demo';self.project.mkdir();self.file=self.project/'phases.csv'
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def cmd(self,f=50,**extra):return '/csv-sequences '+json.dumps(dict(file='phases.csv',fundamental_hz=f,**extra))
    def values(self,result,wants):
        self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local three-phase voltage sequence analysis')
        actual={}
        for label,want in wants.items():
            val=float(re.search(re.escape(label)+r': ([0-9.eE+-]+)',result['text']).group(1))
            self.assertAlmostEqual(val,want,places=7);actual[label]=val
        return actual
    def test_actual_authenticated_http(self):
        proofs=[]
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for f,n in [(50,200),(60,500)]:
                    raw=samples(f,n);self.file.write_bytes(raw);digest=hashlib.sha256(raw).hexdigest()
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':self.cmd(f,expected_sha256=digest),'mode':'offline','allow_remote':False}).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=7) as r:
                        self.assertEqual(r.status,200);result=[json.loads(x) for x in r][-1]['result']
                    actual=self.values(result,{'Positive sequence RMS':230,'Negative sequence RMS':11.5,'Zero sequence RMS':4,'Negative/positive ratio':5})
                    self.assertIn(digest,result['text']);self.assertEqual(self.file.read_bytes(),raw);self.assertEqual(set(self.project.iterdir()),{self.file})
                    proofs.append({'frequency':f,'rows':n,'sha256':digest,'actual':actual,'latency_ms':result.get('latency_ms')})
            finally:server.shutdown();thread.join(2)
        print(json.dumps({'actual_authenticated_http':True,'generated_only':True,'model_requests':0,'proofs':proofs}))
    def test_balanced_and_reverse_sequence(self):
        self.file.write_bytes(samples(50,200,positive=230,negative=0,zero=0))
        self.values(self.app.chat('demo',self.cmd()),{'Positive sequence RMS':230,'Negative sequence RMS':0,'Zero sequence RMS':0,'Negative/positive ratio':0})
        self.file.write_bytes(samples(50,200,positive=0,negative=120,zero=0))
        result=self.app.chat('demo',self.cmd())
        self.values(result,{'Positive sequence RMS':0,'Negative sequence RMS':120,'Zero sequence RMS':0})
        self.assertIn('Negative/positive ratio: undefined',result['text'])
    def test_zero_only_and_negligible_denominator(self):
        self.file.write_bytes(samples(50,200,positive=0,negative=0,zero=20))
        result=self.app.chat('demo',self.cmd())
        self.values(result,{'Positive sequence RMS':0,'Negative sequence RMS':0,'Zero sequence RMS':20})
        self.assertIn('Negative/positive ratio: undefined',result['text'])
    def test_refuse_noncoherent_malformed_units_and_remote(self):
        for raw in [samples(50,199),samples(50,20),samples(50,40,dt=5000),
                    samples(50,200).replace(b'phase_c_v',b'phase_c_mv',1),
                    samples(50,200).replace(b'0.100000,',b'0.100001,',1),b'time_s,phase_a_v,phase_b_v,phase_c_v\n0,NaN,1,2\n']:
            with self.subTest(data=hashlib.sha256(raw).hexdigest()):self.file.write_bytes(raw);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.file.write_bytes(samples(50,200))
        for cmd in [self.cmd(55),self.cmd(True),self.cmd(expected_sha256='0'*64),'/csv-sequences {"file":"../phases.csv","fundamental_hz":50}', '/csv-sequences {"file":"phases.csv","fundamental_hz":50,"fundamental_hz":60}']:
            self.assertFalse(self.app.chat('demo',cmd)['ok'])
        for mode,remote in [('local',False),('gateway',True),('offline',True)]:self.assertFalse(self.app.chat('demo',self.cmd(),mode,remote)['ok'])
    def test_readback_stop_and_plugin_switch(self):
        import hover_code_preview
        original=hover_code_preview._read_file;self.file.write_bytes(samples(50,200));calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            val=original(*args,**kwargs);calls+=1
            if calls==1:self.file.write_bytes(samples(50,200,negative=0))
            return val
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
            self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.assertEqual(calls,2)
        def stop(*args,**kwargs):
            val=original(*args,**kwargs);self.app.stop();return val
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):
            self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.app.resume();self.assertTrue(self.app.chat('demo',self.cmd())['ok'])
        self.app.plugins.configure('verification',False,0)
        self.assertFalse(self.app.chat('demo',self.cmd())['ok'])

if __name__=='__main__':unittest.main()
