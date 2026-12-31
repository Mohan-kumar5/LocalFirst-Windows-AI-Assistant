"""Tests for the production read-only UIA boundary; no Windows capture or actions."""
import dataclasses
import unittest
from unittest.mock import Mock,patch
from hover_capture_types import CaptureError,WindowIdentity,PreviewFrame
from hover_uia_calculator import (candidate, trusted_calculator, inspect_calculator, WindowsReadOnlyUIA,
    Element,CALC_FAMILY,Preflight,preflight_calculator,preview_calculator_step,calculator_preview_current)

ROOT=r"C:\Program Files"
PATH=ROOT+r"\WindowsApps\Microsoft.WindowsCalculator_11.2505.2.0_x64__8wekyb3d8bbwe\CalculatorApp.exe"

class UIAReadTests(unittest.TestCase):
    def setUp(self):
        self.target=WindowIdentity(11,20,100,"Calculator","ApplicationFrameWindow")
        self.button=Element("num7Button","Button",21,(1,2,3),(120,220,150,250),"Seven",True,True)
        self.result=Element("CalculatorResults","Text",21,(4,5,6),(105,110,190,140),"Display is 0",True,True)
        self.frame=PreviewFrame(b"png",b"jpeg",9,99.9,640,360)
        self.latest=Mock(return_value=(2,self.frame))
        self.identity=Mock(return_value=self.target)
        self.read=Mock(return_value=(self.button,self.result))
        self.process=Mock(return_value=(PATH,101,CALC_FAMILY,ROOT))
        self.geometry=Mock(return_value=(100,100,300,300))
        self.clock=Mock(return_value=100)
    def inspect(self):
        return inspect_calculator(self.target,self.latest,self.identity,self.read,self.process,self.geometry,self.clock)
    def test_correct_read_only_current_snapshot(self):
        s=self.inspect()
        self.assertEqual(s.display,"0");self.assertEqual(s.button_runtime_id,(1,2,3))
        self.assertEqual(s.frame_sequence,9);self.assertEqual(s.calculator_pid,21)
        self.assertEqual(self.read.call_count,2)
        self.assertEqual(self.process.call_count,2)
        self.assertFalse(hasattr(s,"jpeg"))
    def test_supported_title_class_and_positive_identity(self):
        for changes in (dict(title="Notepad"),dict(title="Calculator — private"),dict(class_name="evil"),dict(pid=0),dict(born=0)):
            with self.subTest(changes=changes):
                self.target=dataclasses.replace(WindowIdentity(11,20,100,"Calculator","ApplicationFrameWindow"),**changes)
                self.identity.return_value=self.target
                self.assertFalse(candidate(self.target))
                with self.assertRaises(CaptureError):self.inspect()
        self.read.assert_not_called()
    def test_process_path_and_family_strict(self):
        self.assertTrue(trusted_calculator(PATH,ROOT))
        for p in [r"C:\Users\user\CalculatorApp.exe",ROOT+r"\WindowsApps\Fake_1.0_x64__8wekyb3d8bbwe\CalculatorApp.exe",
                  ROOT+r"\WindowsApps\Microsoft.WindowsCalculator_1.0_x64__notmicrosoft\CalculatorApp.exe",PATH+r"\extra.exe",PATH.replace("CalculatorApp.exe","other.exe"),""]:
            self.assertFalse(trusted_calculator(p,ROOT))
        self.process.return_value=(PATH,101,"different",ROOT)
        with self.assertRaisesRegex(CaptureError,"identity"):self.inspect()
    def test_stale_and_future_frames_refuse_before_read(self):
        for stamp in (98.0,101.0):
            self.latest.return_value=(2,dataclasses.replace(self.frame,timestamp=stamp))
            with self.assertRaises(CaptureError):self.inspect()
        self.read.assert_not_called()
    def test_scope_changes_refused(self):
        self.identity.side_effect=[self.target,dataclasses.replace(self.target,born=999)]
        with self.assertRaisesRegex(CaptureError,"changed"):self.inspect()
    def test_changed_target_runtime_id_refused(self):
        self.read.side_effect=[(self.button,self.result),(dataclasses.replace(self.button,runtime_id=(3,4,5)),self.result)]
        with self.assertRaisesRegex(CaptureError,"changed"):self.inspect()
    def test_changed_frame_or_generation_refused(self):
        for second in ((3,self.frame),(2,dataclasses.replace(self.frame,jpeg=b"new",sequence=10)),None,
                       (2,dataclasses.replace(self.frame,width=800,sequence=10))):
            self.latest.side_effect=[(2,self.frame),second]
            with self.assertRaisesRegex(CaptureError,"changed"):self.inspect()
    def test_reject_unexpected_content_ambiguity_geometry_and_scope(self):
        for changes in (dict(auto_id="other"),dict(control_type="Edit"),dict(pid=22),dict(visible=False),dict(enabled=False),
                        dict(rect=(0,0,20,20)),dict(runtime_id=()),dict(name="open secret")):
            self.read.return_value=(dataclasses.replace(self.button,**changes),self.result)
            with self.assertRaises(CaptureError):self.inspect()
        self.read.return_value=(self.button,dataclasses.replace(self.result,name="Display is 123456"))
        with self.assertRaises(CaptureError):self.inspect()
    def test_refuse_slow_inspection(self):
        self.clock.side_effect=[100,102]
        with self.assertRaises(CaptureError):self.inspect()
    def test_same_process_birth_must_match(self):
        self.button=dataclasses.replace(self.button,pid=self.target.pid)
        self.result=dataclasses.replace(self.result,pid=self.target.pid)
        self.read.return_value=(self.button,self.result)
        with self.assertRaises(CaptureError):self.inspect()
    def test_non_windows_no_optional_import(self):
        with patch("hover_uia_calculator.sys.platform","linux"),self.assertRaisesRegex(CaptureError,"Windows-only"):
            WindowsReadOnlyUIA()

