"""No Tk window, real loopback HTTP with synthetic model, no capture or desktop."""
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from hover_native_composer import (Answer, Cancel, ComposerError, ComposerState,
    LOCAL_ROUTE, LoopbackClient, PORTS, REASONS, TEXT_ONLY_PREFIX, TokenMeta,
    Turn, WorkArea, panel_geometry, parse_status, read_chat_stream, typed_question)
from localfirst_core import LocalFirst, fast_app_request, fast_arithmetic
from localfirst_models import Reply, ModelError
from localfirst_server import LocalServer
from localfirst_units import natural_conversion

MODEL="native-synthetic:1b"
DEST="http://127.0.0.1:11435"

def event(value):
    return (json.dumps(value,ensure_ascii=False)+"\n").encode()

def delta(text):return {"type":"delta","text":text}
def final(text,**kwargs):
    return {"type":"final","result":{"ok":True,"text":text,"route":LOCAL_ROUTE,"model":MODEL,**kwargs}}
def parse(events):
    chunks=[]
    result=read_chat_stream(io.BytesIO(b"".join(event(e) if isinstance(e,dict) else e for e in events)),Cancel(),MODEL,chunks.append)
    return result,chunks

class Synthetic:
    def __init__(self):
        self.calls=[];self.ready=True;self.name=MODEL;self.dest=DEST
        self.entered=threading.Event();self.release=threading.Event();self.finished=threading.Event()
    def status(self):
        return {"local_available":self.ready,"local_configured":self.ready,
            "local_model":self.name,"local_destination":self.dest,"gateway_configured":False,"vision_available":False}
    def complete(self,*args,**kwargs):raise AssertionError("Non-streaming or remote route not authorized")
    def complete_local_stream(self,prompt,*,history=None,on_delta,should_continue,**kwargs):
        self.calls.append((prompt,history,kwargs))
        assert prompt.startswith(TEXT_ONLY_PREFIX) and should_continue()
        assert fast_app_request(prompt) is None and fast_arithmetic(prompt) is None and natural_conversion(prompt) is None
        if prompt.endswith("hold cancellation"):
            on_delta("EARLY");self.entered.set()
            try:
                self.release.wait(4)
                on_delta(" LATE")
                return Reply("EARLY LATE",LOCAL_ROUTE,1,self.name)
            finally:self.finished.set()
        if prompt.endswith("incomplete test"):
            on_delta("தமிழ் ");on_delta("partial")
            return Reply("தமிழ் partial",LOCAL_ROUTE,1,self.name,incomplete=True,finish_reason="length")
        if prompt.endswith("missing model tag"):
            on_delta("answer without tag")
            return Reply("answer without tag",LOCAL_ROUTE,1,self.name,finish_reason="stop",model_identity="not_reported")
        if prompt.endswith("ordinary failure"):
            on_delta("unverified temporary")
            raise ModelError("Synthetic failure")
        on_delta("Hello ");on_delta("தமிழ்")
        return Reply("Hello தமிழ்",LOCAL_ROUTE,1,self.name,finish_reason="stop")

