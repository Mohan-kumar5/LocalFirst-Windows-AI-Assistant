"""Actual authenticated loopback endpoints, entirely synthetic account data."""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
from hover_mock_selector import MockSelector

class MockSelectorHTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'demo').mkdir()
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
        self.server=LocalServer(0,self.app);self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.t.join(2);self.tmp.cleanup()
        self.assertEqual(self.models.calls,[])
    def post(self,body,auth=True,origin=True,path="/api/mock-selector"):
        h={"Content-Type":"application/json"}
        if auth:h["X-LocalFirst-Token"]=self.server.token
        if origin:h["Origin"]=self.server.origin
        try:
            with urlopen(Request(self.server.origin+path,data=json.dumps(body).encode(),headers=h),timeout=4) as r:return r.status,json.load(r)
        except HTTPError as e:return e.code,json.load(e)
    def open(self):
        r=self.post({"op":"open","approved":True})[1];self.assertTrue(r["ok"]);return r
    def cmd(self,r,op,**kw):
        out=self.post(dict(op=op,session=r["session"],revision=r["revision"],**kw))[1];self.assertTrue(out["ok"],out);self.assertEqual(out["provider_requests"],0);return out
    def connected(self,r,p,n):
        r=self.cmd(r,"connect",provider=p,slot=n,approved=True)
        return self.cmd(r,"select",provider=p,slot=n,mode="chat")
    def test_every_primary_slot_distinct_history_no_provider_calls(self):
        r=self.open()
        labels={}
        for p in ("claude","gpt","gemini"):
            for n in range(1,6):
                r=self.connected(r,p,n);self.assertEqual(r["history"],[])
                label=f"synthetic-{p}-{n}";labels[p,n]=label
                r=self.cmd(r,"send",prompt=label)
                self.assertEqual(r["route"]["destination"],f"mock://{p}/slot/{n}")
        for (p,n),label in labels.items():
            r=self.cmd(r,"select",provider=p,slot=n,mode="fast")
            self.assertEqual(r["history"][0]["text"],label);self.assertEqual(len(r["history"]),2)
    def test_distinct_tab_session_and_signout(self):
        a=self.connected(self.open(),"gpt",1);b=self.connected(self.open(),"gpt",1)
        a=self.cmd(a,"send",prompt="synthetic A");self.assertNotEqual(a["session"],b["session"])
        b=self.cmd(b,"send",prompt="synthetic B")
        a=self.cmd(a,"signout",provider="gpt",slot=1);self.assertEqual(a["history"],[])
        b=self.cmd(b,"select",provider="gpt",slot=1,mode="chat");self.assertEqual(b["history"][0]["text"],"synthetic B")
        a=self.connected(a,"gpt",1);self.assertEqual(a["history"],[])
    def test_explicit_review_and_stale_revision(self):
        r=self.connected(self.open(),"claude",1);r=self.cmd(r,"send",prompt="synthetic handoff")
        r=self.connected(r,"gemini",5);self.assertEqual(r["history"],[])
        old=r;r=self.cmd(r,"review",provider="claude",slot=1,indices=[0])
        self.assertEqual(r["history"],[]);self.assertEqual(r["review"]["context"][0]["text"],"synthetic handoff")
        refused=self.post(dict(op="handoff",session=old["session"],revision=old["revision"],approved=True))[1]
        self.assertFalse(refused["ok"])
        r=self.cmd(r,"handoff",approved=True,excerpts=["synthetic handoff"]);self.assertEqual(r["history"][0]["role"],"reviewed-user")
        self.assertFalse(self.post(dict(op="handoff",session=r["session"],revision=r["revision"],approved=True))[1]["ok"])
    def test_redacted_exact_excerpts_no_hidden_copy_or_cross_slot(self):
        r=self.connected(self.open(),"gpt",1)
        r=self.cmd(r,"send",prompt="synthetic-private-prefix useful public fragment synthetic-private-tail")
        r=self.connected(r,"gpt",2);self.assertEqual(r["history"],[])
        r=self.cmd(r,"review",provider="gpt",slot=1,indices=[0,1])
        for bad in ({},{"excerpts":["forged",""]},{"excerpts":["",""]},{"excerpts":["useful public fragment"]}):
            denied=self.post(dict(op="handoff",session=r["session"],revision=r["revision"],approved=True,**bad))[1];self.assertFalse(denied["ok"])
        old=r;r=self.cmd(r,"handoff",approved=True,excerpts=["useful public fragment",""])
        self.assertEqual(r["history"],[{"role":"reviewed-user","text":"useful public fragment"}])
        self.assertFalse(self.post(dict(op="handoff",session=old["session"],revision=old["revision"],approved=True,excerpts=["useful public fragment",""]))[1]["ok"])
        r=self.cmd(r,"send",prompt="synthetic followup");self.assertIn("prior scoped messages: 1",r["history"][-1]["text"])
        self.assertNotIn("synthetic-private-prefix",str(r["history"]))
        r=self.cmd(r,"select",provider="gpt",slot=1,mode="chat");self.assertIn("synthetic-private-prefix",r["history"][0]["text"])
        r=self.cmd(r,"review",provider="gpt",slot=2,indices=[0])
        r=self.cmd(r,"handoff",approved=True,excerpts=["public fragment"]);self.assertEqual(r["history"][-1],{"role":"reviewed-user","text":"public fragment"})
        r=self.cmd(r,"review",provider="gpt",slot=2,indices=[0]);self.post({},path="/api/stop")
        self.assertFalse(self.post(dict(op="handoff",session=r["session"],revision=r["revision"],approved=True,excerpts=["useful public fragment"]))[1]["ok"])
        print(json.dumps({"actual_authenticated_http":True,"same_provider_distinct_slot":True,"redacted_exact_excerpt_only":True,"source_preserved":True,"stale_and_stop_refused":True,"provider_requests":0}))
    def test_text_only_receipt_excludes_risky_source_and_metadata(self):
        r=self.connected(self.open(),"gpt",1)
        samples=["synthetic benign fragment tail","synthetic credential: dummy-secret-value","synthetic path C:/fixture/private.txt","tool_output: generated fake output","attachment: synthetic file"]
        for text in samples:r=self.cmd(r,"send",prompt=text)
        r=self.connected(r,"gpt",2);self.assertEqual(r["history"],[])
        r=self.cmd(r,"review",provider="gpt",slot=1,indices=[0,2,4,6,8])
        self.assertEqual([m["excluded"] for m in r["review"]["context"]],[False,True,True,True,True])
        self.assertTrue(all(m["text"]=="" for m in r["review"]["context"][1:]))
        for extras in ({"excerpts":["benign fragment","dummy-secret-value","","",""]},{"excerpts":["benign fragment","","","",""],"attachment":{"path":"synthetic"}},{"excerpts":["benign fragment","","","",""],"tool_output":"synthetic"}):
            self.assertFalse(self.post(dict(op="handoff",session=r["session"],revision=r["revision"],approved=True,**extras))[1]["ok"])
        old=r;r=self.cmd(r,"handoff",approved=True,excerpts=["benign fragment","","","",""])
        self.assertEqual(r["history"],[{"role":"reviewed-user","text":"benign fragment"}])
        receipt=r["transfer_receipt"];self.assertEqual((receipt["selected"],receipt["copied"],receipt["omitted"],receipt["trimmed"],receipt["excluded_risky"]),(5,1,4,1,4))
        self.assertEqual(receipt["source"],{"provider":"gpt","slot":1});self.assertEqual(receipt["destination"],{"provider":"gpt","slot":2})
        self.assertTrue(all(receipt[k]==0 for k in ("attachments","tool_outputs","pending_work","provider_requests")))
        self.assertFalse(self.post(dict(op="handoff",session=old["session"],revision=old["revision"],approved=True,excerpts=["benign fragment","","","",""]))[1]["ok"])
        r=self.cmd(r,"select",provider="gpt",slot=1,mode="chat");self.assertEqual(r["history"][2]["text"],samples[1]);self.assertNotIn("transfer_receipt",r)
        print(json.dumps({"actual_authenticated_http":True,"risky_fixture_source_omitted":4,"copied":1,"receipt_redacted":True,"metadata_refused":True,"provider_requests":0}))
    def test_auth_schema_and_no_automatic_connection(self):
        self.assertEqual(self.post({"op":"open","approved":True},auth=False)[0],403)
        self.assertEqual(self.post({"op":"open","approved":True},origin=False)[0],403)
        r=self.open()
        for cmd in (dict(op="connect",provider="gpt",slot=1,approved=False),dict(op="select",provider="gpt",slot=1,mode="chat"),dict(op="connect",provider="gpt",slot=1,approved=True,credential="fake"),dict(op="connect",provider="gpt",slot=6,approved=True),dict(op="send",prompt="synthetic")):
            self.assertFalse(self.post(dict(session=r["session"],revision=r["revision"],**cmd))[1]["ok"])
        self.assertFalse(self.post(dict(op="cancel",session="0"*32,revision=0))[1]["ok"])
    def test_rate_limit_never_rotates_accounts_or_provider(self):
        r=self.connected(self.open(),"gpt",1);r=self.cmd(r,"connect",provider="gpt",slot=2,approved=True)
        r=self.cmd(r,"simulate_failure",reason="rate-limited")
        self.assertFalse(r["route"]["active_ready"]);self.assertEqual(r["route"]["active_account"],1)
        self.assertFalse(self.post(dict(op="select",session=r["session"],revision=r["revision"],provider="gpt",slot=2,mode="chat"))[1]["ok"])
        r=self.connected(r,"claude",1);self.assertEqual(r["history"],[])
    def test_stop_invalidates_all_sessions_resume_new_only(self):
        r=self.open();self.post({},path="/api/stop")
        self.assertFalse(self.post({"op":"open","approved":True})[1]["ok"])
        self.post({},path="/api/resume")
        self.assertFalse(self.post(dict(op="cancel",session=r["session"],revision=r["revision"]))[1]["ok"])
        self.open()

class MockSelectorBounds(unittest.TestCase):
    def test_bounded_sessions_expiry(self):
        clock=[0];m=MockSelector(lambda:clock[0]);keys=[m.dispatch({"op":"open","approved":True})["session"] for _ in range(8)]
        self.assertFalse(m.dispatch({"op":"open","approved":True})["ok"]);clock[0]=1801
        self.assertTrue(m.dispatch({"op":"open","approved":True})["ok"])
        self.assertFalse(m.dispatch({"op":"cancel","session":keys[0],"revision":0})["ok"])
