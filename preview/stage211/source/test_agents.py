"""Agent preference foundation: no account sign-in, credential or network use."""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_agents import AgentRegistry,AGENT_IDS
from localfirst_policy import PolicyError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class AgentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry=AgentRegistry()
        self.models={"local_available":True,"vision_available":True,"gateway_configured":True,"gateway_ready":True}
    def snapshot(self):return self.registry.snapshot(self.models)
    def slots(self):return {p["id"]:p["selected_slot"] for p in self.snapshot()["providers"]}
    def test_default_order_provider_slots_and_distinct_roles(self):
        s=self.snapshot();self.assertEqual(s["preferences"][:3],["claude","gpt","gemini"])
        self.assertEqual([len(p["slots"]) for p in s["providers"]],[5,5,5,1,1,1,1,1,3,3])
        ids=[a["id"] for a in s["agents"]]
        self.assertEqual(len(ids),25);self.assertEqual(set(ids),AGENT_IDS);self.assertEqual(len(ids),len(set(ids)))
        for p in s["providers"]:self.assertTrue(all(v["state"]=="unconnected" for v in p["slots"]))
        self.assertTrue(all(not a["enabled"] for a in s["agents"] if a["kind"]=="provider"))
        self.assertIn("ACP v1 offline protocol fixture",next(a for a in s["agents"] if a["id"]=="antigravity")["detail"])
    def test_configuration_exact_and_atomic(self):
        slots=self.slots();slots["claude"]=5;slots["gpt"]=2
        self.registry.configure(["gemini","seyvi","claude"],slots)
        s=self.snapshot();self.assertEqual(s["preferences"],["gemini","seyvi","claude"]);self.assertEqual(self.slots()["claude"],5)
        bad=dict(slots,gpt=6)
        with self.assertRaises(PolicyError):self.registry.configure(["gpt"],bad)
        self.assertEqual(self.snapshot(),s)
    def test_new_provider_manual_preferences_never_enable_route(self):
        slots=self.slots();slots["antigravity"]=3;slots["copilot"]=3
        self.registry.configure(["antigravity","copilot","seyvi"],slots)
        s=self.snapshot();self.assertEqual(s["preferences"],["antigravity","copilot","seyvi"])
        self.assertEqual(self.slots()["antigravity"],3)
        for a in s["agents"]:
            if a["id"] in ("antigravity","copilot"):
                self.assertEqual(a["state"],"unconnected")
                self.assertFalse(a["enabled"]);self.assertNotIn("mode",a)
        self.assertEqual(sum(len(p["slots"]) for p in s["providers"]),26)
        self.assertEqual(len(s["providers"]),10)
    def test_stale_roster_and_new_slot_limits_fail_atomically(self):
        slots=self.slots();slots["antigravity"]=2
        self.registry.configure(["antigravity","copilot"],slots);before=self.snapshot()
        stale={k:v for k,v in slots.items() if k not in ("antigravity","copilot")}
        for invalid in (stale,dict(slots,antigravity=4),dict(slots,antigravity=0),dict(slots,copilot=4),dict(slots,antigravity=True),dict(slots,copilot="token")):
            with self.subTest(invalid=invalid),self.assertRaises(PolicyError):
                self.registry.configure(["seyvi"],invalid)
            self.assertEqual(self.snapshot(),before)
    def test_invalid_unknown_and_duplicate_rank(self):
        for value in ([],["claude","claude"],["unknown"],["claude","gpt","gemini","seyvi","groq","kimi"],["claude",1],"claude"):
            with self.subTest(value=value),self.assertRaises(PolicyError):self.registry.configure(value,self.slots())
    def test_no_credentials_or_extra_profiles(self):
        for value in (dict(self.slots(),claude="password"),dict(self.slots(),openrouter=2),dict(self.slots(),gpt=True),
                      dict(self.slots(),secret=1),{"claude":1}):
            with self.subTest(value=value),self.assertRaises(PolicyError):self.registry.configure(["seyvi"],value)
        self.assertNotIn("password",json.dumps(self.snapshot()))
    def test_own_ai_local_only_and_capability_status(self):
        agents={a["id"]:a for a in self.snapshot()["agents"]}
        self.assertTrue(agents["seyvi"]["enabled"]);self.assertFalse(agents["seyvi"]["remote_allowed"])
        self.assertEqual(agents["free-gateway"]["state"],"configured")
        self.assertTrue(agents["screen"]["enabled"]);self.assertFalse(agents["launch"]["enabled"])
        agents={a["id"]:a for a in self.registry.snapshot({"gateway_configured":True,"gateway_ready":False})["agents"]}
        self.assertFalse(agents["free-gateway"]["enabled"]);self.assertFalse(agents["screen"]["enabled"])
        self.assertFalse(agents["local-chat"]["enabled"]);self.assertTrue(agents["seyvi"]["enabled"])
    def test_stopped_no_enabled_agents(self):
        s=self.registry.snapshot(self.models,windows=True,stopped=True)
        self.assertTrue(all(not a["enabled"] for a in s["agents"]))
    def test_snapshot_is_copy_and_restart_not_persistent(self):
        s=self.snapshot();s["preferences"][0]="gpt";s["providers"][0]["slots"][0]["state"]="connected"
        self.assertEqual(self.snapshot()["preferences"][0],"claude")
        self.assertEqual(self.snapshot()["providers"][0]["slots"][0]["state"],"unconnected")
        self.registry.configure(["seyvi"],self.slots());self.assertEqual(AgentRegistry().snapshot(self.models)["preferences"][0],"claude")
    def test_http_auth_atomic_and_no_model_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"demo").mkdir();models=FakeModels();app=LocalFirst(root,models)
            server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(path,body=None,auth=True,origin=True):
                headers={"Content-Type":"application/json"}
                if auth:headers["X-LocalFirst-Token"]=server.token
                if origin:headers["Origin"]=server.origin
                try:
                    with urlopen(Request(server.origin+path,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=5) as r:return r.status,json.load(r)
                except HTTPError as e:return e.code,json.load(e)
            try:
                _,s=call("/api/status");self.assertEqual(s["agents"]["preferences"][:3],["claude","gpt","gemini"])
                data={"preferences":["seyvi","gpt","antigravity","copilot"],"profiles":dict(self.slots(),antigravity=3,copilot=3)}
                self.assertEqual(call("/api/agent-preferences",data,auth=False)[0],403)
                self.assertEqual(call("/api/agent-preferences",data,origin=False)[0],403)
                self.assertFalse(call("/api/agent-preferences",dict(data,credential="no"))[1]["ok"])
                self.assertTrue(call("/api/agent-preferences",data)[1]["ok"])
                self.assertEqual(call("/api/status")[1]["agents"]["preferences"],["seyvi","gpt","antigravity","copilot"])
                s=call("/api/status")[1]["agents"]
                self.assertEqual(next(p for p in s["providers"] if p["id"]=="antigravity")["selected_slot"],3)
                self.assertEqual(next(p for p in s["providers"] if p["id"]=="copilot")["selected_slot"],3)
                self.assertIn("ACP v1 offline protocol fixture",next(a for a in s["agents"] if a["id"]=="antigravity")["detail"])
                self.assertTrue(all(not a["enabled"] for a in s["agents"] if a["kind"]=="provider"))
                stale={k:v for k,v in data["profiles"].items() if k not in ("antigravity","copilot")}
                self.assertFalse(call("/api/agent-preferences",dict(data,profiles=stale))[1]["ok"])
                self.assertEqual(call("/api/status")[1]["agents"],s)
                call("/api/stop",{});self.assertFalse(call("/api/agent-preferences",dict(data,preferences=["gemini"]))[1]["ok"])
                self.assertEqual(call("/api/status")[1]["agents"]["preferences"],["seyvi","gpt","antigravity","copilot"])
                self.assertEqual(models.calls,[])
            finally:server.shutdown();server.server_close();thread.join(2)
if __name__=="__main__":unittest.main()