class ParserTests(unittest.TestCase):
    def test_model_identity_metadata_and_gateway_alias_refusal(self):
        for identity in ("not_reported","response_tag_matched"):
            r,chunks=parse([delta("example"),final("example",model_identity=identity)])
            self.assertEqual(r.model_identity,identity);self.assertEqual(chunks,["example"])
        for identity in ("gateway_alias_only",{},None):
            with self.assertRaisesRegex(ComposerError,"identity status"):
                parse([delta("example"),final("example",model_identity=identity)])

    def test_ports_and_explicit_open(self):
        for port in PORTS:
            client=LoopbackClient(port);opened=[]
            self.assertTrue(client.open_browser(lambda url,**kwargs:opened.append((url,kwargs)) or True))
            self.assertEqual(opened[0][0],f"http://127.0.0.1:{port}/")
        for port in [0,80,20128,11434,True,"8765"]:
            with self.assertRaises(ComposerError):LoopbackClient(port)
        with self.assertRaises(ComposerError):LoopbackClient(8765)._request("POST","/api/stop",Cancel())
        for unsafe in [{"project":"demo","prompt":TEXT_ONLY_PREFIX+"Q","mode":"gateway","allow_remote":True,"history":[]},
                       {"project":"demo","prompt":"/open calculator","mode":"local","allow_remote":False,"history":[]}]:
            with self.assertRaises(ComposerError):
                LoopbackClient(8765)._request("POST","/api/chat-stream",Cancel(),token="x"*43,body=json.dumps(unsafe).encode())
    def test_prompt_rejects_commands_and_action_aliases(self):
        for value in ["/open calculator"," /note title | text","Open calculator","please launch notepad",
                      "calculator open pannunga","கால்குலேட்டரை திற","click here","can you send an email",
                      "save a file now","explain\n/github a/b","password: abcdefghijklmnop","a\x00b","", "a"*6001]:
            with self.subTest(value=value[:40]),self.assertRaises(ComposerError):typed_question(value)
        self.assertEqual(typed_question("Write Python code explaining DWT"),"Write Python code explaining DWT")
        self.assertEqual(typed_question("What is 2+2?"),"What is 2+2?")
        self.assertEqual(typed_question("தமிழில் விளக்கம்"),"தமிழில் விளக்கம்")
    def test_token_meta_exact(self):
        p=TokenMeta();p.feed('<meta name="localfirst-token" content="'+"a"*43+'">')
        self.assertEqual(p.token(),"a"*43)
        p.feed('<meta name="localfirst-token" content="'+"b"*43+'">')
        with self.assertRaises(ComposerError):p.token()
        with self.assertRaises(ComposerError):TokenMeta().token()
    def test_status_requires_local_identity_and_offline_confirmation(self):
        data={"projects":["demo"],"stopped":False,"models":Synthetic().status()}
        self.assertTrue(parse_status(data).available)
        for k,v in [("local_destination","https://example.com"),("local_model","remote-cloud"),
                    ("local_available",False),("local_configured",False)]:
            d={**data,"models":{**data["models"],k:v}}
            self.assertFalse(parse_status(d).available)
        self.assertFalse(parse_status({**data,"stopped":True}).available)
        with self.assertRaises(ComposerError):parse_status({**data,"projects":["../secret"]})
    def test_complete_and_all_explicit_partial_reasons(self):
        r,chunks=parse([delta("Hello "),delta("தமிழ்"),final("Hello தமிழ்")])
        self.assertTrue(r.complete);self.assertEqual(chunks,["Hello ","தமிழ்"])
        for reason in REASONS:
            r,_=parse([delta("partial"),final("partial",ok=False,incomplete=True,finish_reason=reason)])
            self.assertTrue(r.incomplete);self.assertFalse(r.complete);self.assertEqual(r.finish_reason,reason)
        r,_=parse([delta("unverified"),final("error",ok=False)])
        self.assertFalse(r.complete);self.assertEqual(r.text,"error")
    def test_reject_malformed_or_action_or_wrong_identity(self):
        malformed=[
            [delta("x")],[delta("x"),final("y")],[final("no delta")],
            [delta("x"),final("x",model="other")],[delta("x"),final("x",route="remote")],
            [delta("x"),final("x",proposal={"id":"bad"})],
            [delta("x"),final("x",incomplete=True,finish_reason="length")],
            [delta("x"),final("x",ok=False,incomplete=True,finish_reason="bad")],
            [delta("x"),final("y",ok=False,incomplete=True,finish_reason="length")],
            [delta("x"),final("x"),delta("late")],
            [b'{"type":"delta","text":"x","text":"y"}\n'],
            [b'{"type":"delta","text":"x"}'],[b'\xff\n'],
            [delta("x"*48001)], [{"type":"delta","text":"x","action":"bad"}],
        ]
        for i,sequence in enumerate(malformed):
            with self.subTest(i=i),self.assertRaises(ComposerError):parse(sequence)
    def test_geometry_primary_and_small_area(self):
        area=WorkArea(0,0,1024,600)
        self.assertEqual(panel_geometry(area,False),(498,16,510,115))
        self.assertEqual(panel_geometry(area,True,900,580),(484,0,540,600))
        self.assertEqual(panel_geometry(WorkArea(20,10,320,250),True,-99,-99),(20,10,300,240))
        with self.assertRaises(ValueError):WorkArea(0,0,0,1)

class RealServerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        (root/"demo"/"notes").mkdir(parents=True);self.root=root;self.models=Synthetic();self.launches=[]
        def forbidden(app):self.launches.append(app);raise AssertionError("Desktop action forbidden")
        self.assistant=LocalFirst(root,models=self.models,launcher=forbidden)
        self.server=LocalServer(0,self.assistant)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        class FixtureClient(LoopbackClient):allowed_ports=(self.server.server_port,)
        self.client=FixtureClient(self.server.server_port)
    def tearDown(self):
        self.models.release.set();self.server.shutdown();self.server.server_close();self.thread.join(2)
        self.assertEqual(self.launches,[]);self.assertEqual(list((self.root/"demo"/"notes").iterdir()),[])
        self.temp.cleanup()
    def await_state(self,state,predicate=lambda s:not s.running):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            state.poll()
            if predicate(state):return
            time.sleep(.005)
        self.fail("State did not settle")
    def start_state(self):
        state=ComposerState(self.client);self.assertTrue(state.refresh());self.await_state(state)
        self.assertTrue(state.can_send);return state
    def test_auth_status_and_real_local_stream(self):
        ready=self.client.readiness(Cancel());self.assertTrue(ready.available);self.assertEqual(ready.projects,("demo",))
        chunks=[];r=self.client.chat("Explain DWT","demo",ready,(),Cancel(),chunks.append)
        self.assertTrue(r.complete);self.assertEqual(r.task_state,"done");self.assertEqual(chunks,["Hello ","தமிழ்"])
        self.assertEqual(self.models.calls[0][0],TEXT_ONLY_PREFIX+"Explain DWT")
        self.assertEqual(self.models.calls[0][1],[])
        self.assertEqual(self.assistant.tasks.snapshot()[-1]["state"],"done")
    def test_no_model_no_send_and_action_guard_before_request(self):
        ready=self.client.readiness(Cancel());self.models.ready=False
        with self.assertRaises(ComposerError):self.client.chat("Explain","demo",ready,(),Cancel(),lambda x:None)
        self.assertEqual(self.models.calls,[])
        self.models.ready=True;state=self.start_state()
        self.assertFalse(state.send("/open calculator"));self.assertFalse(state.send("open calculator"))
        self.assertFalse(state.send("please send email"));self.assertFalse(state.running)
        self.assertEqual(self.models.calls,[]);self.assertEqual(self.assistant.tasks.snapshot(),[])
    def test_missing_model_tag_visible_but_not_reused(self):
        state=self.start_state()
        self.assertTrue(state.send("missing model tag"));self.await_state(state)
        self.assertEqual(state.turns[-1].state,"unverified_model")
        self.assertIn("model tag not reported",state.status);self.assertIn("answer without tag",state.display_text())
        self.assertEqual(state.completed_history(),())
        self.assertTrue(state.send("next question"));self.await_state(state)
        self.assertEqual(self.models.calls[-1][1],[])
    def test_local_history_and_incomplete_isolation(self):
        state=self.start_state()
        self.assertTrue(state.send("first question"));self.await_state(state)
        self.assertEqual(state.completed_history(),(("first question","Hello தமிழ்"),))
        self.assertTrue(state.send("incomplete test"));self.await_state(state)
        self.assertEqual(state.turns[-1].state,"incomplete");self.assertIn("Incomplete answer",state.status)
        self.assertIn("தமிழ் partial",state.display_text());self.assertEqual(len(state.completed_history()),1)
        self.assertTrue(state.send("next question"));self.await_state(state)
        self.assertEqual(self.models.calls[-1][1],[{"role":"user","content":"first question"},{"role":"assistant","content":"Hello தமிழ்"}])
        self.assertTrue(state.clear());self.assertEqual(state.completed_history(),())
    def test_cancel_own_wait_discards_late_no_global_stop(self):
        state=self.start_state();self.assertTrue(state.send("hold cancellation"))
        self.assertTrue(self.models.entered.wait(3))
        self.await_state(state,lambda s:s.partial=="EARLY")
        self.assertTrue(state.stop_wait());self.assertIn("provider may still continue",state.status)
        self.assertFalse(state.can_send);self.assertFalse(state.send("another"))
        self.models.release.set();self.await_state(state)
        self.assertTrue(self.models.finished.wait(2));state.poll()
        self.assertFalse(self.assistant.approvals.stopped)
        self.assertEqual(state.turns[-1].state,"cancelled");self.assertNotIn("LATE",state.display_text())
        self.assertEqual(state.completed_history(),())
    def test_changed_model_requires_refresh_and_clears_prior_context(self):
        state=self.start_state();self.assertTrue(state.send("first"));self.await_state(state)
        self.models.name="different:1b";self.assertTrue(state.send("second"));self.await_state(state)
        self.assertIsNone(state.ready);self.assertEqual(len(self.models.calls),1)
        self.assertTrue(state.refresh());self.await_state(state)
        self.assertEqual(state.ready.model,"different:1b");self.assertEqual(state.completed_history(),())
    def test_failure_and_stale_generation_never_context(self):
        state=self.start_state();self.assertTrue(state.send("ordinary failure"));self.await_state(state)
        self.assertEqual(state.turns[-1].state,"failed");self.assertNotIn("unverified temporary",state.display_text())
        self.assertEqual(state.completed_history(),())
        state.events.put((state.generation-1,"result",Answer("stale",True)));state.poll()
        self.assertNotIn("stale",state.display_text())
        state.close();self.assertEqual(state.turns,[]);self.assertFalse(state.send("new"))

if __name__=="__main__":unittest.main()
