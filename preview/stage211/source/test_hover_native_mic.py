"""Native mic integration with actual authenticated loopback and injected PCM.
No actual Windows microphone, device or Tk window opened.
"""
import tempfile,threading,time,unittest,struct
from pathlib import Path
from hover_native_mic import wav_bytes,record_pcm,MicError
from hover_native_composer import LoopbackClient,Cancel,ComposerState,ComposerError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_speech import decode_wav
from test_hover_native_composer import Synthetic

class Speech:
 def __init__(self):self.available=True;self.calls=[];self.cancelled=[]
 def status(self):return {'available':self.available}
 def transcribe(self,encoded,lang,allow_local,should_continue,*,request_id):
    assert allow_local and should_continue();raw=decode_wav(encoded);self.calls.append((raw,lang,request_id))
    return {'ok':True,'text':'Test தமிழ் question','route':'local Whisper dictation','latency_ms':1}
 def cancel_request(self,request_id):self.cancelled.append(request_id)
 def cancel(self):pass

class NativeMicTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);(root/'demo').mkdir()
    self.speech=Speech();self.models=Synthetic();self.app=LocalFirst(root,models=self.models,speech=self.speech)
    self.server=LocalServer(0,self.app);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    test=self
    class Client(LoopbackClient):
        allowed_ports=(test.server.server_port,)
        def dictation(self,finish,cancel,emit,lang):
            return super().dictation(finish,cancel,emit,lang,recorder=test.record)
    self.client=Client(self.server.server_port);self.recorded=0
 def tearDown(self):
    self.server.shutdown();self.server.server_close();self.thread.join(2);self.tmp.cleanup()
 def record(self,finish,cancel,notify):
    self.recorded+=1;notify()
    until=time.monotonic()+2
    while not finish.wait(.005):
     cancel.check()
     if time.monotonic()>until:raise MicError("Fixture expired")
    cancel.check();return wav_bytes(struct.pack('<h',1000)*8000)
 def wait(self,state,predicate):
    until=time.monotonic()+3
    while time.monotonic()<until:
     state.poll()
     if predicate(state):return
     time.sleep(.005)
    self.fail('State timeout')
 def state(self):
    state=ComposerState(self.client);state.refresh();self.wait(state,lambda s:not s.running);return state
 def test_explicit_finish_actual_http_transcript_only(self):
    state=self.state();self.assertTrue(state.ready.speech_available);self.assertEqual(self.recorded,0)
    self.assertTrue(state.begin_mic('ta-IN'));self.wait(state,lambda s:s.phase=='mic_live')
    self.assertEqual(self.speech.calls,[]);self.assertTrue(state.finish_mic());self.wait(state,lambda s:not s.running)
    self.assertEqual(state.transcript,'Test தமிழ் question');self.assertEqual(len(self.speech.calls),1)
    self.assertEqual(self.speech.calls[0][1],'ta-IN');self.assertEqual(len(self.speech.calls[0][2]),32);self.assertEqual(state.turns,[])
 def test_stop_discards_audio_and_late_transcript(self):
    state=self.state();state.begin_mic('auto');self.wait(state,lambda s:s.phase=='mic_live')
    state.stop_wait();self.wait(state,lambda s:not s.running)
    self.assertEqual(self.speech.calls,[]);self.assertIsNone(state.transcript)
    state.events.put((state.generation-1,'result','late'));state.poll();self.assertIsNone(state.transcript)
 def test_unavailable_whisper_never_opens_device(self):
    self.speech.available=False;state=self.state();self.assertFalse(state.begin_mic('auto'));self.assertEqual(self.recorded,0)
    self.speech.available=True;state=self.state();self.speech.available=False
    state.begin_mic('auto');self.wait(state,lambda s:not s.running);self.assertEqual(self.recorded,0)
 def test_linux_refusal_and_exact_pcm(self):
    from unittest.mock import patch
    with patch("hover_native_mic.sys.platform","linux"),self.assertRaises(MicError):record_pcm(threading.Event(),Cancel(),lambda:None)
    for pcm in (b'x',b'x'*300000):
     with self.assertRaises(MicError):wav_bytes(pcm)
    self.assertEqual(decode_wav(__import__('base64').b64encode(wav_bytes(struct.pack('<h',1000)*8000)).decode())[44:],struct.pack('<h',1000)*8000)
if __name__=='__main__':unittest.main()
