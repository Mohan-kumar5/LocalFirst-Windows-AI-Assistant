import base64,unittest,io,json,tempfile,time,threading
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock,MagicMock
from localfirst_core import LocalFirst
from test_core import FakeModels
from localfirst_models import LoopbackModels,ModelError
class TestModels(unittest.TestCase):
 def test_no_remote_default(self):
    with self.assertRaises(ModelError):LoopbackModels(key='test').complete('hello','gateway')
 def test_no_remote_file_context(self):
    with self.assertRaises(ModelError):LoopbackModels(key='test').complete('hello','gateway',allow_remote=True,context='private')
 def test_cloud_alias_denied(self):
    with self.assertRaises(ModelError):LoopbackModels._name('example:cloud')
 def test_offline_opt_in(self):
    m=LoopbackModels(local_model='test:1b',offline_confirmed=False)
    with self.assertRaises(ModelError):m.complete('hello','local')
 def test_arbitrary_url_denied(self):
    m=LoopbackModels()
    with self.assertRaises(ModelError):m._http('https://evil.invalid/')
 def test_jpeg_validation(self):
    m=LoopbackModels()
    for frame in ('not base64',base64.b64encode(b'not a jpeg').decode()):
        with self.assertRaises(ModelError):m.vision(frame,'what')
 def test_gateway_scope_and_payload(self):
    m=LoopbackModels(key='synthetic-not-a-real-key');calls=[]
    def fake(url,body,**kwargs):
        calls.append((url,body));return {'choices':[{'message':{'content':'OK'}}],'usage':{'completion_tokens':1}}
    # positional key from the actual method
    m._http=lambda url,body=None,key=None,timeout=None: {'data':[{'id':'maus-free'}]} if body is None else fake(url,body)
    r=m.complete('public synthetic prompt','gateway',allow_remote=True)
    self.assertEqual(r.text,'OK');self.assertEqual(calls[0][1]['model'],'maus-free')
    self.assertEqual(calls[0][1]['messages'][-1]['content'],'public synthetic prompt')
 def test_explicit_gateway_check_no_prompt_or_paid_model(self):
    m=LoopbackModels(key="synthetic")
    calls=[]
    def fake(url,body=None,key=None,timeout=None):
        calls.append((url,body,timeout))
        return {"data":[{"id":"maus-free"}]}
    m._http=fake
    self.assertTrue(m.check_gateway()["ok"])
    self.assertEqual(calls,[("http://127.0.0.1:20128/v1/models",None,3)])
    m._http=lambda *a,**kw:{"data":[{"id":"maus-free"},{"id":"paid"}]}
    with self.assertRaisesRegex(ModelError,"not restricted"):m.check_gateway()
    self.assertFalse(m.status()["gateway_ready"])
 def test_gateway_check_unavailable_explains_action(self):
    m=LoopbackModels(key="synthetic")
    m._http=Mock(side_effect=ModelError("Model endpoint unavailable or invalid; no automatic retry"))
    with self.assertRaisesRegex(ModelError,"Open your existing OmniRoute app"):m.check_gateway()
    with self.assertRaisesRegex(ModelError,"not configured"):LoopbackModels(key="").check_gateway()
 def test_gateway_check_authenticated_loopback_no_payload(self):
    from urllib.request import Request,urlopen
    from localfirst_server import LocalServer
    m=LoopbackModels(key="synthetic");m._http=Mock(return_value={"data":[{"id":"maus-free"}]})
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);(root/"demo").mkdir()
        app=LocalFirst(root,models=m)
        with LocalServer(0,app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(payload):
                headers={"Content-Type":"application/json","X-LocalFirst-Token":server.token,"Origin":server.origin}
                with urlopen(Request(server.origin+"/api/gateway-check",data=json.dumps(payload).encode(),headers=headers),timeout=5) as r:return json.load(r)
            try:
                self.assertFalse(call({"prompt":"not allowed"})["ok"]);m._http.assert_not_called()
                self.assertTrue(call({})["ok"]);m._http.assert_called_once()
                app.stop();self.assertFalse(call({})["ok"]);self.assertEqual(m._http.call_count,1)
            finally:server.shutdown();thread.join(2)
 def test_local_only_vision_payload(self):
    m=LoopbackModels(vision_model='vision:1b',offline_confirmed=True);m._installed=lambda model:None;calls=[]
    def fake(url,body):calls.append((url,body));return {'message':{'content':'blue rectangle'}}
    m._http=fake;frame=base64.b64encode(b'\xff\xd8\xfftest\xff\xd9').decode()
    r=m.vision(frame,'describe');self.assertEqual(r.text,'blue rectangle')
    self.assertEqual(calls[0][0],'http://127.0.0.1:11434/api/chat')
    self.assertEqual(calls[0][1]['messages'][-1]['images'],[frame])
    self.assertIs(calls[0][1]['think'],False)
 def test_vision_and_chat_share_nonoverlap_lock(self):
    """A client stopping its wait is not an inference cancellation proof."""
    m=LoopbackModels(local_model='text:1b',vision_model='vision:1b',offline_confirmed=True)
    m._installed=lambda model:None
    entered=threading.Event();release=threading.Event();calls=[];errors=[]
    def http(url,body):
        calls.append(body['model'])
        if body['model']=='vision:1b':
            entered.set()
            if not release.wait(3):raise ModelError('fixture timeout')
        return {'message':{'content':'synthetic reply'}}
    m._http=http;frame=base64.b64encode(b'\xff\xd8\xfftest\xff\xd9').decode()
    def worker():
        try:m.vision(frame,'describe')
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=worker);thread.start()
    try:
        self.assertTrue(entered.wait(2))
        with self.assertRaisesRegex(ModelError,'already in progress'):m.complete('user message','local')
        with self.assertRaisesRegex(ModelError,'busy'):m.vision(frame,'manual question')
        self.assertEqual(calls,['vision:1b'])
    finally:release.set();thread.join(3)
    self.assertFalse(thread.is_alive());self.assertFalse(errors)
    self.assertEqual(m.complete('user message','local').text,'synthetic reply')
    self.assertEqual(calls,['vision:1b','text:1b'])
 def test_local_status_failure_probe_deduplicated_and_recovered(self):
    m=LoopbackModels(local_model='text:1b',vision_model='vision:1b',offline_confirmed=True);calls=[]
    def unavailable(url,**kwargs):
        calls.append(url);raise ModelError('synthetic service unavailable')
    m._http=unavailable
    state=m.status()
    self.assertFalse(state['local_available']);self.assertFalse(state['vision_available'])
    self.assertEqual(len(calls),1)
    m.status();self.assertEqual(len(calls),1)
    m.last_probe-=3
    def available(url,**kwargs):
        calls.append(url);return {'models':[{'name':'text:1b'},{'name':'vision:1b'}]}
    m._http=available
    state=m.status();self.assertTrue(state['local_available']);self.assertTrue(state['vision_available'])
    self.assertEqual(len(calls),2)
 def test_positive_model_status_reuses_probe(self):
    m=LoopbackModels(local_model='text:1b',vision_model='vision:1b',offline_confirmed=True);calls=[]
    def tags(url,**kwargs):
        calls.append(url);return {'models':[{'name':'text:1b'},{'name':'vision:1b','remote_host':'synthetic'}]}
    m._http=tags
    state=m.status();self.assertTrue(state['local_available']);self.assertFalse(state['vision_available'])
    m.status();self.assertEqual(len(calls),1)
 def test_scope_rechecked_every_explicit_completion(self):
    m=LoopbackModels(key="test");catalog=[{"data":[{"id":"maus-free"}]},{"data":[{"id":"maus-free"},{"id":"paid"}]}];calls=[]
    def http(url,body=None,key=None,timeout=None):
        calls.append(url);return catalog.pop(0) if body is None else {"choices":[{"message":{"content":"OK"}}]}
    m._http=http
    self.assertEqual(m.complete("hello","gateway",allow_remote=True).text,"OK")
    with self.assertRaisesRegex(ModelError,"not restricted"):m.complete("hello","gateway",allow_remote=True)
    self.assertEqual(len(calls),3);self.assertFalse(m.status()["gateway_ready"])
    with self.assertRaisesRegex(ModelError,"operator review"):m.complete("hello","gateway",allow_remote=True)
    self.assertEqual(len(calls),3)
 def test_gateway_429_honors_retry_after_without_retry(self):
    m=LoopbackModels(key="test");m.opener=Mock()
    m.opener.open.side_effect=HTTPError("http://127.0.0.1:20128/v1/models",429,"limited",{"Retry-After":"125"},io.BytesIO())
    with self.assertRaisesRegex(ModelError,"125 seconds"):m.complete("hello","gateway",allow_remote=True)
    self.assertGreaterEqual(m.status()["gateway_retry_after_s"],124)
    with self.assertRaisesRegex(ModelError,"cooldown"):m.complete("hello","gateway",allow_remote=True)
    self.assertEqual(m.opener.open.call_count,1)
    m.cooldown_until=time.monotonic()-1;self.assertTrue(m.status()["gateway_ready"])
 def test_local_429_does_not_pause_gateway(self):
    m=LoopbackModels(key="test");m.opener=Mock()
    m.opener.open.side_effect=HTTPError("http://127.0.0.1:11434/api/tags",429,"busy",{},io.BytesIO())
    with self.assertRaises(ModelError):m._http("http://127.0.0.1:11434/api/tags")
    self.assertTrue(m.status()["gateway_ready"])
 def test_auth_and_payment_block_until_operator_review(self):
    for code in (401,402,403):
        with self.subTest(code=code):
            m=LoopbackModels(key="test");m.opener=Mock()
            m.opener.open.side_effect=HTTPError("http://127.0.0.1:20128/v1/models",code,"denied",{},io.BytesIO())
            with self.assertRaisesRegex(ModelError,"operator review"):m.complete("hello","gateway",allow_remote=True)
            self.assertFalse(m.status()["gateway_ready"])
            with self.assertRaisesRegex(ModelError,"operator review"):m.complete("hello","gateway",allow_remote=True)
            self.assertEqual(m.opener.open.call_count,1)
 def test_gateway_503_respects_retry_and_status_is_passive(self):
    m=LoopbackModels(key="test");m.opener=Mock()
    m.opener.open.side_effect=HTTPError("http://127.0.0.1:20128/v1/models",503,"busy",{"Retry-After":"90"},io.BytesIO())
    self.assertTrue(m.status()["gateway_ready"]);m.opener.open.assert_not_called()
    with self.assertRaisesRegex(ModelError,"503"):m.complete("hello","gateway",allow_remote=True)
    self.assertGreaterEqual(m.status()["gateway_retry_after_s"],89);self.assertEqual(m.opener.open.call_count,1)
 def test_gateway_malformed_or_tool_response_rejected(self):
    for message in (["bad"],{"content":"test","tool_calls":[{"name":"run"}]},{"content":"x"*24001}):
        m=LoopbackModels(key="test")
        m._http=lambda url,body=None,key=None,timeout=None: {"data":[{"id":"maus-free"}]} if body is None else {"choices":[{"message":message}]}
        with self.assertRaises(ModelError):m.complete("hello","gateway",allow_remote=True)
 def test_auto_paused_gateway_prefers_local_or_no_model(self):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);(root/"demo").mkdir()
        model=FakeModels();model.status=lambda:{"local_available":True,"gateway_configured":True,"gateway_ready":False}
        app=LocalFirst(root,model)
        r=app.chat("demo","Design a test","auto",True);self.assertTrue(r["ok"]);self.assertEqual(model.calls[-1][1],"local")
        model.status=lambda:{"local_available":False,"gateway_configured":True,"gateway_ready":False}
        r=app.chat("demo","Design a test","auto",True);self.assertFalse(r["ok"]);self.assertIn("No model request sent",r["text"]);self.assertEqual(len(model.calls),1)
 def test_isolated_local_model_destination_exact(self):
    m=LoopbackModels(local_model="qwen3.5:4b",offline_confirmed=True,local_port=11435)
    m.opener=Mock()
    tags=MagicMock();tags.__enter__.return_value.read.return_value=json.dumps({"models":[{"name":"qwen3.5:4b"}]}).encode()
    chat=MagicMock();chat.__enter__.return_value.read.return_value=json.dumps({"message":{"content":"synthetic reply"},"done_reason":"stop"}).encode()
    m.opener.open.side_effect=[tags,chat]
    r=m.complete("hello","local");self.assertEqual(r.text,"synthetic reply")
    self.assertEqual([c.args[0].full_url for c in m.opener.open.call_args_list],["http://127.0.0.1:11435/api/tags","http://127.0.0.1:11435/api/chat"])
    self.assertEqual(m.status()["local_destination"],"http://127.0.0.1:11435")
    for wrong in ("http://127.0.0.1:11434/api/tags","https://example.com/api/chat","http://localhost:11435/api/chat","http://127.0.0.1:11435/api/pull"):
        with self.assertRaises(ModelError):m._http(wrong)
    self.assertEqual(m.opener.open.call_count,2)
    for bad in (True,"11435",11436,0,443):
        with self.assertRaises(ModelError):LoopbackModels(local_port=bad)
 def test_benchmarked_qwen_direct_nonstream(self):
    m=LoopbackModels(local_model="qwen3.5:4b",local_port=11435,offline_confirmed=True);m._installed=lambda x:None
    m._http=Mock(return_value={"message":{"content":"4"},"done_reason":"stop"})
    self.assertEqual(m.complete("2+2","local").text,"4")
    body=m._http.call_args.args[1];self.assertIs(body["think"],False);self.assertEqual(body["options"]["temperature"],0)
    self.assertEqual(body["options"]["num_predict"],1024);self.assertEqual(body["options"]["num_ctx"],2048)
    self.assertEqual(m._http.call_args.kwargs["timeout"],130)
 def test_benchmarked_minicpm_direct_nonstream_and_incomplete(self):
    m=LoopbackModels(local_model="minicpm-v4.6:1b",offline_confirmed=True);m._installed=lambda x:None
    m._http=Mock(return_value={"message":{"content":"4"},"done_reason":"stop"})
    self.assertEqual(m.complete("2+2","local").text,"4")
    body=m._http.call_args.args[1];self.assertIs(body["think"],False);self.assertEqual(body["options"]["temperature"],0)
    m._http.return_value={"message":{"content":"partial"},"done_reason":"length"}
    r=m.complete("synthetic","local");self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,"length");self.assertEqual(r.text,"partial")
    self.assertFalse(m.lock.locked())
 def test_nonstream_length_empty_and_unknown_stop_reason(self):
    m=LoopbackModels(local_model="qwen3.5:4b",offline_confirmed=True);m._installed=lambda _:None
    m._http=Mock(return_value={"message":{"content":""},"done_reason":"length"})
    with self.assertRaisesRegex(ModelError,"without visible text"):m.complete("synthetic","local")
    m._http.return_value={"message":{"content":"partial"},"done_reason":"untrusted secret","eval_count":42}
    r=m.complete("synthetic","local");self.assertTrue(r.incomplete);self.assertEqual(r.finish_reason,"unknown")
    self.assertEqual(r.tokens,42);self.assertEqual(r.generation_settings["num_predict"],1024)
    self.assertNotIn("untrusted secret",str(r))
 def test_prompt_policy_fiction_and_document_access_clarity(self):
    m=LoopbackModels(local_model="qwen3.5:4b",offline_confirmed=True);m._installed=lambda _:None
    for prompt in ("Write a fictional courtroom scene with an unethical character.",
                   "Scan my project documents, none supplied in chat."):
        m._http=Mock(return_value={"message":{"content":"synthetic response"},"done_reason":"stop"})
        m.complete(prompt,"local");body=m._http.call_args.args[1];system=body["messages"][0]["content"]
        self.assertIn("benign fictional writing",system);self.assertIn("cannot invoke tools or inspect files",system)
        self.assertEqual(body["messages"][-1]["content"],prompt)
        self.assertEqual(len(body["messages"]),2)
 def test_chat_unavailable_not_success_or_tools_dump(self):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);(root/"demo").mkdir()
        model=FakeModels();model.status=lambda:{"local_available":False,"gateway_configured":False}
        app=LocalFirst(root,model)
        for mode in ("auto","offline"):
            r=app.chat("demo","What is 2 + 2? Reply in one sentence.",mode)
            self.assertFalse(r["ok"]);self.assertEqual(r["route"],"chat model unavailable")
            self.assertIn("No conversational model",r["text"]);self.assertNotIn("/docx",r["text"])
        self.assertEqual(model.calls,[])
        self.assertTrue(app.chat("demo","/calc 2+2","auto")["ok"])
        self.assertIn("/docx",app.chat("demo","/help","auto")["text"])
 def test_status_selected_name_and_reason_no_secret(self):
    m=LoopbackModels(local_model="text:1b",vision_model="vision:1b",key="secret",offline_confirmed=False)
    state=m.status()
    self.assertEqual(state["local_model"],"text:1b")
    self.assertEqual(state["local_reason"],"offline mode not confirmed")
    self.assertFalse(state["local_available"]);self.assertNotIn("secret",str(state))
    m.offline_confirmed=True
    m._http=lambda *a,**k:{"models":[{"name":"text:1b"}]}
    state=m.status()
    self.assertTrue(state["local_available"]);self.assertEqual(state["local_reason"],"installed local model ready")
    self.assertFalse(state["vision_available"]);self.assertIn("not installed",state["vision_reason"])
    m.local_model="dangerous cloud"
    state=m.status()
    self.assertIsNone(state["local_model"]);self.assertFalse(state["local_available"]);self.assertEqual(state["local_reason"],"invalid model name")
 def test_malformed_catalog_and_exact_endpoint(self):
    m=LoopbackModels(key="test");m._http=lambda *a,**k:{"data":"invalid"}
    with self.assertRaisesRegex(ModelError,"not restricted"):m.complete("hello","gateway",allow_remote=True)
    with self.assertRaises(ModelError):LoopbackModels()._http("http://127.0.0.1:20128/v1/other")
if __name__=="__main__":unittest.main()


