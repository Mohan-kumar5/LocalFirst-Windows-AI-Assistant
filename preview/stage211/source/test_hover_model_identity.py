"""Local response model label regressions, using synthetic payloads only."""
import base64
import unittest
from localfirst_models import LoopbackModels, ModelError
from test_stream_models import Opener, packet

class ModelResponseIdentityTests(unittest.TestCase):
    def model(self, **kw):
        m=LoopbackModels(local_model='sample:1b',vision_model='vision:1b',offline_confirmed=True,key='',**kw)
        m._installed=lambda _:None
        return m

    def test_nonstream_mismatched_or_invalid_tag_refused(self):
        for wrong in ('other:4b','sample:1b:cloud',None,False,{},''):
            with self.subTest(wrong=wrong):
                m=self.model()
                m._http=lambda *a,**k:{'model':wrong,'message':{'content':'wrong model text'},'done_reason':'stop'}
                with self.assertRaisesRegex(ModelError,'model tag'):m.complete('synthetic','local')
                self.assertFalse(m.lock.locked())

    def test_stream_mismatch_never_emits_wrong_chunk(self):
        m=self.model();m.opener=Opener([packet('valid ',model='sample:1b'),packet('wrong',True,model='other:4b')])
        seen=[]
        with self.assertRaisesRegex(ModelError,'model tag'):m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertEqual(seen,['valid ']);self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())

    def test_vision_mismatched_tag_refused(self):
        m=self.model();m._http=lambda *a,**k:{'model':'other:4b','message':{'content':'wrong model description'}}
        image=base64.b64encode(b'\xff\xd8\xfftest\xff\xd9').decode()
        with self.assertRaisesRegex(ModelError,'model tag'):m.vision(image,'synthetic')
        self.assertFalse(m.lock.locked())

    def test_missing_vs_exact_reported_tag(self):
        m=self.model();m._http=lambda *a,**k:{'message':{'content':'valid'},'done_reason':'stop'}
        self.assertEqual(m.complete('synthetic','local').model_identity,'not_reported')
        m._http=lambda *a,**k:{'model':'sample:1b','message':{'content':'valid'},'done_reason':'stop'}
        self.assertEqual(m.complete('synthetic','local').model_identity,'response_tag_matched')
        m.opener=Opener([packet('a',model='sample:1b'),packet('b',True)])
        self.assertEqual(m.complete_local_stream('synthetic',on_delta=lambda _:None).model_identity,'not_reported')
        m.opener=Opener([packet('a',model='sample:1b'),packet('b',True,model='sample:1b')])
        self.assertEqual(m.complete_local_stream('synthetic',on_delta=lambda _:None).model_identity,'response_tag_matched')

    def test_gateway_result_is_alias_not_verified_provider(self):
        m=LoopbackModels(key='synthetic-only')
        # _http is invoked with positional key for completion.
        m._http=lambda url,body=None,key=None,timeout=None: {'data':[{'id':'maus-free'}]} if body is None else {'model':'arbitrary-backend-label','choices':[{'message':{'content':'synthetic answer'},'finish_reason':'stop'}]}
        r=m.complete('synthetic','gateway',allow_remote=True)
        self.assertEqual((r.model,r.model_identity),('maus-free','gateway_alias_only'))

    def test_authenticated_http_stream_model_identity_and_continuation_gate(self):
        import json, tempfile, threading
        from pathlib import Path
        from urllib.request import Request,urlopen
        from localfirst_core import LocalFirst
        from localfirst_server import LocalServer
        m=self.model()
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'demo').mkdir()
            with LocalServer(0,LocalFirst(Path(d),models=m)) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                def call(frames):
                    m.opener=Opener(frames)
                    payload={'project':'demo','prompt':'Explain a synthetic example','mode':'local','allow_remote':False}
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Origin':server.origin,'X-LocalFirst-Token':server.token})
                    with urlopen(req,timeout=5) as resp:events=[json.loads(x) for x in resp]
                    self.assertEqual(len(m.opener.calls),1)
                    return events
                try:
                    wrong=call([packet('valid ',model='sample:1b'),packet('wrong',True,model='other:4b')])
                    self.assertEqual(wrong[0],{'type':'delta','text':'valid '})
                    self.assertFalse(wrong[-1]['result']['ok']);self.assertNotIn('continuation_id',wrong[-1]['result'])
                    self.assertNotIn('wrong',json.dumps(wrong))
                    missing=call([packet('partial',True,done_reason='length')])[-1]['result']
                    self.assertTrue(missing['incomplete']);self.assertEqual(missing['model_identity'],'not_reported')
                    self.assertNotIn('continuation_id',missing)
                    exact=call([packet('partial',True,done_reason='length',model='sample:1b')])[-1]['result']
                    self.assertEqual(exact['model_identity'],'response_tag_matched')
                    self.assertTrue(exact['incomplete']);self.assertIn('continuation_id',exact)
                finally:server.shutdown();worker.join(2)
