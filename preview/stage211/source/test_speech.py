"""Local voice adapter tests with synthetic binary fixtures and fake CLI.
No real audio or microphone access, and no remote calls.
"""
import base64
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import unittest
from localfirst_speech import decode_wav,LocalSpeech,SpeechError
from localfirst_core import LocalFirst

def fixture(sample=b'\x40\x01',count=4000):
    # Non-speech bytes test WAV boundaries, not transcription or audio quality.
    pcm=sample*count
    raw=struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',36+len(pcm),b'WAVE',b'fmt ',16,1,1,16000,32000,2,16,b'data',len(pcm))+pcm
    return base64.b64encode(raw).decode()

class FakeProcess:
    def __init__(self,argv,root,*,timeout=False):
        self.argv=argv
        self.root=root
        self.returncode=None
        self.timeout=timeout
        self.killed=False
    def wait(self,timeout=None):
        if self.timeout and not self.killed:raise subprocess.TimeoutExpired(self.argv,timeout)
        if not self.killed:
            self.root.joinpath('transcript.txt').write_text('தமிழ் synthetic transcript',encoding='utf-8')
            self.returncode=0
        else:self.returncode=1
    def kill(self):
        self.killed=True

class TestSpeech(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.exe=self.root/'whisper-cli'
        self.model=self.root/'ggml-base.bin'
        self.exe.write_text('fake executable')
        self.model.write_text('fake model')
        self.calls=[];self.processes=[]
        def fake(argv,**kwargs):
            self.calls.append((argv,kwargs))
            p=FakeProcess(argv,kwargs['cwd']);self.processes.append(p);return p
        self.speech=LocalSpeech(executable=self.exe,model=self.model,popen=fake)
    def tearDown(self):self.temp.cleanup()
    def test_unconfigured(self):
        s=LocalSpeech(executable='',model='')
        self.assertFalse(s.status()['available'])
        with self.assertRaises(SpeechError):s.transcribe(fixture(),'en-IN',True)
    def test_pcm_boundaries(self):
        self.assertEqual(len(decode_wav(fixture())),8044)
        for data in ('garbage',fixture(count=3999),fixture(count=192001),fixture(b'\x00\x00')):
            with self.assertRaises(SpeechError):decode_wav(data)
    def test_reject_wrong_header(self):
        data=bytearray(base64.b64decode(fixture()));data[24:28]=struct.pack('<I',48000)
        with self.assertRaises(SpeechError):decode_wav(base64.b64encode(data).decode())
    def test_explicit_consent_and_allowlist(self):
        for lang,consent in (('en-IN',False),('--model other',True),(None,True)):
            with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),lang,consent)
        self.assertFalse(self.calls)
    def test_language_and_temporary_cleanup(self):
        result=self.speech.transcribe(fixture(),'ta-IN',True)
        self.assertIn('தமிழ்',result['text'])
        argv,opts=self.calls[0]
        self.assertEqual(argv[0],str(self.exe))
        self.assertEqual(argv[argv.index('-l')+1],'ta')
        self.assertFalse(opts['shell'])
        self.assertFalse(opts['cwd'].exists())
        self.assertEqual(result['route'],'local Whisper dictation')
    def test_no_english_only_weights(self):
        english=self.root/'ggml-base.en.bin';english.write_text('fake')
        self.assertFalse(LocalSpeech(executable=self.exe,model=english).status()['available'])
    def test_optional_tamil_profile_is_local_only(self):
        other=self.root/'ggml-tamil.bin';other.write_text('fake multilingual')
        self.speech.tamil_model=other
        self.assertTrue(self.speech.status()['tamil_profile_available'])
        self.speech.transcribe(fixture(),'ta-IN',True)
        argv,_=self.calls[-1];self.assertEqual(argv[argv.index('-m')+1],str(other))
        self.speech.transcribe(fixture(),'en-IN',True)
        argv,_=self.calls[-1];self.assertEqual(argv[argv.index('-m')+1],str(self.model))
        self.speech.tamil_model=self.root/'missing.bin'
        with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),'ta-IN',True)
    def test_optional_short_context_bounded(self):
        self.speech.fast_context=True
        self.speech.transcribe(fixture(),'en-IN',True)
        argv,_=self.calls[-1];ctx=int(argv[argv.index('-ac')+1]);self.assertEqual(ctx,256)
        self.speech.transcribe(fixture(count=192000),'en-IN',True)
        argv,_=self.calls[-1];ctx=int(argv[argv.index('-ac')+1]);self.assertGreaterEqual(ctx,700);self.assertLessEqual(ctx,1500)
    def test_english_only_short_context(self):
        self.speech.fast_english=True
        self.speech.transcribe(fixture(),"en-IN",True)
        self.assertIn("-ac",self.calls[-1][0])
        self.speech.transcribe(fixture(),"ta-IN",True)
        self.assertNotIn("-ac",self.calls[-1][0])
    def test_english_context_env_and_explicit_override(self):
        from unittest.mock import patch
        import os
        with patch.dict(os.environ,{"LOCALFIRST_WHISPER_SHORT_CONTEXT":"0","LOCALFIRST_WHISPER_SHORT_CONTEXT_EN":"1"}):
            for override in (None,False,True):
                speech=LocalSpeech(executable=self.exe,model=self.model,popen=self.speech.popen,fast_context=override)
                for lang in ("en-IN","en-US","ta-IN","auto"):
                    with self.subTest(override=override,lang=lang):
                        speech.transcribe(fixture(),lang,True)
                        self.assertEqual("-ac" in self.calls[-1][0],override is True or (override is None and lang in ("en-IN","en-US")))
    def test_cancel_prevents_start(self):
        with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),'auto',True,should_continue=lambda:False)
        self.assertFalse(self.calls)
    def test_timeout_removes_audio(self):
        def timeout(argv,**kwargs):
            f=FakeProcess(argv,kwargs['cwd'],timeout=True)
            self.processes.append(f);return f
        self.speech.popen=timeout
        with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),'en-US',True)
        self.assertTrue(self.processes[0].killed)
        self.assertFalse(self.processes[0].root.exists())
    def test_cancel_kills_active_process(self):
        entered=threading.Event();killed=threading.Event();error=[]
        class Blocking(FakeProcess):
            def wait(self,timeout=None):
                entered.set()
                if not killed.wait(2):raise subprocess.TimeoutExpired(self.argv,timeout)
                self.returncode=1
            def kill(self):self.killed=True;killed.set()
        def fake(argv,**kwargs):
            p=Blocking(argv,kwargs['cwd']);self.processes.append(p);return p
        self.speech.popen=fake
        def worker():
            try:self.speech.transcribe(fixture(),'en-IN',True)
            except SpeechError as exc:error.append(str(exc))
        t=threading.Thread(target=worker);t.start();self.assertTrue(entered.wait(2))
        self.speech.cancel();t.join(2)
        self.assertFalse(t.is_alive());self.assertTrue(self.processes[0].killed)
        self.assertIn('cancelled',error[0]);self.assertFalse(self.processes[0].root.exists())
    def test_no_audio_or_transcript_in_audit(self):
        (self.root/'demo').mkdir()
        a=LocalFirst(self.root,speech=self.speech)
        self.assertTrue(a.transcribe(fixture(),'ta-IN',True)['ok'])
        self.assertNotIn('synthetic transcript',json.dumps(a.audit))
        self.assertNotIn(fixture(),json.dumps(a.audit))
        a.stop()
        self.assertFalse(a.transcribe(fixture(),'ta-IN',True)['ok'])
    def test_scoped_cancel_before_arrival(self):
        rid="1"*32
        self.speech.cancel_request(rid)
        with self.assertRaisesRegex(SpeechError,"already used or cancelled"):
            self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)
        self.assertFalse(self.calls)
        self.assertTrue(self.speech.transcribe(fixture(),"en-IN",True,request_id="2"*32)["ok"])

    def test_scoped_replay_refusal(self):
        rid="a"*32
        self.assertTrue(self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)["ok"])
        with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)
        self.assertEqual(len(self.calls),1)

    def test_invalid_ids(self):
        for rid in [True,"","a"*31,"G"*32,"a"*33,{}]:
            with self.subTest(rid=rid),self.assertRaises(SpeechError):self.speech.cancel_request(rid)
            with self.assertRaises(SpeechError):self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)
        self.assertFalse(self.calls)

    def test_recent_history_bound_and_expiry(self):
        import time
        from localfirst_speech import MAX_REQUEST_IDS,REQUEST_WINDOW
        for i in range(MAX_REQUEST_IDS):self.speech.cancel_request(f"{i:032x}")
        self.assertEqual(len(self.speech.seen_requests),MAX_REQUEST_IDS)
        rid="f"*32
        with self.assertRaisesRegex(SpeechError,"history full"):self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)
        with self.assertRaisesRegex(SpeechError,"history full"):self.speech.cancel_request(rid)
        self.speech.seen_requests={key:time.monotonic()-REQUEST_WINDOW-1 for key in self.speech.seen_requests}
        self.assertTrue(self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)["ok"])

    def test_delayed_old_cancel_never_kills_new_transcription(self):
        entered=threading.Event();release=threading.Event();errors=[]
        first,second="1"*32,"2"*32
        self.assertTrue(self.speech.transcribe(fixture(),"en-IN",True,request_id=first)["ok"])
        class Blocking(FakeProcess):
            def wait(self,timeout=None):
                entered.set()
                if not release.wait(2):raise subprocess.TimeoutExpired(self.argv,timeout)
                return super().wait(timeout)
            def kill(self):super().kill();release.set()
        def fake(argv,**kw):
            p=Blocking(argv,kw["cwd"]);self.processes.append(p);return p
        self.speech.popen=fake
        results=[]
        def worker():
            try:results.append(self.speech.transcribe(fixture(),"en-IN",True,request_id=second))
            except SpeechError as e:errors.append(str(e))
        t=threading.Thread(target=worker);t.start()
        try:
            self.assertTrue(entered.wait(2))
            self.speech.cancel_request(first)
            self.assertFalse(self.processes[-1].killed)
            release.set()
        finally:release.set();t.join(2)
        self.assertFalse(t.is_alive());self.assertFalse(errors);self.assertTrue(results[0]["ok"])

    def test_matching_scoped_cancel_kills_and_cleans(self):
        entered=threading.Event();killed=threading.Event();errors=[]
        rid="3"*32
        class Blocking(FakeProcess):
            def wait(self,timeout=None):
                entered.set()
                if not killed.wait(2):raise subprocess.TimeoutExpired(self.argv,timeout)
                self.returncode=1
            def kill(self):super().kill();killed.set()
        def fake(argv,**kw):
            p=Blocking(argv,kw["cwd"]);self.processes.append(p);return p
        self.speech.popen=fake
        def worker():
            try:self.speech.transcribe(fixture(),"en-IN",True,request_id=rid)
            except SpeechError as e:errors.append(str(e))
        t=threading.Thread(target=worker);t.start()
        try:
            self.assertTrue(entered.wait(2))
            self.speech.cancel_request("4"*32);self.assertFalse(self.processes[0].killed)
            self.speech.cancel_request(rid)
        finally:killed.set();t.join(2)
        self.assertFalse(t.is_alive());self.assertTrue(self.processes[0].killed)
        self.assertIn("cancelled",errors[0]);self.assertFalse(self.processes[0].root.exists())

    def test_real_loopback_requires_id_and_cancel_before_request(self):
        from urllib.request import urlopen,Request
        from localfirst_server import LocalServer
        (self.root/"demo").mkdir()
        app=LocalFirst(self.root,speech=self.speech)
        with LocalServer(0,app) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def call(path,body):
                headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                with urlopen(Request(server.origin+path,data=json.dumps(body).encode(),headers=headers),timeout=5) as r:return json.loads(r.read())
            try:
                payload={"wav":fixture(),"lang":"ta-IN","allow_local":True}
                self.assertFalse(call("/api/transcribe",payload)["ok"])
                self.assertFalse(call("/api/cancel-speech",{})["ok"])
                rid="5"*32
                self.assertTrue(call("/api/cancel-speech",{"request_id":rid})["ok"])
                self.assertFalse(call("/api/transcribe",dict(payload,request_id=rid))["ok"])
                self.assertFalse(self.calls)
                self.assertTrue(call("/api/transcribe",dict(payload,request_id="6"*32))["ok"])
                self.assertEqual(len(self.calls),1)
                self.assertNotIn(rid,json.dumps(app.audit))
            finally:server.shutdown();t.join(2)
    def test_actual_loopback_generated_pcm_then_explicit_reviewed_text(self):
        import math
        from urllib.request import Request,build_opener,ProxyHandler
        from localfirst_server import LocalServer
        from localfirst_models import LoopbackModels
        from test_stream_models import Opener,packet
        # Generated non-speech 440 Hz PCM. Worker output and model response
        # injected, not an ASR accuracy claim.
        pcm=b''.join(struct.pack('<h',round(8000*math.sin(2*math.pi*440*n/16000))) for n in range(8000))
        raw=struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',36+len(pcm),b'WAVE',b'fmt ',16,1,1,16000,32000,2,16,b'data',len(pcm))+pcm
        self.assertEqual(len(decode_wav(base64.b64encode(raw).decode())),16044)
        (self.root/'demo').mkdir()
        models=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435,key='synthetic')
        models._installed=lambda _:None;models.opener=Opener([packet('synthetic local answer',True,done_reason='stop')])
        app=LocalFirst(self.root,speech=self.speech,models=models)
        with LocalServer(0,app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(path,body):
                request=Request(server.origin+path,data=json.dumps(body).encode(),headers={'X-LocalFirst-Token':server.token,'Origin':server.origin,'Content-Type':'application/json'})
                with build_opener(ProxyHandler({})).open(request,timeout=5) as response:
                    self.assertEqual(response.status,200)
                    return [json.loads(line) for line in response][-1]['result'] if path.endswith('stream') else json.load(response)
            try:
                result=call('/api/transcribe',{'wav':base64.b64encode(raw).decode(),'lang':'ta-IN','allow_local':True,'request_id':'7'*32})
                self.assertTrue(result['ok']);self.assertEqual(result['text'],'தமிழ் synthetic transcript')
                self.assertEqual(len(models.opener.calls),0);self.assertEqual(len(self.calls),1)
                self.assertFalse(self.processes[0].root.exists())
                # A separate explicit corrected draft, not the ASR result or
                # audio, is all that enters the injected text transport.
                reviewed='24 V விளக்கவும்'
                reply=call('/api/chat-stream',{'project':'demo','prompt':reviewed,'mode':'local','allow_remote':False,'history':[]})
                self.assertTrue(reply['ok'],reply);self.assertEqual(len(models.opener.calls),1)
                url,body,headers,_=models.opener.calls[0]
                self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertEqual(body['messages'][-1]['content'],reviewed)
                self.assertNotIn('synthetic transcript',json.dumps(body));self.assertNotIn('Authorization',headers)
                print(json.dumps({'generated_pcm_seconds':0.5,'transcribe_http':200,'injected_asr_worker_calls':1,'model_calls_before_explicit_send':0,'chat_http':200,'injected_local_model_calls_after_explicit_send':1,'only_reviewed_text':True,'native_mic_or_asr_accuracy':False,'provider_requests':0,'speech_temp_removed':True,'speech_latency_ms':result.get('latency_ms')}))
            finally:server.shutdown();thread.join(2)
if __name__=='__main__':unittest.main()
