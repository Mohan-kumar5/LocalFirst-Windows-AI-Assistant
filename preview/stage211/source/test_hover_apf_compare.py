"""Actual authenticated offline HTTP analysis of existing public simulation data."""
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
from unittest.mock import patch

from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

FIXTURE = Path(__file__).with_name("apf-prospective-public.csv")
HASH = "ef5a7bf071c23e7b4934ffd75d2ebe99b934c95a3ac30e836a7131901471676d"


class ApfComparison(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"apf-prospective-public.csv";self.raw=FIXTURE.read_bytes()
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(),HASH);self.file.write_bytes(self.raw)
        self.models=FakeModels();self.app=LocalFirst(self.root,self.models)
    def tearDown(self):
        self.assertEqual(self.models.calls,[])
    def command(self,raw=None,**override):
        fields={"file":self.file.name,"expected_sha256":hashlib.sha256(self.raw if raw is None else raw).hexdigest()}
        fields.update(override)
        return "/csv-apfcompare "+json.dumps(fields)
    def test_public_data_actual_authenticated_explicit_offline_send(self):
        with LocalServer(0,self.app) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                h={"Origin":server.origin,"X-LocalFirst-Token":server.token,"Content-Type":"application/json"}
                payload={"project":"demo","prompt":self.command(),"mode":"offline","allow_remote":False}
                unauth={k:v for k,v in h.items() if k!="X-LocalFirst-Token"}
                with self.assertRaises(HTTPError) as e:
                    build_opener(ProxyHandler({})).open(Request(server.origin+"/api/chat-stream",data=json.dumps(payload).encode(),headers=unauth),timeout=5)
                self.assertEqual(e.exception.code,403)
                with build_opener(ProxyHandler({})).open(Request(server.origin+"/api/chat-stream",data=json.dumps(payload).encode(),headers=h),timeout=7) as response:
                    self.assertEqual(response.status,200)
                    result=[json.loads(row) for row in response][-1]["result"]
                self.assertTrue(result["ok"],result);self.assertEqual(result["route"],"local paired APF simulation comparison")
                text=result["text"]
                for line in ("Matched scenarios: 8; successful records: 24",
                             "DEFAULT_PI: 6.971999%, 11.376550%, 37.586425 V",
                             "HIGH_KP_PI: 2.218037%, 4.738453%, 12.760021 V",
                             "INTERPOLATED_RL_TABLE: 2.129935%, 4.560890%, 14.874527 V",
                             "P03: fixed 1.029431% / 6.995763 V; RL 1.090123% / 20.839885 V",
                             "P08: fixed 4.738453% / 26.266938 V; RL 4.560890% / 23.640087 V",
                             "RL THD lower than default PI: 8/8",
                             "RL THD lower than high-Kp PI: 5/8; DC deviation lower: 5/8; both lower: 3/8; neither lower: 1/8",
                             "No new MATLAB run",HASH):
                    self.assertIn(line,text)
                self.assertEqual(self.file.read_bytes(),self.raw)
                self.assertEqual(set(self.project.iterdir()),{self.file})
                print(json.dumps({"actual_authenticated_http":True,"source_sha256":HASH,"rows":24,"scenarios":8,
                                  "rl_both_lower":3,"rl_neither_lower":1,"model_calls":0,"latency_ms":result.get("latency_ms")}))
            finally:server.shutdown();thread.join(2)
    def test_invalid_malformed_unpaired_conditions_failed_runs_refuse(self):
        rows=list(csv.reader(io.StringIO(self.raw.decode(),newline="")))
        def variants():
            yield rows[:-1]
            yield rows+[rows[1]]
            for idx,val in [(0,"P99"),(1,"UNKNOWN"),(2,"0.77"),(3,"0"),(9,"NaN"),(12,"0"),(15,"-1"),(17,"SIM_ERROR"),(18,"unexpected-error")]:
                copy=[r[:] for r in rows];copy[2][idx]=val;yield copy
            copy=[r[:] for r in rows];copy[0][9]="phaseA_THD_changed";yield copy
            copy=[r[:] for r in rows];copy[1].append("extra");yield copy
            # Two IDs are not allowed to count an identical condition twice.
            copy=[r[:] for r in rows]
            for i in range(4,7):copy[i][2:5]=copy[1][2:5]
            yield copy
        for data in variants():
            out=io.StringIO(newline="");csv.writer(out).writerows(data);raw=out.getvalue().encode()
            self.file.write_bytes(raw)
            with self.subTest(sha=hashlib.sha256(raw).hexdigest()):
                self.assertFalse(self.app.chat("demo",self.command(raw))["ok"])
    def test_pin_remote_scope_and_stop_refused(self):
        for cmd in (self.command(expected_sha256="0"*64),self.command(file="../outside.csv"),
                    "/csv-apfcompare "+json.dumps({"file":self.file.name}),
                    self.command(expected_sha256=True),
                    self.command(extra=True)):
            self.assertFalse(self.app.chat("demo",cmd)["ok"])
        for mode,remote in [("local",False),("gateway",True),("offline",True)]:
            self.assertFalse(self.app.chat("demo",self.command(),mode,remote)["ok"])
        self.app.stop();self.assertFalse(self.app.chat("demo",self.command())["ok"])
        self.app.resume();self.assertTrue(self.app.chat("demo",self.command())["ok"])
        rev=self.app.plugins.snapshot()["revision"]
        self.app.plugins.configure("verification",False,rev)
        self.assertFalse(self.app.chat("demo",self.command())["ok"])
        self.app.plugins.configure("verification",True,rev+1)
        self.assertTrue(self.app.chat("demo",self.command())["ok"])
    def test_source_mutation_after_read_discard(self):
        import hover_code_preview
        original=hover_code_preview._read_file;calls=0
        def mutate(*args,**kwargs):
            nonlocal calls
            value=original(*args,**kwargs);calls+=1
            if calls==1:self.file.write_bytes(self.raw+b"\r\n")
            return value
        with patch.object(hover_code_preview,"_read_file",side_effect=mutate):
            self.assertFalse(self.app.chat("demo",self.command())["ok"])
        self.assertEqual(calls,2)
    def test_stop_during_source_read_discard(self):
        import hover_code_preview
        original=hover_code_preview._read_file
        def stop(*args,**kwargs):
            value=original(*args,**kwargs);self.app.stop();return value
        with patch.object(hover_code_preview,"_read_file",side_effect=stop):
            self.assertFalse(self.app.chat("demo",self.command())["ok"])
        self.assertEqual(self.file.read_bytes(),self.raw)

if __name__=="__main__":unittest.main()
