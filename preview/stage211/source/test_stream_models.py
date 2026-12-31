"""Deterministic streaming adapter tests: no installed model, no cloud requests."""
import io,json,threading,time,unittest
from localfirst_models import LoopbackModels,ModelError

def packet(content='',done=False,**kw):
    return json.dumps({'message':{'content':content},'done':done,**kw},ensure_ascii=False).encode()+b'\n'
class Fixture:
    def __init__(self,frames):
        self.frames=io.BytesIO(b''.join(frames));self.closed=False
    def readline(self,n):return self.frames.readline(n)
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True;self.frames.close()
class Opener:
    def __init__(self,frames):self.fixture=Fixture(frames);self.calls=[]
    def open(self,req,timeout):
        self.calls.append((req.full_url,json.loads(req.data),dict(req.header_items()),timeout))
        return self.fixture
class StreamingTests(unittest.TestCase):
    def setup(self,frames):
        m=LoopbackModels(local_model='sample:1b',offline_confirmed=True)
        m._installed=lambda model:None
        m.opener=Opener(frames)
        return m
    def test_content_only_final_answer(self):
        hidden=json.dumps({'message':{'thinking':'not output','content':''},'done':False}).encode()+b'\n'
        m=self.setup([hidden,packet('Hello '),packet('வணக்கம்'),packet('!',True,eval_count=3)])
        deltas=[];r=m.complete_local_stream('synthetic',on_delta=deltas.append)
        self.assertEqual(deltas,['Hello ','வணக்கம்','!']);self.assertEqual(r.text,''.join(deltas));self.assertEqual(r.tokens,3)
        url,body,headers,_=m.opener.calls[0]
        self.assertEqual(url,'http://127.0.0.1:11434/api/chat');self.assertIs(body['stream'],True)
        self.assertNotIn('Authorization',headers);self.assertTrue(m.opener.fixture.closed)
    def test_isolated_stream_exact_endpoint(self):
        m=LoopbackModels(local_model="qwen3.5:4b",offline_confirmed=True,local_port=11435)
        m._installed=lambda _:None;m.opener=Opener([packet("ok",True)])
        self.assertEqual(m.complete_local_stream("synthetic",on_delta=lambda _:None).text,"ok")
        self.assertEqual(m.opener.calls[0][0],"http://127.0.0.1:11435/api/chat")
        self.assertNotIn("Authorization",m.opener.calls[0][2])
    def test_qwen_direct_stream_exact_tested_tag(self):
        m=LoopbackModels(local_model="qwen3.5:4b",offline_confirmed=True,local_port=11435)
        m._installed=lambda _:None;m.opener=Opener([packet("4",True,done_reason="stop")])
        self.assertEqual(m.complete_local_stream("synthetic",on_delta=lambda _:None).text,"4")
        body=m.opener.calls[0][1];self.assertIs(body["think"],False);self.assertEqual(body["options"]["temperature"],0)
        self.assertEqual(body["options"]["num_predict"],1024);self.assertEqual(m.opener.calls[0][3],130)
    def test_benchmarked_minicpm_direct_mode_and_length_error(self):
        m=self.setup([packet('Complete.',True,done_reason='stop')]);m.local_model='minicpm-v4.6:1b'
        self.assertEqual(m.complete_local_stream('synthetic',on_delta=lambda x:None).text,'Complete.')
        body=m.opener.calls[0][1];self.assertIs(body['think'],False);self.assertEqual(body['options']['temperature'],0)
        m=self.setup([packet('partial',True,done_reason='length')]);m.local_model='minicpm-v4.6:1b'
        r=m.complete_local_stream('synthetic',on_delta=lambda x:None);self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,'length');self.assertEqual(r.text,'partial')
        self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())
    def test_other_model_no_unverified_thinking_flag(self):
        m=self.setup([packet('ok',True)])
        m.complete_local_stream('synthetic',on_delta=lambda x:None)
        self.assertNotIn('think',m.opener.calls[0][1])
    def test_truncated_stream_error_and_lock_release(self):
        m=self.setup([packet('partial')]);seen=[]
        r=m.complete_local_stream('synthetic',on_delta=seen.append);self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,'missing_final');self.assertEqual(r.text,'partial')
        self.assertEqual(seen,['partial']);self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())
    def test_length_preserves_exact_visible_code_and_tokens(self):
        m=self.setup([packet('Here is code:\n'),packet(' ```cpp\nint x',True,done_reason='length',eval_count=256)])
        seen=[];r=m.complete_local_stream('long synthetic',on_delta=seen.append)
        self.assertEqual(r.text,''.join(seen));self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,'length');self.assertEqual(r.tokens,256)
        self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())
    def test_timeout_preserves_only_previously_emitted_text(self):
        m=self.setup([packet('partial')]);original=m.opener.fixture.readline;calls=[]
        def slow(n):
            calls.append(n)
            if len(calls)>1:time.sleep(0.04)
            return original(n)
        m.timeout=0.02;m.opener.fixture.readline=slow;seen=[]
        r=m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertEqual(r.text,''.join(seen));self.assertEqual(r.text,'partial');self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,'timeout')
    def test_transport_interrupt_preserves_visible_text_only(self):
        m=self.setup([packet('partial')]);original=m.opener.fixture.readline;calls=[]
        def broken(n):
            calls.append(n)
            if len(calls)>1:raise OSError('private endpoint error')
            return original(n)
        m.opener.fixture.readline=broken;seen=[]
        r=m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertEqual(r.text,''.join(seen));self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,'transport_interrupted')
        self.assertNotIn('private endpoint',str(r))
    def test_invalid_after_partial_does_not_return_trusted_result(self):
        m=self.setup([packet('partial'),b'{bad\n']);seen=[]
        with self.assertRaises(ModelError):m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertEqual(seen,['partial'])
    def test_cancel_between_frames(self):
        m=self.setup([packet('first'),packet('second',True)]);seen=[]
        with self.assertRaisesRegex(ModelError,'stopped'):m.complete_local_stream('synthetic',on_delta=seen.append,should_continue=lambda:not seen)
        self.assertEqual(seen,['first']);self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())
    def test_cancel_before_network(self):
        m=self.setup([packet('unwanted',True)])
        with self.assertRaisesRegex(ModelError,'stopped'):m.complete_local_stream('synthetic',on_delta=lambda x:None,should_continue=lambda:False)
        self.assertFalse(m.opener.calls)
    def test_refuses_cloud_or_unapproved_local(self):
        for model,offline in [('sample:cloud',True),('sample:1b',False)]:
            m=LoopbackModels(local_model=model,offline_confirmed=offline)
            m.opener=Opener([packet('unexpected',True)])
            with self.assertRaises(ModelError):m.complete_local_stream('synthetic',on_delta=lambda x:None)
            self.assertFalse(m.opener.calls)
    def test_malformed_tool_and_oversize_frames(self):
        bad=[b'{bad\n',b'[]\n',b'{"message":{"content":[1]},"done":true}\n',
            b'{"message":{"content":"","tool_calls":[{"function":{"name":"run"}}]},"done":true}\n',b'x'*65537]
        for frame in bad:
            m=self.setup([frame]);seen=[]
            with self.assertRaises(ModelError):m.complete_local_stream('synthetic',on_delta=seen.append)
            self.assertEqual(seen,[]);self.assertFalse(m.lock.locked())
    def test_empty_done_rejected(self):
        m=self.setup([packet('',True)])
        with self.assertRaisesRegex(ModelError,'No assistant text'):m.complete_local_stream('synthetic',on_delta=lambda x:None)
    def test_busy_lock(self):
        m=self.setup([packet('content',True)])
        with m.lock:
            with self.assertRaisesRegex(ModelError,'already in progress'):m.complete_local_stream('synthetic',on_delta=lambda x:None)
        self.assertFalse(m.opener.calls)
    def test_callback_exception_releases_resource(self):
        m=self.setup([packet('first'),packet('second',True)])
        def blocked(_):raise RuntimeError('synthetic cancelled consumer')
        with self.assertRaises(RuntimeError):m.complete_local_stream('synthetic',on_delta=blocked)
        self.assertTrue(m.opener.fixture.closed);self.assertFalse(m.lock.locked())
    def test_answer_size_limit(self):
        m=self.setup([packet('x'*15000),packet('y'*15000,True)]);seen=[]
        with self.assertRaisesRegex(ModelError,'answer exceeded'):m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertEqual(len(seen),1)
    def test_explicit_error_is_generic(self):
        m=self.setup([packet('',True,error='private upstream response')])
        with self.assertRaisesRegex(ModelError,'stream error'):m.complete_local_stream('synthetic',on_delta=lambda x:None)
    def test_deadline_is_enforced_after_read(self):
        m=self.setup([packet('stale',True)])
        m.timeout=0.01
        original=m.opener.fixture.readline
        def slow(n):time.sleep(0.03);return original(n)
        m.opener.fixture.readline=slow;seen=[]
        with self.assertRaisesRegex(ModelError,'time limit'):m.complete_local_stream('synthetic',on_delta=seen.append)
        self.assertFalse(seen)
if __name__=='__main__':unittest.main()
