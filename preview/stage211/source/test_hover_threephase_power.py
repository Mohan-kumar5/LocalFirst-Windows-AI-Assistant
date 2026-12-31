"""Synchronized three-phase four-wire power, independently constructed phasors."""
import csv,hashlib,json,math,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

HEADER='time_s,phase_a_v,phase_b_v,phase_c_v,phase_a_a,phase_b_a,phase_c_a'
def samples(f=50,n=200,distorted=True,reverse=False,zero=False):
    rows=[HEADER]
    for k in range(n):
        t=math.tau*f*k/10000
        v=[math.sqrt(2)*230*math.cos(t-j*math.tau/3) for j in range(3)]
        # V=230 RMS; I=10 RMS at angle -36.86989765° (PF=.8);
        # optional 3 A RMS common third-harmonic current -> 9 A neutral.
        i=[math.sqrt(2)*(10*math.cos(t-j*math.tau/3-math.acos(.8))+(3*math.cos(3*t) if distorted else 0)) for j in range(3)]
        if reverse:i=[-x for x in i]
        if zero:i=[0]*3
        rows.append(f'{k/10000:.4f},'+','.join(f'{x:.15g}' for x in v+i))
    return ('\n'.join(rows)+'\n').encode()

class ThreephasePower(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.project=self.root/'demo';self.project.mkdir();self.file=self.project/'power.csv'
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def cmd(self,f=50,**extra):return '/csv-powerabc '+json.dumps(dict(file='power.csv',fundamental_hz=f,**extra))
    def verify(self,result,wants):
        self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local synchronized ABC power')
        for label,want in wants.items():
            value=float(re.search(re.escape(label)+r': ([0-9.eE+-]+)',result['text']).group(1))
            self.assertAlmostEqual(value,want,places=6)
    def target(self,distorted=True,sign=1):
        return {'Total active power':5520*sign,'Total fundamental reactive power':4140*sign,
                'Arithmetic apparent power':690*math.sqrt(109 if distorted else 100),
                'Arithmetic apparent signed PF':8*sign/math.sqrt(109 if distorted else 100),
                'Inferred neutral RMS':9 if distorted else 0}
    def test_actual_authenticated_http(self):
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for f,n in [(50,200),(60,500)]:
                    raw=samples(f,n);self.file.write_bytes(raw);digest=hashlib.sha256(raw).hexdigest()
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':self.cmd(f,expected_sha256=digest),'mode':'offline','allow_remote':False}).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=7) as r:result=[json.loads(x) for x in r][-1]['result']
                    self.verify(result,self.target());self.assertIn(digest,result['text']);self.assertEqual(self.file.read_bytes(),raw);self.assertEqual(set(self.project.iterdir()),{self.file})
                    print(json.dumps({'frequency':f,'rows':n,'latency_ms':result.get('latency_ms'),'result':result['text']}))
            finally:server.shutdown();thread.join(2)
    def test_sinusoidal_and_reverse(self):
        for distorted,reverse in [(False,False),(True,True)]:
            self.file.write_bytes(samples(distorted=distorted,reverse=reverse))
            self.verify(self.app.chat('demo',self.cmd()),self.target(distorted,-1 if reverse else 1))
    def test_unbalanced_and_leading(self):
        rows=[HEADER]
        for k in range(200):
            t=math.tau*50*k/10000
            # Only phase A loaded, leading 0.6 PF; other voltages unequal.
            v=[math.sqrt(2)*x*math.cos(t-j*math.tau/3) for j,x in enumerate([200,220,240])]
            i=[math.sqrt(2)*5*math.cos(t+math.acos(.6)),0,0]
            rows.append(f'{k/10000:.4f},'+','.join(f'{x:.15g}' for x in v+i))
        self.file.write_text("\n".join(rows)+"\n")
        self.verify(self.app.chat('demo',self.cmd()),{'Phase A voltage RMS':200,'Phase B voltage RMS':220,'Phase C voltage RMS':240,'Total active power':600,'Total fundamental reactive power':-800,'Arithmetic apparent power':1000,'Arithmetic apparent signed PF':.6,'Inferred neutral RMS':5})
    def test_no_current(self):
        self.file.write_bytes(samples(zero=True))
        r=self.app.chat('demo',self.cmd())
        self.verify(r,{'Total active power':0,'Total fundamental reactive power':0,'Arithmetic apparent power':0,'Inferred neutral RMS':0})
        self.assertIn('Arithmetic apparent signed PF: undefined',r['text'])
    def test_refusals(self):
        for raw in [samples(n=199),samples(n=20),samples().replace(b'phase_c_a',b'phase_c_ma',1),samples().replace(b'0.0001,',b'0.0000,',1),HEADER.encode()+b'\n0,NaN,1,2,3,4,5\n']:
            self.file.write_bytes(raw);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.file.write_bytes(samples())
        for cmd in [self.cmd(55),self.cmd(True),self.cmd(expected_sha256='0'*64),'/csv-powerabc {"file":"../power.csv","fundamental_hz":50}']:
            self.assertFalse(self.app.chat('demo',cmd)['ok'])
        for mode,remote in [('local',False),('gateway',True),('offline',True)]:self.assertFalse(self.app.chat('demo',self.cmd(),mode,remote)['ok'])
    def test_mutation_stop_disabled(self):
        import hover_code_preview
        original=hover_code_preview._read_file;self.file.write_bytes(samples());calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            result=original(*args,**kwargs);calls+=1
            if calls==1:self.file.write_bytes(samples(reverse=True))
            return result
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.assertEqual(calls,2)
        def stop(*args,**kwargs):
            val=original(*args,**kwargs);self.app.stop();return val
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.app.resume();self.assertTrue(self.app.chat('demo',self.cmd())['ok'])
        self.app.plugins.configure('verification',False,0);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
if __name__=='__main__':unittest.main()
