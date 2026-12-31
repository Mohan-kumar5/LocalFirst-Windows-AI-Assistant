"""Educational balanced power; independent per-phase phasor reference."""
import cmath,json,math,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from unittest.mock import patch
from localfirst_power import calculate_power3,EXAMPLE
from localfirst_core import LocalFirst
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from test_core import FakeModels

def payload(v=415,i=10,pf=.8,kind="lagging"):
    return json.dumps({"line_voltage_rms_v":v,"line_current_rms_a":i,"power_factor":pf,"pf_type":kind})

class PowerTests(unittest.TestCase):
    def test_example(self):
        r=calculate_power3(payload());self.assertTrue(r["ok"])
        self.assertAlmostEqual(float(r["apparent_va"]),7188.01085141084,places=8)
        self.assertAlmostEqual(float(r["active_w"]),5750.40868112867,places=8)
        self.assertAlmostEqual(float(r["reactive_var"]),4312.80651084650,places=8)
        self.assertIn("Ideal balanced sinusoidal load only",r["text"])
    def test_independent_per_phase_complex_power_reference(self):
        count=0
        for v in (24,230,415,11000,33000):
            for i in (0,.25,10,120):
                for pf,kind in [(0,"lagging"),(0,"leading"),(.2,"lagging"),(.5,"leading"),(.8,"lagging"),(.95,"leading"),(.9999,"lagging"),(1,"unity")]:
                    r=calculate_power3(payload(v,i,pf,kind))
                    # Independently derive three times the single-phase voltage
                    # phasor times conjugate of the current phasor, star equivalent.
                    phase_angle=math.acos(pf)*(1 if kind=="leading" else -1)
                    ref=3*(v/math.sqrt(3))*cmath.rect(i,phase_angle).conjugate()
                    for val,expected in ((r["active_w"],ref.real),(r["reactive_var"],ref.imag),(r["apparent_va"],abs(ref))):
                        self.assertTrue(math.isclose(float(val),expected,rel_tol=1e-12,abs_tol=1e-8))
                    self.assertTrue(r["ok"]);count+=1
        self.assertEqual(count,160)
    def test_leading_lagging_unity_zero(self):
        lag=calculate_power3(payload(kind="lagging"));lead=calculate_power3(payload(kind="leading"))
        self.assertEqual(lag["active_w"],lead["active_w"]);self.assertEqual(lag["reactive_var"],lead["reactive_var"].copy_negate())
        uni=calculate_power3(payload(pf=1,kind="unity"));self.assertEqual(uni["reactive_var"],0);self.assertEqual(uni["active_w"],uni["apparent_va"])
        zero=calculate_power3(payload(i=0));self.assertEqual((zero["active_w"],zero["apparent_va"],zero["reactive_var"]),(0,0,0))
    def test_near_unity_and_bounds(self):
        arg='{"line_voltage_rms_v":10000000,"line_current_rms_a":10000000,"power_factor":0.999999999999999999999999,"pf_type":"lagging"}'
        r=calculate_power3(arg);self.assertTrue(r["ok"]);self.assertGreater(r["reactive_var"],0)
        self.assertLess(r["identity_residual_va2"],r["identity_tolerance_va2"])
    def test_invalid_values_malformed_and_sign_refused(self):
        args=[payload(v=0),payload(v=-415),payload(i=-1),payload(i=True),payload(v="415"),
              payload(v=1e8),payload(i=1e-7),payload(pf=1.1),payload(pf=-.1),payload(pf=1),
              payload(pf=.8,kind="unity"),payload(kind="unknown"),payload(pf=float("nan")),payload(v=float("inf")),
              '{"line_voltage_rms_v":415,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging","extra":1}',
              '{"line_voltage_rms_v":415,"line_voltage_rms_v":400,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}',
              '{"line_voltage_rms_v":1e9999999,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}',
              '{"phase_voltage_v":240,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}',
              "[]","not json"]
        for arg in args:
            with self.subTest(arg=arg),self.assertRaises(PolicyError):calculate_power3(arg)
    def test_stop_before_and_after(self):
        with self.assertRaises(PolicyError):calculate_power3(payload(),should_continue=lambda:False)
        it=iter([True,False])
        with self.assertRaises(PolicyError):calculate_power3(payload(),should_continue=lambda:next(it))
    def test_real_http_and_plugin_disable_no_model(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"demo").mkdir();models=FakeModels();app=LocalFirst(root,models)
            with LocalServer(0,app) as server:
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                def call(prompt):
                    data=json.dumps({"project":"demo","prompt":prompt,"mode":"gateway","allow_remote":True}).encode()
                    headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                    with urlopen(Request(server.origin+"/api/chat-stream",data=data,headers=headers),timeout=5) as r:
                        events=[json.loads(line) for line in r]
                    self.assertEqual(len(events),1);self.assertEqual(events[0]["type"],"final")
                    return events[0]["result"]
                try:
                    r=call(EXAMPLE);self.assertTrue(r["ok"]);self.assertEqual(r["route"],"local three-phase power calculation")
                    self.assertIn("5750.40868 W",r["text"]);self.assertFalse(call("/power3 "+payload(pf=2))["ok"])
                    self.assertTrue(app.plugin_preferences("calculator",False,0)["ok"])
                    with patch("localfirst_core.calculate_power3") as calculate:
                        self.assertFalse(call(EXAMPLE)["ok"]);calculate.assert_not_called()
                    self.assertFalse(models.calls)
                finally:server.shutdown();t.join(2)

if __name__=="__main__":unittest.main()
