"""Generated analytical waveforms through authenticated HTTP; no real measurement/model."""
import hashlib,json,math,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def waveform(f,n,zero=False,dt=100):
    rows=["time_s,voltage_v,current_a"]
    for k in range(n):
        a=math.tau*f*k*dt/1_000_000
        v=6+math.sqrt(2)*(120*math.cos(a+.4)+12*math.sin(5*a)+16*math.cos(7*a))
        i=-2+math.sqrt(2)*((0 if zero else 10)*math.sin(a-.7)+3*math.cos(5*a)+4*math.sin(7*a))
        rows.append(f"{(100000+k*dt)/1_000_000:.6f},{v:.15g},{i:.15g}")
    return ("\n".join(rows)+"\n").encode()

class WaveHarmonics(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.project=self.root/'demo';self.project.mkdir();self.file=self.project/'waveform.csv'
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def command(self,f=50,**extra):
        return '/csv-waveharmonics '+json.dumps(dict(file='waveform.csv',fundamental_hz=f,orders=[5,7],**extra))
    def test_actual_http_known_orthogonal_components(self):
        proofs=[]
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for freq,n in [(50,200),(60,500)]:
                    raw=waveform(freq,n);self.file.write_bytes(raw);digest=hashlib.sha256(raw).hexdigest()
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':self.command(freq,expected_sha256=digest),'mode':'offline','allow_remote':False}).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=7) as r:
                        self.assertEqual(r.status,200);result=[json.loads(x) for x in r][-1]['result']
                    self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local waveform harmonic projection')
                    observed={}
                    for label,want in [('Voltage order 1 RMS',120),('Voltage order 5 RMS',12),('Voltage order 7 RMS',16),('Voltage limited-order THD',100*20/120),('Current order 1 RMS',10),('Current order 5 RMS',3),('Current order 7 RMS',4),('Current limited-order THD',50)]:
                        value=float(re.search(re.escape(label)+r': ([0-9.eE+-]+)',result['text']).group(1))
                        self.assertAlmostEqual(value,want,places=8);observed[label]=value
                    self.assertIn(digest,result['text']);self.assertEqual(self.file.read_bytes(),raw)
                    self.assertEqual(set(self.project.iterdir()),{self.file})
                    proofs.append({'fundamental_hz':freq,'samples':n,'source_sha256':digest,'actual':observed,'latency_ms':result.get('latency_ms')})
            finally:server.shutdown();thread.join(2)
        print(json.dumps({'actual_authenticated_http':True,'generated_samples_only':True,'model_requests':0,'proofs':proofs}))
    def test_refuse_invalid_time_fundamental_units_remote(self):
        cases=[waveform(50,199),waveform(50,20),waveform(50,200,zero=True),
               waveform(50,80,dt=1000),waveform(50,200).replace(b'time_s',b'time_ms',1),
               waveform(50,200).replace(b'0.100000,',b'0.100001,',1),b'time_s,voltage_v,current_a\n0,NaN,1\n']
        for raw in cases:
            with self.subTest(data=hashlib.sha256(raw).hexdigest()):self.file.write_bytes(raw);self.assertFalse(self.app.chat('demo',self.command())['ok'])
        self.file.write_bytes(waveform(50,200))
        for cmd in [self.command(55),self.command(True),self.command(expected_sha256='0'*64),'/csv-waveharmonics {"file":"waveform.csv","fundamental_hz":50,"orders":[1]}','/csv-waveharmonics {"file":"../waveform.csv","fundamental_hz":50,"orders":[5]}','/csv-waveharmonics {"file":"waveform.csv","fundamental_hz":50,"orders":[7,7]}']:
            self.assertFalse(self.app.chat('demo',cmd)['ok'],cmd)
        for mode,remote in [('local',False),('gateway',True),('offline',True)]:self.assertFalse(self.app.chat('demo',self.command(),mode,remote)['ok'])
    def test_readback_and_stop(self):
        import hover_code_preview
        original=hover_code_preview._read_file;self.file.write_bytes(waveform(50,200));calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            val=original(*args,**kwargs);calls+=1
            if calls==1:self.file.write_bytes(waveform(60,500))
            return val
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):
            self.assertFalse(self.app.chat('demo',self.command())['ok'])
        self.assertEqual(calls,2);self.file.write_bytes(waveform(50,200))
        def stop(*args,**kwargs):
            val=original(*args,**kwargs);self.app.stop();return val
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):
            self.assertFalse(self.app.chat('demo',self.command())['ok'])
        self.app.resume();self.assertTrue(self.app.chat('demo',self.command())['ok'])
if __name__=='__main__':unittest.main()
