"""Actual authenticated loopback voltage-event analysis, generated samples only."""
import hashlib,json,math,re,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def samples(amplitudes,*,dt_us=1000,n=20):
    # Equal positive/negative square-wave samples: exact known RMS.
    rows=["time_s,voltage_v"]
    for block,a in enumerate(amplitudes):
        for j in range(n):
            rows.append(f"{((block*n+j)*dt_us)/1e6:.6f},{a if j<n//2 else -a}")
    return ("\n".join(rows)+"\n").encode()

class Events(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"events.csv";self.file.write_bytes(samples([100,80,75,100,120,130,90,110,0]))
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):
        self.assertEqual(self.models.calls,[])
    def command(self,**extra):
        d=dict(file="events.csv",fundamental_hz=50,periods_per_window=1,nominal_voltage_v=100,lower_ratio=0.9,upper_ratio=1.1)
        d.update(extra);return "/csv-waveevents "+json.dumps(d)
    def test_actual_authenticated_http_grouped_events(self):
        digest=hashlib.sha256(self.file.read_bytes()).hexdigest()
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                req=Request(server.origin+"/api/chat-stream",data=json.dumps({"project":"demo","prompt":self.command(expected_sha256=digest),"mode":"offline","allow_remote":False}).encode(),headers={"Origin":server.origin,"X-LocalFirst-Token":server.token,"Content-Type":"application/json"})
                with build_opener(ProxyHandler({})).open(req,timeout=7) as r:
                    self.assertEqual(r.status,200);out=[json.loads(x) for x in r][-1]["result"]
                self.assertTrue(out["ok"],out);self.assertEqual(out["route"],"local voltage RMS event analysis")
                t=out["text"]
                for line in ("Window count: 9","Sag windows: 3; swell windows: 2; in-band windows: 4","SAG windows 2–3: start 0.02 s; end 0.06 s; duration 0.04 s; minimum RMS 75 V; maximum RMS 80 V","SWELL windows 5–6: start 0.08 s; end 0.12 s; duration 0.04 s; minimum RMS 120 V; maximum RMS 130 V","SAG windows 9–9: start 0.16 s; end 0.18 s; duration 0.02 s; minimum RMS 0 V; maximum RMS 0 V",digest):
                    self.assertIn(line,t)
                print(json.dumps({"authenticated_loopback":True,"generated_samples":True,"result":out,"provider_requests":0},ensure_ascii=False))
            finally:server.shutdown();thread.join(2)
        self.assertEqual(hashlib.sha256(self.file.read_bytes()).hexdigest(),digest)
        self.assertEqual(set(self.project.iterdir()),{self.file})
    def test_60_hz_three_period_windows_and_exact_limits(self):
        self.file.write_bytes(samples([90,110,89,111],dt_us=100,n=500))
        out=self.app.chat("demo",self.command(fundamental_hz=60,periods_per_window=3))
        self.assertTrue(out["ok"],out);self.assertIn("Sag windows: 1; swell windows: 1; in-band windows: 2",out["text"])
        self.assertFalse(self.app.chat("demo",self.command(fundamental_hz=60,periods_per_window=1))["ok"])
    def test_sinusoidal_rms_and_first_sample_alignment(self):
        rows=["time_s,voltage_v"]
        for k,a in enumerate([230,184,172.5,230,276]):
            for j in range(40):
                rows.append(f"{0.125+(k*40+j)*0.0005:.6f},{a*math.sqrt(2)*math.sin(math.tau*j/40+.37):.15g}")
        self.file.write_text("\n".join(rows)+"\n")
        out=self.app.chat("demo",self.command(nominal_voltage_v=230))
        self.assertTrue(out["ok"],out)
        self.assertIn("Sag windows: 2; swell windows: 1; in-band windows: 2",out["text"])
        sag=re.search(r"SAG windows 2–3: start 0.145 s; end 0.185 s; duration 0.04 s; minimum RMS approximately ([0-9.]+) V; maximum RMS approximately ([0-9.]+) V",out["text"])
        swell=re.search(r"SWELL windows 5–5: start 0.205 s; end 0.225 s; duration 0.02 s; minimum RMS approximately ([0-9.]+) V",out["text"])
        self.assertIsNotNone(sag);self.assertIsNotNone(swell)
        self.assertAlmostEqual(float(sag[1]),172.5,places=8);self.assertAlmostEqual(float(sag[2]),184,places=8)
        self.assertAlmostEqual(float(swell[1]),276,places=8)
    def test_refuse_invalid_inputs_and_remote(self):
        for key,value in [("nominal_voltage_v",True),("nominal_voltage_v",0),("lower_ratio",1),("upper_ratio",1),("lower_ratio",0),("periods_per_window",False),("fundamental_hz",55),("expected_sha256","0"*64),("file","../events.csv"),("extra",1)]:
            self.assertFalse(self.app.chat("demo",self.command(**{key:value}))["ok"],key)
        for mode,remote in [("local",False),("gateway",True),("offline",True)]:self.assertFalse(self.app.chat("demo",self.command(),mode,remote)["ok"])
        for raw in (samples([100])[:-7],samples([100]).replace(b"0.001000",b"0.001001",1),samples([100]).replace(b"voltage_v",b"voltage_mv"),samples([100]).replace(b",100",b",NaN",1)):
            self.file.write_bytes(raw);self.assertFalse(self.app.chat("demo",self.command())["ok"])
    def test_change_and_stop_recheck(self):
        import hover_code_preview
        original=hover_code_preview._read_file
        def mutate(*args,**kwargs):
            data=original(*args,**kwargs);self.file.write_bytes(samples([120]));return data
        with patch.object(hover_code_preview,"_read_file",side_effect=mutate):self.assertFalse(self.app.chat("demo",self.command())["ok"])
        def stop(*args,**kwargs):
            data=original(*args,**kwargs);self.app.stop();return data
        with patch.object(hover_code_preview,"_read_file",side_effect=stop):self.assertFalse(self.app.chat("demo",self.command())["ok"])
        self.app.resume();self.assertTrue(self.app.chat("demo",self.command())["ok"])

if __name__=="__main__":unittest.main()
