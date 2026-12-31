import json,math,tempfile,unittest
from pathlib import Path
from localfirst_simulation import simulate_rc
from localfirst_policy import PolicyError
from localfirst_core import LocalFirst
from test_core import FakeModels

BASE=dict(resistance_ohm=1000,capacitance_f=.000001,source_v=5,duration_s=.005,steps=100)
def arg(**updates):return "rc "+json.dumps(BASE|updates)

class TestSimulation(unittest.TestCase):
    def test_verified_run(self):
        result=simulate_rc(arg())
        self.assertTrue(result["ok"])
        self.assertAlmostEqual(result["final_v"],5*(1-math.exp(-5)),places=6)
        self.assertEqual(len(result["samples"]),11)
        self.assertLessEqual(result["max_error_v"],result["tolerance_v"])
    def test_scaled_time_constants(self):
        for r,c in [(10,1e-9),(1e6,.01),(330,.000047)]:
            with self.subTest(r=r,c=c):
                result=simulate_rc(arg(resistance_ohm=r,capacitance_f=c,duration_s=2*r*c,steps=40,source_v=12))
                self.assertTrue(result["ok"])
                self.assertAlmostEqual(result["final_v"],12*(-math.expm1(-2)),places=5)
    def test_reject_unknown_or_non_numeric(self):
        for input_data in [arg(extra="file"),arg(source_v="5"),arg(steps=True),arg(source_v=float("nan")),arg(resistance_ohm=0),arg(steps=4001),arg(duration_s=1000),arg(steps=20),arg(source_v=25),arg(steps=20.0),arg(capacitance_f=-1),arg(duration_s=.000001),"run {}","rc {","rc "+json.dumps(BASE).replace('"steps": 100','"steps":100,"steps":200')]:
            with self.subTest(data=input_data):
                with self.assertRaises(PolicyError):simulate_rc(input_data)
    def test_cancel_during(self):
        checks=iter([True]*7+[False])
        with self.assertRaisesRegex(PolicyError,"stopped"):simulate_rc(arg(),should_continue=lambda:next(checks))
    def test_no_model_no_write_and_scoped_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"demo").mkdir();m=FakeModels();a=LocalFirst(root,m)
            result=a.chat("demo","/simulate "+arg(),"gateway",True)
            self.assertTrue(result["ok"]);self.assertEqual(result["route"],"local numerical RC simulation")
            self.assertIn("PASS",result["text"]);self.assertFalse(m.calls)
            self.assertEqual(list((root/"demo").iterdir()),[])
            self.assertFalse(a.chat("missing","/simulate "+arg())["ok"])
            a.stop();self.assertFalse(a.chat("demo","/simulate "+arg())["ok"])
            self.assertFalse(m.calls)
    def test_maximum_steps_bounded(self):
        result=simulate_rc(arg(steps=4000,duration_s=.02))
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps"],4000)
