"""Read-only job verification: deterministic correctness, scope and stop checks."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from localfirst_core import LocalFirst
from localfirst_jobs import parse_plan, execute_plan
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from localfirst_workspace import Workspace
from test_core import FakeModels

def command(*checks):
    return "/verify "+json.dumps(list(checks))

class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.project=self.root/"demo"
        self.project.mkdir()
        self.content="Fixture project\nPower systems\n"
        (self.project/"demo.md").write_bytes(self.content.encode("utf-8"))
        self.model=FakeModels()
        self.app=LocalFirst(self.root,self.model)
    def tearDown(self):
        self.tmp.cleanup()
    def test_success_three_independent_checks(self):
        r=self.app.chat("demo",command(
            {"check":"calc","expression":"17*23","equals":391},
            {"check":"contains","file":"demo.md","text":"Power systems"},
            {"check":"text_sha256","file":"demo.md","equals":hashlib.sha256(self.content.encode()).hexdigest()}
        ),"gateway",True)
        self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],3)
        self.assertEqual(r["route"],"local verified checks");self.assertEqual(self.model.calls,[])
        self.assertIn("found at line 2",r["text"]);self.assertEqual(list(self.project.iterdir()),[self.project/"demo.md"])
    def test_mismatch_does_not_hide_successes(self):
        r=self.app.chat("demo",command({"check":"calc","expression":"2+2","equals":5},
            {"check":"contains","file":"demo.md","text":"Power systems"}))
        self.assertFalse(r["ok"]);self.assertTrue(r["verification"]["complete"])
        self.assertEqual(r["verification"]["passed"],1);self.assertIn("FAIL: 1/2",r["text"])
    def test_tolerance_explicit(self):
        r=self.app.chat("demo",command({"check":"calc","expression":"0.1+0.2","equals":.3,"abs_tol":1e-9}))
        self.assertTrue(r["ok"])
        r=self.app.chat("demo",command({"check":"calc","expression":"0.1+0.2","equals":.3}))
        self.assertFalse(r["ok"])
    def test_unsupported_action_invalidates_entire_plan_before_reads(self):
        class Spy:
            calls=0
            def read(self,*_):self.calls+=1;raise AssertionError("Must not read")
        w=Spy()
        with self.assertRaises(PolicyError):
            execute_plan(json.dumps([{"check":"contains","file":"demo.md","text":"Fixture"},{"check":"shell","command":"dir"}]),w)
        self.assertEqual(w.calls,0)
    def test_invalid_json_duplicate_fields_limits_and_nonfinite(self):
        for raw in ('[]','null','[{"check":"calc","expression":"1","equals":NaN}]',
                    '[{"check":"calc","check":"contains","expression":"1","equals":1}]',
                    '[{"check":"calc","expression":"1","equals":true}]',
                    json.dumps([{"check":"calc","expression":"1","equals":1}]*9),
                    '[{"check":"calc","expression":"1","equals":1,"abs_tol":-1}]'):
            with self.subTest(raw=raw),self.assertRaises(PolicyError):parse_plan(raw)
    def test_project_traversal_and_secret_paths(self):
        for p in ("../other.md","/etc/passwd","private/notes.md","a/../../x.txt"):
            r=self.app.chat("demo",command({"check":"contains","file":p,"text":"x"}))
            self.assertFalse(r["ok"])
        (self.project/"secret.txt").write_text("example",encoding="utf-8")
        r=self.app.chat("demo",command({"check":"contains","file":"secret.txt","text":"example"}))
        self.assertFalse(r["ok"]);self.assertNotIn("example",r["text"])
    def test_missing_file_and_arbitrary_eval_fail(self):
        r=self.app.chat("demo",command({"check":"contains","file":"missing.md","text":"x"},
              {"check":"calc","expression":"__import__('os')","equals":1}))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],0)
    def test_cancel_before_any_check(self):
        r=execute_plan(json.dumps([{"check":"calc","expression":"1+2","equals":3}]),Workspace(self.project),lambda:False)
        self.assertFalse(r["ok"]);self.assertFalse(r["complete"]);self.assertEqual(r["checks"],[])
    def test_cancel_between_steps(self):
        state={"go":True}
        class CancelOnRead:
            def read(self,*_):state["go"]=False;return "Fixture"
        steps=[{"check":"calc","expression":"1+2","equals":3},{"check":"contains","file":"demo.md","text":"Fixture"},
               {"check":"calc","expression":"2+3","equals":5}]
        r=execute_plan(json.dumps(steps),CancelOnRead(),lambda:state["go"])
        self.assertFalse(r["complete"]);self.assertEqual(r["passed"],1)
        self.assertEqual(len(r["checks"]),1)
    def test_budget_exceeded_reports_incomplete(self):
        ticks=iter([0,6])
        r=execute_plan(json.dumps([{"check":"calc","expression":"1","equals":1}]),Workspace(self.project),clock=lambda:next(ticks))
        self.assertFalse(r["ok"]);self.assertFalse(r["complete"])
    def test_global_stop_rejects_job(self):
        self.app.stop()
        r=self.app.chat("demo",command({"check":"calc","expression":"1","equals":1}))
        self.assertFalse(r["ok"]);self.assertNotIn("verification",r)
    def csv(self, body):
        (self.project/"output.csv").write_bytes(body.encode("utf-8"))
    def metric(self, metric, expected, **kwargs):
        return {"check":"csv_metric","file":"output.csv","column":"voltage","metric":metric,"equals":expected,**kwargs}
    def test_csv_metrics_and_rows_read_only(self):
        body="voltage,comment\r\n0.1,\"one, quoted\"\r\n0.2,second\r\n0.3,third\r\n"
        self.csv(body)
        checks=[{"check":"csv_rows","file":"output.csv","equals":3},self.metric("sum",.6),
                self.metric("mean",.2),self.metric("min",.1),self.metric("max",.3)]
        r=self.app.chat("demo",command(*checks),"gateway",True)
        self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],5)
        self.assertIn(hashlib.sha256(body.encode()).hexdigest(),r["text"])
        self.assertEqual(self.model.calls,[]);self.assertEqual((self.project/"output.csv").read_bytes(),body.encode())
    def test_csv_tolerant_mean(self):
        self.csv("voltage\n0\n0\n1\n")
        r=self.app.chat("demo",command(self.metric("mean",.333333,abs_tol=.000001),self.metric("mean",.333333)))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],1)
    def test_csv_empty_header_only_row_count(self):
        self.csv("voltage,label\n")
        r=self.app.chat("demo",command({"check":"csv_rows","file":"output.csv","equals":0},self.metric("sum",0)))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],1)
    def test_csv_bad_content_fails_closed(self):
        for body in ["voltage,voltage\n1,2\n","voltage,label\n1\n","voltage\nNaN\n","voltage\n=1+2\n",
                     "voltage\n1e999\n","voltage\n\"unclosed\n","voltage\n\n","voltage\n"+("1\n"*2001),
                     "voltage, label\n1,2\n","voltage\n1_000\n"]:
            with self.subTest(body=body[:60]):
                self.csv(body);r=self.app.chat("demo",command(self.metric("sum",1)))
                self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],0)
    def test_csv_plan_validation_before_reads(self):
        for step in [self.metric("eval",1),self.metric("sum",True),self.metric("sum",1,abs_tol=-1),
                     self.metric("sum",1,file="../other.csv"),self.metric("sum",1,file="some.md"),
                     self.metric("sum",1,command="dir"),{"check":"csv_rows","file":"output.csv","equals":1.0},
                     {"check":"csv_rows","file":"output.csv","equals":2001}]:
            with self.subTest(step=step),self.assertRaises(PolicyError):parse_plan(json.dumps([step]))
    def test_csv_missing_column_and_sensitive_file_refused(self):
        self.csv("other\n1\n")
        self.assertFalse(self.app.chat("demo",command(self.metric("sum",1)))["ok"])
        (self.project/"secret.csv").write_text("voltage\n1\n")
        self.assertFalse(self.app.chat("demo",command(self.metric("sum",1,file="secret.csv")))["ok"])
    def test_csv_cancel_during_row_iteration(self):
        class Table:
            def read(self,_):return "voltage\n"+("1\n"*100)
        ticks=iter([True]*8+[False]*6)
        r=execute_plan(json.dumps([self.metric("sum",100)]),Table(),lambda:next(ticks,False))
        self.assertFalse(r["ok"]);self.assertFalse(r["complete"]);self.assertEqual(r["checks"],[])
    def compare(self, metric, expected, **kwargs):
        return {"check":"csv_compare","file":"output.csv","actual_column":"measured",
                "reference_column":"reference","metric":metric,"equals":expected,**kwargs}
    def test_paired_errors_read_only(self):
        body="measured,reference\n10.2,10\n9.8,10\n10.1,10\n10.3,10\n"
        self.csv(body)
        r=self.app.chat("demo",command(self.compare("mean_abs_error",.2),
            self.compare("max_abs_error",.3),self.compare("mean_signed_error",.1)), "gateway",True)
        self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],3)
        self.assertEqual(self.model.calls,[]);self.assertEqual((self.project/"output.csv").read_bytes(),body.encode())
        self.assertIn(hashlib.sha256(body.encode()).hexdigest(),r["text"])
    def test_paired_direction_and_mismatch(self):
        self.csv("measured,reference\n1,2\n2,4\n")
        r=self.app.chat("demo",command(self.compare("mean_signed_error",-1.5),self.compare("mean_signed_error",1.5),
             self.compare("max_abs_error",2),self.compare("mean_abs_error",1.5)))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],3)
    def test_paired_tolerance_exact_boundary(self):
        self.csv("measured,reference\n0,0\n0,0\n1,0\n")
        raw='/verify [{"check":"csv_compare","file":"output.csv","actual_column":"measured","reference_column":"reference","metric":"mean_abs_error","equals":0.3,"abs_tol":0.03333333333333333333333333333333}]'
        self.assertFalse(self.app.chat("demo",raw)["ok"])
        self.assertTrue(self.app.chat("demo",raw.replace("33}]","34}]"))["ok"])
    def test_exact_csv_expectation_no_float_roundoff(self):
        self.csv("voltage\n0.123456789012345678901234567890\n")
        raw='/verify [{"check":"csv_metric","file":"output.csv","column":"voltage","metric":"sum","equals":0.123456789012345678901234567890}]'
        self.assertTrue(self.app.chat("demo",raw)["ok"])
        self.assertFalse(self.app.chat("demo",raw.replace("567890","567891"))["ok"])
    def test_paired_big_small_values(self):
        self.csv("measured,reference\n1e100,0\n-1e100,0\n1e-100,0\n")
        r=self.app.chat("demo",command(self.compare("mean_signed_error",0),
            self.compare("mean_signed_error",0,abs_tol=1e-100),self.compare("max_abs_error",1e100)))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],2)
    def test_paired_reject_bad_shape_non_numeric(self):
        for body in ["measured,reference\n1,2,3\n","measured,reference\n1,\n",
                     "measured,reference\n=2+2,2\n","measured,reference\n1,NaN\n",
                     "measured,reference\n","measured,other\n1,2\n",
                     "measured,reference\n"+"1,2\n"*2001]:
            self.csv(body);self.assertFalse(self.app.chat("demo",command(self.compare("mean_abs_error",1)))["ok"])
    def test_paired_plan_validation(self):
        for step in [self.compare("mean_abs_error",-1),self.compare("mean_abs_error",True),
                     self.compare("mean_abs_error",1,abs_tol=-1),self.compare("rmse",1),
                     self.compare("mean_abs_error",1,reference_column="measured"),
                     self.compare("mean_abs_error",1,file="../outside.csv"),
                     self.compare("mean_abs_error",1,extra="shell")]:
            with self.subTest(step=step),self.assertRaises(PolicyError):parse_plan(json.dumps([step]))
    def test_paired_same_snapshot_and_cancel(self):
        class Table:
            calls=0
            def read(self,_):
                self.calls+=1
                return "measured,reference\n"+("2,1\n"*100)
        table=Table()
        r=execute_plan(json.dumps([self.compare("mean_abs_error",1),self.compare("max_abs_error",1)]),table)
        self.assertTrue(r["ok"]);self.assertEqual(table.calls,1)
        state=iter([True]*8+[False]*6)
        r=execute_plan(json.dumps([self.compare("mean_abs_error",1)]),table,lambda:next(state,False))
        self.assertFalse(r["complete"]);self.assertEqual(r["checks"],[])
    def test_paired_http_real_local(self):
        self.csv("measured,reference\n2,1\n1,2\n")
        s=LocalServer(0,self.app);thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
        try:
            raw=json.dumps({"project":"demo","prompt":command(self.compare("mean_abs_error",1),self.compare("mean_signed_error",0)), "mode":"gateway","allow_remote":True}).encode()
            req=Request(s.origin+"/api/chat",data=raw,headers={"Content-Type":"application/json","X-LocalFirst-Token":s.token,"Origin":s.origin})
            with urlopen(req,timeout=5) as h:r=json.load(h)
            self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],2);self.assertEqual(self.model.calls,[])
        finally:s.shutdown();s.server_close();thread.join(2)
    def json_fixture(self,body):
        (self.project/"output.json").write_bytes(body.encode("utf-8"))
    def scalar(self,pointer,expected,**kwargs):
        return {"check":"json_scalar","file":"output.json","pointer":pointer,"equals":expected,**kwargs}
    def count(self,pointer,expected):
        return {"check":"json_count","file":"output.json","pointer":pointer,"equals":expected}
    def test_json_scalars_and_counts(self):
        body='{"results":[{"ok":true,"value":0.125,"note":null}],"a/b":{"~":"hi"},"":false}'
        self.json_fixture(body)
        checks=[self.scalar("/results/0/ok",True),self.scalar("/results/0/value",.125),
                self.scalar("/results/0/note",None),self.scalar("/a~1b/~0","hi"),
                self.scalar("/",False),self.count("/results",1),self.count("",3),
                {"check":"text_sha256","file":"output.json","equals":hashlib.sha256(body.encode()).hexdigest()}]
        r=self.app.chat("demo",command(*checks),"gateway",True)
        self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],8)
        self.assertEqual(self.model.calls,[]);self.assertEqual((self.project/"output.json").read_bytes(),body.encode())
    def test_exact_json_number_and_type(self):
        self.json_fixture('{"v":0.123456789012345678901234567890,"bool":true,"number":1,"text":"1"}')
        raw='/verify [{"check":"json_scalar","file":"output.json","pointer":"/v","equals":0.123456789012345678901234567890}]'
        self.assertTrue(self.app.chat("demo",raw)["ok"])
        self.assertFalse(self.app.chat("demo",raw.replace("567890","567891"))["ok"])
        r=self.app.chat("demo",command(self.scalar("/bool",1),self.scalar("/number",True),self.scalar("/text",1)))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],0)
    def test_json_invalid_and_missing(self):
        for body in ('{"v":1,"v":2}','{"v":NaN}','{"v":1e999}','{"v":','{"v":'+('['*1100)+'1'+(']'*1100)+'}'):
            self.json_fixture(body)
            r=self.app.chat("demo",command(self.scalar("/v",1)))
            self.assertFalse(r["ok"])
        self.json_fixture('{"v":["unrelated nonpublic text"]}')
        r=self.app.chat("demo",command(self.scalar("/v/00","x"),self.scalar("/v","x"),self.count("/v/0",1),self.scalar("/v/0","different")))
        self.assertFalse(r["ok"]);self.assertEqual(r["verification"]["passed"],0)
        self.assertNotIn("unrelated nonpublic text",str(r))
    def test_json_malformed_plans_fail_before_reads(self):
        for step in [self.scalar("bad",1),self.scalar("/~2",1),self.scalar("/x",{}),
                     self.scalar("/x",1,file="../other.json"),self.scalar("/x",1,file="other.csv"),
                     self.count("",True),self.count("",-1),self.count("",1.0),
                     self.scalar("/"+"/".join(["x"]*17),1),self.scalar("/x",1,run="shell")]:
            with self.subTest(step=step),self.assertRaises(PolicyError):parse_plan(json.dumps([step]))
    def test_same_file_snapshot(self):
        class Changing:
            calls=0
            def read(self,_):
                self.calls+=1
                return '{"v":'+str(self.calls)+'}'
        w=Changing()
        r=execute_plan(json.dumps([self.scalar("/v",1),self.scalar("/v",1),
                 {"check":"contains","file":"output.json","text":'"v":1'}]),w)
        self.assertTrue(r["ok"]);self.assertEqual(w.calls,1)
        digests=[row["detail"].split("SHA-256 ")[1] for row in r["checks"]]
        self.assertEqual(len(set(digests)),1)
    def test_snapshot_failure_not_retried(self):
        class Unavailable:
            calls=0
            def read(self,_):
                self.calls+=1
                if self.calls==1:raise OSError("first read unavailable")
                return '{"v":1}'
        w=Unavailable()
        r=execute_plan(json.dumps([self.scalar("/v",1),self.scalar("/v",1)]),w)
        self.assertFalse(r["ok"]);self.assertEqual(r["passed"],0);self.assertEqual(w.calls,1)
    def test_json_http_real_local(self):
        self.json_fixture('{"sample":[1,2,3],"status":"done"}')
        s=LocalServer(0,self.app);thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
        try:
            raw=json.dumps({"project":"demo","prompt":command(self.count("/sample",3),self.scalar("/status","done")),"mode":"gateway","allow_remote":True}).encode()
            req=Request(s.origin+"/api/chat",data=raw,headers={"Content-Type":"application/json","X-LocalFirst-Token":s.token,"Origin":s.origin})
            with urlopen(req,timeout=5) as h:r=json.load(h)
            self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["passed"],2);self.assertEqual(self.model.calls,[])
        finally:s.shutdown();s.server_close();thread.join(2)
    def test_real_local_http_workflow(self):
        s=LocalServer(0,self.app)
        thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
        try:
            raw=json.dumps({"project":"demo","prompt":command({"check":"calc","expression":"12*3","equals":36}),"mode":"auto","allow_remote":True}).encode()
            req=Request(s.origin+"/api/chat",data=raw,headers={"Content-Type":"application/json","X-LocalFirst-Token":s.token,"Origin":s.origin})
            with urlopen(req,timeout=5) as h:r=json.load(h)
            self.assertTrue(r["ok"]);self.assertEqual(r["verification"]["total"],1);self.assertEqual(self.model.calls,[])
        finally:s.shutdown();s.server_close();thread.join(2)

if __name__=="__main__":unittest.main()
