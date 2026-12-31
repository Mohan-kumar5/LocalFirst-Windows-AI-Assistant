"""Synthetic sampled DC energy, no physical equipment."""
import hashlib,json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def sample(rows):
    return ('time_s,voltage_v,current_a\n'+'\n'.join(','.join(map(str,r)) for r in rows)+'\n').encode()

class DCEnergyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.project=self.root/'demo';self.project.mkdir()
        self.file=self.project/'energy.csv';self.data=sample([(0,24,0),(.5,24,2),(2,24,2)])
        self.file.write_bytes(self.data);self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):self.assertEqual(self.models.calls,[])
    def cmd(self,**kw):return '/csv-dcenergy '+json.dumps({'file':'energy.csv',**kw})
    def check(self,result,net,forward,reverse):
        self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local sampled DC energy')
        for label,x in [('Net signed energy',net),('Positive-direction energy',forward),('Negative-direction energy magnitude',reverse)]:
            self.assertIn(f'{label}: {x} J',result['text'])
        self.assertIn('linear interpolation of sampled power',result['text'])
    def test_authenticated_nonuniform_samples(self):
        with LocalServer(0,self.app) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
            try:
                hdr={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'}
                body={'project':'demo','prompt':self.cmd(expected_sha256=hashlib.sha256(self.data).hexdigest()),'mode':'offline','allow_remote':False}
                req=Request(server.origin+'/api/chat-stream',data=json.dumps(body).encode(),headers=hdr)
                with build_opener(ProxyHandler({})).open(req,timeout=5) as r:result=[json.loads(x) for x in r][-1]['result']
                self.check(result,84,84,0);self.assertIn('Time-weighted mean power: 42 W',result['text'])
                self.assertIn('0.0233333333333 Wh',result['text']);self.assertEqual(self.file.read_bytes(),self.data)
                print(json.dumps({'authenticated_http':True,'rows':3,'synthetic':True,'latency_ms':result.get('latency_ms'),'text':result['text']}))
            finally:server.shutdown();th.join(2)
    def test_zero_crossing_and_reverse(self):
        self.file.write_bytes(sample([(0,24,2),(2,24,-2)]));self.check(self.app.chat('demo',self.cmd()),0,24,24)
        self.file.write_bytes(sample([(0,24,-2),(2,24,-2)]));self.check(self.app.chat('demo',self.cmd()),-96,0,96)
        self.file.write_bytes(sample([(0,24,-1),(3,24,2)]));self.check(self.app.chat('demo',self.cmd()),36,48,12)
    def test_strict_scope_and_input(self):
        for bad in [b'time_s,voltage_v,current_ma\n0,1,1\n',sample([(0,24,1)]),sample([(1,24,1),(1,24,2)]),
                    sample([(2,24,1),(1,24,1)]),sample([(0,24,1),(1,24,'NaN')]),sample([(0,24,1),(1,24,10**10)])]:
            self.file.write_bytes(bad);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.file.write_bytes(self.data)
        for kw in [{'file':'../energy.csv'},{'expected_sha256':'0'*64},{'unexpected':True}]:
            self.assertFalse(self.app.chat('demo',self.cmd(**kw))['ok'])
        for mode,remote in [('local',False),('gateway',True),('offline',True)]:
            self.assertFalse(self.app.chat('demo',self.cmd(),mode,remote)['ok'])
    def test_source_changed_stop_and_plugin_refused(self):
        import hover_code_preview
        original=hover_code_preview._read_file;calls=0
        def mutate(*a,**kw):
            nonlocal calls
            ret=original(*a,**kw);calls+=1
            if calls==1:self.file.write_bytes(sample([(0,24,1),(1,24,2)]))
            return ret
        with patch.object(hover_code_preview,'_read_file',side_effect=mutate):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.assertEqual(calls,2)
        self.file.write_bytes(self.data)
        def stop(*a,**kw):
            r=original(*a,**kw);self.app.stop();return r
        with patch.object(hover_code_preview,'_read_file',side_effect=stop):self.assertFalse(self.app.chat('demo',self.cmd())['ok'])
        self.app.resume();self.check(self.app.chat('demo',self.cmd()),84,84,0)
        self.app.plugins.configure('verification',False,0);self.assertFalse(self.app.chat('demo',self.cmd())['ok'])

if __name__=='__main__':unittest.main()