class AdapterTests(unittest.TestCase):
    def test_exact_two_ids_no_other_names_read(self):
        adapter=object.__new__(WindowsReadOnlyUIA)
        adapter.desktop=Mock();adapter.process=Mock(return_value=(PATH,101,CALC_FAMILY,ROOT))
        root=adapter.desktop.window.return_value.wrapper_object.return_value
        def control(id,kind,name,pid,runtime):
            c=Mock();c.element_info.automation_id=id;c.element_info.control_type=kind
            c.element_info.process_id=pid;c.element_info.name=name;c.element_info.runtime_id=runtime
            c.rectangle.return_value.left=120;c.rectangle.return_value.top=130
            c.rectangle.return_value.right=150;c.rectangle.return_value.bottom=155
            c.is_visible.return_value=True;c.is_enabled.return_value=True
            return c
        btn=control("num7Button","Button","Seven",21,[1,2,3])
        res=control("CalculatorResults","Text","Display is 0",21,[4,5,6])
        other=control("unknown","Button","unrelated",21,[7])
        root.descendants.side_effect=[[other,btn],[res]]
        button,result=adapter.read(11)
        self.assertEqual(button.auto_id,"num7Button");self.assertEqual(result.name,"Display is 0")
        adapter.desktop.window.assert_called_once_with(handle=11)
        self.assertEqual(root.descendants.call_args_list[0].kwargs,{"control_type":"Button","depth":12})
        other.rectangle.assert_not_called();btn.click.assert_not_called();btn.invoke.assert_not_called()
    def test_duplicate_and_wrong_package_refused(self):
        adapter=object.__new__(WindowsReadOnlyUIA)
        adapter.desktop=Mock();adapter.process=Mock(return_value=None)
        root=adapter.desktop.window.return_value.wrapper_object.return_value
        c=Mock();c.element_info.automation_id="num7Button"
        root.descendants.return_value=[c,c]
        with self.assertRaises(CaptureError):adapter.read(11)
        adapter.process.assert_not_called()
        root.descendants.return_value=[c]
        c.element_info.process_id=21
        with self.assertRaises(CaptureError):adapter.read(11)
        c.rectangle.assert_called_once()
        c.invoke.assert_not_called()

