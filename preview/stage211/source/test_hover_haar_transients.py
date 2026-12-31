"""Offline sampled current transient candidates; synthetic values, no device."""
import hashlib,json,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def sample(spike=True):
    values=[1,1.01,.99,1,1.01,.99,1,1,1,1.01,.99,1,1,1,5 if spike else 1,1]
    return ('time_s,current_a\n'+'\n'.join(f'{k/1000000:.6f},{x}' for k,x in enumerate(values))+'\n').encode()
class HaarTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.project=self.root/'demo';self.project.mkdir();self.file=self.project/'current.csv';self.file.write_bytes(sample())
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def cmd(self,**kwargs):return '/csv-haar '+json.dumps({'file':'current.csv','baseline_samples':8,'sigma_multiplier':6,'minimum_detail_a':0.1,**kwargs})
    def check(self,r,events):
        self.assertTrue(r['ok'],r);self.assertEqual(r['route'],'local sampled Haar transient analysis')
        self.assertIn('Candidate groups: '+str(events),r['text']);self.assertIn('not a fault',r['text'])
    def test_authenticated_16_samples_spike_detected(self):
        raw=self.file.read_bytes()
        with LocalServer(0,self.app) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            try:
                hdr={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'}
                req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':self.cmd(expected_sha256=hashlib.sha256(raw).hexdigest()),'mode':'offline','allow_remote':False}).encode(),headers=hdr)
                with build_opener(ProxyHandler({})).open(req,timeout=5) as r:out=[json.loads(line) for line in r][-1]['result']
                self.check(out,1);self.assertIn('samples 14–15',out['text']);self.assertIn('0.000014 s',out['text']);self.assertEqual(self.file.read_bytes(),raw)
                print(json.dumps({'synthetic_rows':16,'latency_ms':out.get('latency_ms'),'text':out['text']}))
            finally:server.shutdown();th.join(2)
    def test_small_noise_no_candidate(self):
        self.file.write_bytes(sample(False));self.check(self.app.chat('demo',self.cmd()),0)
    def test_seeded_gaussian_and_step_are_descriptive_not_fault_decisions(self):
        import random
        r=random.Random(206)
        current=[1+r.gauss(0,.01) for _ in range(64)]
        def encode(v):return ('time_s,current_a\n'+'\n'.join(f'{i/1000000:.6f},{a:.12g}' for i,a in enumerate(v))+'\n').encode()
        self.file.write_bytes(encode(current));self.check(self.app.chat('demo',self.cmd(baseline_samples=32,minimum_detail_a=.1)),0)
        # An ordinary permanent load step is a change candidate too.
        self.file.write_bytes(encode([x+(2 if i>=48 else 0) for i,x in enumerate(current)]))
        out=self.app.chat('demo',self.cmd(baseline_samples=32,minimum_detail_a=.1));self.check(out,1);self.assertIn('samples 48–48',out['text'])
    def test_strict_input_and_route(self):
        for raw in [b'time_s,current_ma\n0,1\n',sample().replace(b'0.000001,',b'0.000000,',1),sample().replace(b'0.000002,',b'0.0000025,',1),sample().replace(b',1\n',b',NaN\n',1)]:
            self.file.write_bytes(raw);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.file.write_bytes(sample())
        for kw in ({'baseline_samples':True},{'baseline_samples':16},{'sigma_multiplier':0},{'minimum_detail_a':0},{'expected_sha256':'0'*64},{'file':'../current.csv'}):
            self.assertFalse(self.app.chat('demo',self.cmd(**kw))['ok'])
        for mode,remote in [('local',False),('gateway',True),('offline',True)]:self.assertFalse(self.app.chat('demo',self.cmd(),mode,remote)['ok'])
    def test_mutation_stop_plugin(self):
        import hover_code_preview
        original=hover_code_preview._read_file;calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            result=original(*args,**kwargs);calls+=1
            if calls==1:self.file.write_bytes(sample(False))
            return result
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.assertEqual(calls,2)
        def stop(*args,**kwargs):
            val=original(*args,**kwargs);self.app.stop();return val
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.app.resume();self.check(self.app.chat('demo',self.cmd()),0)
        self.app.plugins.configure('verification',False,0);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
if __name__=='__main__':unittest.main()
