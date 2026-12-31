"""Exercise the real diagnostic entry and actual capture/read classes with safe fixtures."""
from contextlib import nullcontext
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import hover_calculator_diagnostic as diag
from hover_capture_types import CaptureError, WindowIdentity
from hover_fresh_capture import FreshSelectedCapture,FreshPhase,FreshCaptureReview
from hover_uia_calculator import (candidate,valid_rect,preflight_calculator,inspect_calculator_fresh,Preflight,Element)
from test_hover_fresh_capture import FakeWGC,DummyControl,TARGET,RECT,ticks
from test_hover_uia_calculator import PATH,ROOT,CALC_FAMILY

class Fixture:
    def __init__(self):
        self.focus=11;self.target=TARGET;self.rect=RECT;self.sessions=[];self.factory_options=lambda i:{"content":b"private-marker"}
        self.dpi=True;self.reader=Mock()
        self.reader.preflight.return_value=Preflight("unique scoped metadata found; values not inspected",2,1,1)
        self.reader.process.return_value=(PATH,101,CALC_FAMILY,ROOT)
        self.button=Element("num7Button","Button",21,(1,2,3),(120,220,150,250),"Seven",True,True)
        self.result=Element("CalculatorResults","Text",21,(4,5,6),(105,110,190,140),"Display is 0",True,True)
        self.reader.read.side_effect=lambda h:(self.button,self.result)
        self.windows=SimpleNamespace(foreground=lambda:self.focus,identity=lambda h:self.target if h==11 else None,
                                     geometry=lambda h:self.rect)
        self.encode=lambda frame:(b"png",frame.content,329,540)
    def factory(self,**kw):
        cap=FakeWGC(kw,**self.factory_options(len(self.sessions)));self.sessions.append(cap);return cap
    def loader(self,root,report):
        report["physical_pmv2"]=True;report["pinned_native_dependencies"]=True;report["loaded_runtime_origins_verified"]=True
        def cap_class(*args,**kw):
            return FreshSelectedCapture(*args,**kw,native_clock=ticks)
        return SimpleNamespace(windows=self.windows,factory=self.factory,encode=lambda f:self.encode(f),
            capture_class=cap_class,phase_class=FreshPhase,review_class=FreshCaptureReview,candidate=candidate,
            valid_rect=valid_rect,preflight=preflight_calculator,read_fresh=inspect_calculator_fresh,
            reader_class=lambda:self.reader,com=nullcontext,preflight_type=Preflight,dpi_check=lambda:self.dpi)

def call_main(fx=None,*,consent=diag.CONSENT,platform="win32",isolated=True,bytecode_disabled=True,interactive=True,loader=None,argv=None,clock=time.monotonic):
    out=io.StringIO();err=io.StringIO()
    root=Path(diag.__file__).absolute().parent
    # Synthetic loader does not execute any native imports. The real CLI
    # subprocess and dedicated cache-negative test exercise actual preflight.
    with patch.object(diag,"clean_source_imports",return_value=True):
        code=diag.main(argv or ["--source-root",str(root),"--read-only-calculator"],root=root,platform=platform,
             isolated=isolated,bytecode_disabled=bytecode_disabled,interactive=interactive,input_fn=lambda:consent,stdout=out,stderr=err,
             runtime_loader=loader or fx.loader,clock=clock,sleep=lambda n:None if n==3.0 else time.sleep(n))
    return code,json.loads(out.getvalue()),err.getvalue()