class PreflightTests(unittest.TestCase):
    setUp=UIAReadTests.setUp
    def call_preflight(self,read,focus=None,cancelled=lambda:False):
        return preflight_calculator(self.target,self.identity,focus or Mock(return_value=11),self.geometry,read,cancelled,self.clock)
    def test_no_capture_focus_or_identity_mismatch(self):
        read=Mock()
        self.assertIn("not focused",self.call_preflight(read,Mock(return_value=12)).reason)
        read.assert_not_called()
        self.identity.return_value=None
        self.assertIn("identity",self.call_preflight(read).reason);read.assert_not_called()
    def test_stale_focus_after_read_discards_counts(self):
        focus=Mock(return_value=11)
        def read(*args):
            focus.return_value=12
            return Preflight("unique scoped metadata found; values not inspected",100,1,1)
        r=self.call_preflight(read,focus);self.assertEqual(r,Preflight("scope changed or deadline"))
    def test_cancelled_before_read(self):
        read=Mock();self.assertIn("deadline",self.call_preflight(read,cancelled=lambda:True).reason);read.assert_not_called()
    def test_adapter_exact_metadata_only(self):
        a=object.__new__(WindowsReadOnlyUIA);a.desktop=Mock();a.process=Mock(return_value=(PATH,101,CALC_FAMILY,ROOT))
        root=a.desktop.window.return_value.wrapper_object.return_value.element_info
        root.handle=11;root.process_id=20
        def node(kind,auto,rid):
            n=Mock();n.control_type=kind;n.automation_id=auto;n.process_id=21;n.runtime_id=rid
            n.rectangle.left=120;n.rectangle.top=130;n.rectangle.right=150;n.rectangle.bottom=155
            n.visible=True;n.enabled=True;n.iter_children.return_value=iter(())
            return n
        btn=node("Button","num7Button",(1,2));result=node("Text","CalculatorResults",(3,4));other=node("Text","other",(5,6))
        root.iter_children.return_value=iter((btn,result,other))
        r=a.preflight(self.target,(100,100,300,300),lambda:True)
        self.assertEqual(r,Preflight("unique scoped metadata found; values not inspected",3,1,1))
        self.assertNotIn(PATH,r.summary());self.assertNotIn("other",r.summary());other.rectangle.assert_not_called()
        root.handle=99
        self.assertIn("root",a.preflight(self.target,(100,100,300,300),lambda:True).reason)
    def test_node_cap_and_duplicate_no_package_probe(self):
        a=object.__new__(WindowsReadOnlyUIA);a.desktop=Mock();a.process=Mock()
        root=a.desktop.window.return_value.wrapper_object.return_value.element_info
        root.handle=11;root.process_id=20
        def n():
            x=Mock();x.control_type="Button";x.automation_id="num7Button";x.iter_children.side_effect=lambda:iter(());return x
        root.iter_children.return_value=iter((n(),n()))
        self.assertEqual(a.preflight(self.target,(100,100,300,300),lambda:True),Preflight("exact control missing or ambiguous",2,2,0))
        root.iter_children.return_value=iter(n() for _ in range(257))
        self.assertEqual(a.preflight(self.target,(100,100,300,300),lambda:True).nodes,256);a.process.assert_not_called()

class CalculatorStepTests(unittest.TestCase):
    def setUp(self):
        UIAReadTests.setUp(self)
        self.frame=dataclasses.replace(self.frame,window_rect=(100,100,300,300));self.latest.return_value=(2,self.frame)
        self.focus=Mock(return_value=11)
        self.metadata=Mock(return_value=Preflight("unique scoped metadata found; values not inspected",6,1,1))
        self.cancelled=Mock(return_value=False)
    def preview(self):
        return preview_calculator_step(self.target,2,self.latest,self.identity,self.focus,self.geometry,self.metadata,self.read,self.process,self.cancelled,self.clock)
    def current(self,p):
        return calculator_preview_current(p,self.latest,self.identity,self.focus,self.geometry,self.cancelled,self.clock)
    def test_valid_preview_only(self):
        p=self.preview();self.assertIn("expected display 7, not observed",p.summary());self.assertTrue(self.current(p))
        self.assertFalse(hasattr(p,"execute"));self.assertFalse(hasattr(p,"jpeg"))
    def test_missing_geometry_or_focus_no_metadata(self):
        for frame,focus in ((dataclasses.replace(self.frame,window_rect=None),11),(self.frame,12)):
            self.latest.return_value=(2,frame);self.focus.return_value=focus
            with self.assertRaises(CaptureError):self.preview()
        self.metadata.assert_not_called();self.read.assert_not_called()
    def test_preflight_refusal_never_reads_values(self):
        self.metadata.return_value=Preflight("exact control missing or ambiguous",6,0,1)
        with self.assertRaisesRegex(CaptureError,"preflight"):self.preview()
        self.read.assert_not_called()
    def test_display_nonzero_refuses(self):
        self.read.return_value=(self.button,dataclasses.replace(self.result,name="Display is 7"))
        with self.assertRaisesRegex(CaptureError,"display 0"):self.preview()
    def test_changed_focus_during_read_refuses(self):
        def read(h):
            self.focus.return_value=99;return self.button,self.result
        self.read.side_effect=read
        with self.assertRaises(CaptureError):self.preview()
    def test_changed_generation_stop_or_content_expires(self):
        p=self.preview()
        for current in ((3,self.frame),(2,dataclasses.replace(self.frame,jpeg=b"changed")),(2,dataclasses.replace(self.frame,window_rect=None)),(2,dataclasses.replace(self.frame,width=1)),None):
            self.latest.return_value=current;self.assertFalse(self.current(p))
        self.latest.return_value=(2,self.frame);self.cancelled.return_value=True;self.assertFalse(self.current(p))
    def test_absolute_expiry_and_focus_geometry(self):
        p=self.preview();self.clock.return_value=102;self.assertFalse(self.current(p))
        self.clock.return_value=100;self.focus.return_value=12;self.assertFalse(self.current(p))
        self.focus.return_value=11;self.geometry.return_value=(1,2,3,4);self.assertFalse(self.current(p))
    def test_cancel_before_metadata(self):
        self.cancelled.return_value=True
        with self.assertRaises(CaptureError):self.preview()
        self.metadata.assert_not_called()
if __name__=="__main__":unittest.main()
