"""Built-in plugin registry and actual loopback permission checks."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_plugins import PluginRegistry,BUILTINS,PLANNED
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from test_core import FakeModels

class PluginTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"demo"/"notes").mkdir(parents=True)
        (self.root/"demo"/"sample.md").write_text("example document",encoding="utf-8")
        self.models=FakeModels()
        self.app=LocalFirst(self.root,self.models)
    def set(self,id,enabled):
        return self.app.plugin_preferences(id,enabled,self.app.plugins.snapshot()["revision"])
    def command(self,prompt):
        return self.app.chat("demo",prompt,"offline")
    def test_catalog_truthful(self):
        c=self.app.status()["plugins"]
        self.assertEqual(len(c["plugins"]),len(BUILTINS)+len(PLANNED))
        ids=set()
        for p in c["plugins"]:
            self.assertNotIn(p["id"],ids);ids.add(p["id"])
            if p["kind"]=="planned":
                self.assertEqual((p["enabled"],p["configurable"],p["commands"],p["state"]),(False,False,[],"planned"))
            else:
                self.assertTrue(p["configurable"]);self.assertEqual(p["source"],"LocalFirst bundled code")
        self.assertEqual(c["revision"],0)
    def test_ui_fixture_matches_real_catalog(self):
        fixture=Path(__file__).with_name("plugin_ui_fixture.json")
        with patch("localfirst_plugins.pdf_available",return_value=True):
            self.assertEqual(json.loads(fixture.read_text(encoding="utf-8")),PluginRegistry().snapshot(windows=False))
            windows=next(p for p in PluginRegistry().snapshot(windows=True)["plugins"] if p["id"]=="pdf-preview")
            self.assertEqual(windows["state"],"unavailable")
    def test_malformed_and_uninstalled_preference_no_change(self):
        before=self.app.plugins.snapshot()
        for id,enabled,revision in [("unknown",True,0),("github",True,0),("calculator","false",0),
                                    ("calculator",False,True),("calculator",False,-1),([],False,0)]:
            self.assertFalse(self.app.plugin_preferences(id,enabled,revision)["ok"])
            self.assertEqual(self.app.plugins.snapshot(),before)
    def test_every_planned_category_refuses_activation(self):
        before=self.app.plugins.snapshot()
        self.assertEqual(len(PLANNED),28)
        for id,_,_ in PLANNED:
            with self.subTest(id=id):
                self.assertFalse(self.app.plugin_preferences(id,True,0)["ok"])
                self.assertEqual(self.app.plugins.snapshot(),before)
    def test_calc_disable_explicit_implicit_stream_and_reenable(self):
        self.assertEqual(self.command("/calc 7*8")["text"],"56")
        self.assertTrue(self.set("calculator",False)["ok"])
        for q in ("/calc 7*8","Calculate 7*8","/CALC 7*8","/convert 2.5 kW to W","Convert 2.5 kW to W",'/power3 {"line_voltage_rms_v":415,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}'):
            self.assertFalse(self.command(q)["ok"])
            self.assertFalse(self.app.chat("demo",q,"auto",on_delta=lambda _:None)["ok"])
        self.assertFalse(self.app.plugin_preferences("calculator",True,0)["ok"])
        agent=next(a for a in self.app.status()["agents"]["agents"] if a["id"]=="calculator")
        self.assertEqual((agent["enabled"],agent["state"]),(False,"paused"))
        self.assertTrue(self.set("calculator",True)["ok"])
        self.assertEqual(self.command("/calc 7*8")["text"],"56")
    def test_documents_and_research_are_blocked_before_io(self):
        self.set("documents",False);self.set("public-research",False)
        with patch("localfirst_core.fetch_source") as fetch:
            for q in ("/find example","/read sample.md","/ask example","/source https://example.com","/web example"):
                self.assertFalse(self.command(q)["ok"])
            fetch.assert_not_called()
        self.assertFalse(self.models.calls)
        self.assertEqual(self.command("/calc 7*8")["text"],"56")
    def test_verification_and_simulation_independent(self):
        self.set("verification",False);self.set("rc-simulation",False)
        with patch("localfirst_core.execute_plan") as verify,patch("localfirst_core.simulate_rc") as simulate:
            self.assertFalse(self.command('/verify [{"check":"calc","expression":"7*8","equals":56}]')["ok"])
            self.assertFalse(self.command('/simulate rc {}')["ok"])
            verify.assert_not_called();simulate.assert_not_called()
    def test_revoked_proposal_cannot_return_after_reenable(self):
        proposal=self.command("/note Approved | example")["proposal"]
        self.set("notes",False)
        self.assertFalse(self.command("/note New | example")["ok"])
        self.set("notes",True)
        r=self.app.approve("demo",proposal["id"],proposal["digest"],True)
        self.assertFalse(r["ok"])
        self.assertFalse((self.root/"demo"/"notes"/"Approved.md").exists())
        p=self.command("/note Approved | example")["proposal"]
        self.assertTrue(self.app.approve("demo",p["id"],p["digest"],True)["ok"])
    def test_independent_proposal_not_revoked(self):
        proposal=self.command("/note Keep | example")["proposal"]
        self.set("calculator",False)
        self.assertTrue(self.app.approve("demo",proposal["id"],proposal["digest"],True)["ok"])
    def test_epoch_invalidates_inflight_after_reenable(self):
        p=self.app.plugins
        lease=p.acquire("/source")
        self.set("public-research",False);self.set("public-research",True)
        self.assertFalse(p.current(lease))
        self.assertTrue(p.current(p.acquire("/source")))
        # Deliberately simulate disable/re-enable while public read is running.
        def fake_fetch(_):
            self.set("public-research",False);self.set("public-research",True)
            return {"title":"old","excerpt":"discard","url":"https://example.com"}
        with patch("localfirst_core.fetch_source",side_effect=fake_fetch):
            r=self.command("/source https://example.com")
        self.assertFalse(r["ok"]);self.assertNotIn("discard\n",r["text"])
    def test_stop_and_idempotence(self):
        self.assertTrue(self.set("calculator",True)["ok"])
        self.assertEqual(self.app.plugins.snapshot()["revision"],0)
        self.app.stop()
        self.assertFalse(self.set("calculator",False)["ok"])
        self.app.resume()
        self.assertTrue(self.set("calculator",False)["ok"])
        self.assertFalse(self.command("/calc 1+2")["ok"])
        # New process defaults to existing built-ins, no durable grants.
        self.assertTrue(LocalFirst(self.root,FakeModels()).plugins.snapshot()["plugins"][0]["enabled"])

class PluginLoopbackTest(unittest.TestCase):
    def test_authenticated_status_settings_and_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"demo").mkdir()
            app=LocalFirst(root,FakeModels())
            with LocalServer(0,app) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                def call(path,body=None,token=True,origin=True):
                    headers={"Content-Type":"application/json"}
                    if token:headers["X-LocalFirst-Token"]=server.token
                    if origin:headers["Origin"]=server.origin
                    try:
                        with urlopen(Request(server.origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers),timeout=5) as response:
                            return response.status,json.loads(response.read())
                    except HTTPError as e:return e.code,json.loads(e.read())
                try:
                    settings={"id":"calculator","enabled":False,"revision":0}
                    self.assertEqual(call("/api/plugin-preferences",settings,token=False)[0],403)
                    self.assertEqual(call("/api/plugin-preferences",settings,origin=False)[0],403)
                    self.assertFalse(call("/api/plugin-preferences",{**settings,"url":"untrusted.invalid"})[1]["ok"])
                    self.assertTrue(call("/api/plugin-preferences",settings)[1]["ok"])
                    status=call("/api/status")[1]["plugins"]
                    self.assertEqual(status["revision"],1)
                    self.assertFalse(next(p for p in status["plugins"] if p["id"]=="calculator")["enabled"])
                    self.assertFalse(call("/api/chat",{"project":"demo","prompt":"/calc 7*8"})[1]["ok"])
                    self.assertTrue(call("/api/plugin-preferences",{"id":"calculator","enabled":True,"revision":1})[1]["ok"])
                    self.assertEqual(call("/api/chat",{"project":"demo","prompt":"/calc 7*8"})[1]["text"],"56")
                finally:
                    server.shutdown();worker.join(2)

if __name__=="__main__":unittest.main()