class DiagnosticTests(unittest.TestCase):
    def test_real_cli_source_verification_and_no_native_without_interactive_consent(self):
        root=Path(diag.__file__).absolute().parent
        cmd=[sys.executable,"-I","-B",str(root/"hover_calculator_diagnostic.py"),"--source-root",str(root)]
        good=subprocess.run(cmd+["--verify-source"],cwd=root,capture_output=True,text=True,timeout=10)
        self.assertEqual(good.returncode,0,good.stderr)
        report=json.loads(good.stdout);self.assertEqual(report["status"],"verified_source_only")
        self.assertTrue(report["source_pins_verified"]);self.assertFalse(report["interactive_consent"])
        denied=subprocess.run(cmd+["--read-only-calculator"],cwd=root,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=10)
        self.assertEqual(denied.returncode,2)
        report=json.loads(denied.stdout);self.assertIn(report["reason"],["windows_isolated_python_required","interactive_consent_required","fresh_source_without_bytecode_required"])
        self.assertEqual(report["capture_attempts"],[])
    def test_source_pin_tamper_and_arbitrary_source_root_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name in diag.RUNTIME_PINS:shutil.copyfile(Path(diag.__file__).with_name(name),root/name)
            self.assertTrue(diag.verify_runtime_sources(root))
            with (root/"hover_fresh_capture.py").open("ab") as f:f.write(b"\n# synthetic tampering")
            self.assertFalse(diag.verify_runtime_sources(root))
            loader=Mock()
            code,report,_=call_main(loader=loader,argv=["--source-root",str(root),"--verify-source"])
            self.assertEqual(code,2);self.assertEqual(report["reason"],"reviewed_source_unverified")
            loader.assert_not_called()
    def test_existing_bytecode_blocks_native_before_loader(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name in diag.RUNTIME_PINS:shutil.copyfile(Path(diag.__file__).with_name(name),root/name)
            self.assertTrue(diag.clean_source_imports(root));(root/"__pycache__").mkdir()
            self.assertFalse(diag.clean_source_imports(root))
            loader=Mock();out=io.StringIO()
            code=diag.main(["--source-root",str(root),"--read-only-calculator"],root=root,platform="win32",
                isolated=True,bytecode_disabled=True,interactive=True,input_fn=lambda:diag.CONSENT,
                stdout=out,stderr=io.StringIO(),runtime_loader=loader)
            self.assertEqual(code,2);self.assertEqual(json.loads(out.getvalue())["reason"],"fresh_source_without_bytecode_required")
            loader.assert_not_called()
    def test_runtime_origin_cannot_be_shadowed(self):
        root=Path(diag.__file__).absolute().parent
        self.assertTrue(diag.verified_module_origins(root,("hover_fresh_capture.py",)))
        with patch.dict(sys.modules,{"hover_fresh_capture":SimpleNamespace(__file__="/unknown/hover_fresh_capture.py")}):
            self.assertFalse(diag.verified_module_origins(root,("hover_fresh_capture.py",)))
    def test_explicit_human_consent_and_native_prerequisites(self):
        for kw in ({"platform":"linux"},{"isolated":False},{"bytecode_disabled":False},{"interactive":False},{"consent":"yes"}):
            with self.subTest(kw=kw):
                loader=Mock()
                code,report,_=call_main(loader=loader,**kw)
                self.assertEqual(code,2);self.assertFalse(report["interactive_consent"]);loader.assert_not_called()
        loader=Mock(side_effect=RuntimeError("private path must not leak"))
        code,report,err=call_main(loader=loader)
        self.assertEqual(code,2);self.assertTrue(report["interactive_consent"])
        self.assertNotIn("private path",json.dumps(report));self.assertNotIn("private path",err)
        self.assertFalse(report["physical_pmv2"])
    def test_readonly_real_source_classes_and_no_sensitive_output(self):
        fx=Fixture();code,report,_=call_main(fx)
        self.assertEqual(code,0,report);self.assertEqual(report["status"],"verified_readonly")
        self.assertTrue(report["metadata_verified"]);self.assertTrue(report["two_independent_frames"])
        self.assertTrue(report["stable_pair"]);self.assertTrue(report["semantic_read_verified"])
        self.assertTrue(report["display_is_zero"]);self.assertFalse(report["display_is_seven"])
        self.assertTrue(report["cleanup_confirmed"]);self.assertTrue(report["scope_retained"])
        self.assertEqual(len(report["capture_attempts"]),4);self.assertEqual(len(fx.sessions),4)
        self.assertTrue(all(s.control.is_finished() and s.options["window_hwnd"]==11 and s.options["draw_border"] for s in fx.sessions))
        for i,item in enumerate(report["capture_attempts"]):
            for field in ("scope_ready","session_requested","session_control_returned","callback_received","native_stamp_integer",
                          "native_after_start","native_not_future","native_age_within_1s","encoding_valid","cleanup_confirmed",
                          "published","fresh_source","cleanup_ready"):
                self.assertIs(item[field],True,(i,field,item))
            self.assertIs(item["native_advanced"],None if i==0 else True)
            self.assertGreaterEqual(item["native_age_ms"],0);self.assertLessEqual(item["native_age_ms"],1000)
        self.assertGreaterEqual(report["native_pair_delta_ms"],40)
        self.assertEqual(fx.reader.read.call_count,2)
        self.assertEqual(fx.reader.method_calls[0][0],"preflight")
        self.assertFalse(report["action_performed"]);self.assertFalse(report["media_saved"]);self.assertFalse(report["model_or_provider_used"])
        raw=json.dumps(report)
        for secret in ("private-marker","CalculatorResults","num7Button","ApplicationFrameWindow","window_hwnd","runtime_id",PATH):
            self.assertNotIn(secret,raw)
    def test_refuse_wrong_selection_or_unverified_package_before_capture(self):
        for cause in ("wrong_target","metadata","dpi"):
            with self.subTest(cause=cause):
                fx=Fixture()
                if cause=="wrong_target":fx.focus=22
                elif cause=="metadata":fx.reader.preflight.return_value=Preflight("control package or birth unverified",2,1,1)
                else:fx.dpi=False
                code,report,_=call_main(fx)
                self.assertEqual(code,2,report);self.assertEqual(fx.sessions,[]);self.assertFalse(report["semantic_read_verified"])
    def test_fade_or_change_distinguished_from_stable_no_read(self):
        fx=Fixture();fx.factory_options=lambda i:{"content":b"first" if i==0 else b"changed"}
        code,report,_=call_main(fx)
        self.assertEqual(code,3,report);self.assertTrue(report["changed_pair"]);self.assertFalse(report["stable_pair"])
        self.assertTrue(report["two_independent_frames"]);self.assertTrue(report["cleanup_confirmed"])
        fx.reader.read.assert_not_called();self.assertEqual(len(fx.sessions),2)
    def test_stale_native_stamp_rejected_and_redacted(self):
        fx=Fixture();old=ticks()-20000000
        fx.factory_options=lambda i:{"stamp":lambda:old}
        code,report,_=call_main(fx)
        self.assertEqual(code,2,report);self.assertFalse(report["two_independent_frames"])
        item=report["capture_attempts"][0]
        self.assertTrue(item["native_stamp_integer"]);self.assertFalse(item["native_after_start"])
        self.assertFalse(item["native_age_within_1s"]);self.assertFalse(item["published"])
        self.assertGreater(item["native_age_ms"],1000)
        self.assertNotIn(str(old),json.dumps(report));fx.reader.read.assert_not_called()
    def test_unconfirmed_cleanup_is_inconclusive_not_pass(self):
        fx=Fixture()
        with patch.object(DummyControl,"is_finished",return_value=False):
            code,report,_=call_main(fx)
        self.assertEqual(code,4,report);self.assertFalse(report["cleanup_confirmed"])
        self.assertEqual(report["reason"],"native_cleanup_unconfirmed");self.assertFalse(report["semantic_read_verified"])
    def test_scope_change_and_late_stop_discard_capture(self):
        fx=Fixture()
        def changed(frame):fx.focus=88;return b"png",b"secret",329,540
        fx.encode=changed
        code,report,_=call_main(fx)
        self.assertEqual(code,2,report);self.assertEqual(report["reason"],"scope_changed");self.assertEqual(report["scope_failure"],"selected_focus_changed")
        self.assertFalse(report["semantic_read_verified"]);self.assertFalse(report["capture_attempts"][0]["published"])
        fx.reader.read.assert_not_called()
    def test_dpi_failure_during_callback_latches_and_discards(self):
        fx=Fixture()
        def changed(frame):fx.dpi=False;return b"png",frame.content,329,540
        fx.encode=changed
        def loader(root,report):
            runtime=fx.loader(root,report)
            def checked():
                if not fx.dpi:raise CaptureError("private DPI exception")
                return True
            runtime.dpi_check=checked
            return runtime
        code,report,_=call_main(fx,loader=loader)
        self.assertEqual(code,2,report);self.assertEqual(report["scope_failure"],"physical_dpi_unverified")
        self.assertFalse(report["physical_pmv2_retained"]);self.assertFalse(report["semantic_read_verified"])
        self.assertNotIn("private DPI",json.dumps(report))
    def test_total_elapsed_deadline_no_capture_after_slow_preflight(self):
        fx=Fixture();now=[100.]
        def slow(*args):
            now[0]+=9.;return Preflight("unique scoped metadata found; values not inspected",2,1,1)
        fx.reader.preflight.side_effect=slow
        code,report,_=call_main(fx,clock=lambda:now[0])
        self.assertEqual(code,2,report);self.assertEqual(report["scope_failure"],"elapsed_deadline")
        self.assertEqual(report["elapsed_ms"],9000);self.assertEqual(fx.sessions,[])
    def test_per_read_age_still_bounded(self):
        fx=Fixture()
        def slow(h):time.sleep(1.04);return fx.button,fx.result
        fx.reader.read.side_effect=slow
        code,report,_=call_main(fx)
        self.assertEqual(code,2,report);self.assertTrue(report["stable_pair"]);self.assertFalse(report["semantic_read_verified"])
        self.assertEqual(report["reason"],"semantic_read_unverified")
    def test_interrupt_during_read_reports_no_semantic_success(self):
        fx=Fixture();fx.reader.read.side_effect=KeyboardInterrupt()
        code,report,_=call_main(fx)
        self.assertEqual(code,4,report);self.assertTrue(report["user_interrupted"])
        self.assertTrue(report["cleanup_confirmed"]);self.assertFalse(report["semantic_read_verified"])
    def test_review_schema_does_not_store_raw_data(self):
        review=FreshCaptureReview()
        review.mark(hwnd=123,title="private",native_age_ms=100000,callback_received="private",native_stamp_integer=True)
        item=review.snapshot()
        self.assertNotIn("hwnd",item);self.assertNotIn("title",item);self.assertIsNone(item["native_age_ms"])
        self.assertIsNone(item["callback_received"]);self.assertTrue(item["native_stamp_integer"])

if __name__=="__main__":unittest.main()
