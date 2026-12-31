"""One-shot action gate and actual native adapter method, injected provider.
No real native invocation, capture, mouse or keys in these tests.
"""
import dataclasses
import sys
import types
import unittest
from unittest.mock import Mock,patch
from hover_capture_types import WindowIdentity,PreviewFrame,CaptureError
from hover_uia_calculator import Element,Preflight,preview_calculator_step
from hover_calculator_action import OneShotCalculator,WindowsCalculatorInvoke,ActionResult,native_uia_thread
from test_hover_uia_calculator import PATH,ROOT,CALC_FAMILY

class SliceTests(unittest.TestCase):
    def setUp(self):
        self.now=100.0;self.target=WindowIdentity(11,20,100,'Calculator','ApplicationFrameWindow')
        self.rect=(100,100,300,300);self.frame=PreviewFrame(b'png',b'old',9,99.9,640,360,self.rect);self.g=2
        self.btn=Element('num7Button','Button',21,(1,2,3),(120,220,150,250),'Seven',True,True)
        self.result=Element('CalculatorResults','Text',21,(4,5,6),(105,110,190,140),'Display is 0',True,True)
        self.focus=11;self.input=42;self.cancelled=False;self.advance=True;self.on_sleep=None
        self.gate=OneShotCalculator(clock=lambda:self.now,sleep=self.sleep)
        self.adapter=Mock();self.adapter.preflight.return_value=Preflight('unique scoped metadata found; values not inspected',2,1,1)
        self.adapter.read.side_effect=lambda _: (self.btn,self.result)
        self.adapter.process.return_value=(PATH,101,CALC_FAMILY,ROOT)
        self.adapter.invoke7.side_effect=self.invoke_success
    def sleep(self,seconds):
        self.now+=seconds
        if self.advance:self.frame=dataclasses.replace(self.frame,sequence=self.frame.sequence+1,timestamp=self.now)
        if self.on_sleep:self.on_sleep()
    def latest(self):return self.g,self.frame
    def identity(self,hwnd):return self.target if hwnd==self.target.hwnd else None
    def foreground(self):return self.focus
    def geometry(self,hwnd):return self.rect
    def preview(self):
        return preview_calculator_step(self.target,self.g,self.latest,self.identity,self.foreground,self.geometry,
                self.adapter.preflight,self.adapter.read,self.adapter.process,clock=lambda:self.now)
    def authorize(self):
        p=self.preview();t=self.gate.authorize(p,confirmed=True,target=self.target,generation=self.g)
        self.frame=dataclasses.replace(self.frame,sequence=10,timestamp=self.now)
        return t
    def run_once(self,t):
        return self.gate.run(t,latest=self.latest,identity=self.identity,foreground=self.foreground,
                geometry=self.geometry,adapter=self.adapter,input_stamp=lambda:self.input,cancelled=lambda:self.cancelled)
    def invoke_success(self,snap,guard,commit):
        self.assertTrue(guard());self.assertTrue(commit())
        self.assertFalse(commit())
        self.result=dataclasses.replace(self.result,name='Display is 7')
        self.now+=.01;self.frame=dataclasses.replace(self.frame,jpeg=b'new',sequence=self.frame.sequence+1,timestamp=self.now)
    def test_actual_gate_one_invoke_independent_readback_and_receipt(self):
        t=self.authorize();r=self.run_once(t)
        self.assertEqual(r,ActionResult('observed',True,11,13,'7'))
        self.assertFalse(r.receipt()['server_verified'])
        self.assertEqual(r.receipt()['observed_display'],'7')
        self.assertEqual(self.run_once(t).state,'refused');self.adapter.invoke7.assert_called_once()
    def test_permission_required_and_wrong_target(self):
        p=self.preview()
        for confirmed,target in ((False,self.target),(True,dataclasses.replace(self.target,born=101))):
            with self.assertRaises(CaptureError):self.gate.authorize(p,confirmed=confirmed,target=target,generation=self.g)
        self.assertEqual(self.run_once(None).state,'refused');self.adapter.invoke7.assert_not_called()
    def test_stop_focus_or_generation_changes_refuse(self):
        for cause in ('stop','focus','generation','runtime_id','result','same_frame'):
            with self.subTest(cause=cause):
                self.setUp();t=self.authorize()
                if cause=='stop':self.gate.cancel()
                if cause=='focus':self.focus=99
                if cause=='generation':self.g+=1
                if cause=='runtime_id':self.btn=dataclasses.replace(self.btn,runtime_id=(8,))
                if cause=='result':self.result=dataclasses.replace(self.result,name='Display is 7')
                if cause=='same_frame':self.frame=dataclasses.replace(self.frame,sequence=9);self.advance=False
                self.assertEqual(self.run_once(t).state,'refused')
                self.adapter.invoke7.assert_not_called()
    def test_user_input_changed_before_commit_refuses(self):
        t=self.authorize()
        def invoke(snap,guard,commit):
            self.input+=1;self.assertFalse(guard());self.assertFalse(commit())
        self.adapter.invoke7.side_effect=invoke
        self.assertEqual(self.run_once(t).state,'refused')
    def test_hresult_alone_is_uncertain_no_retry(self):
        t=self.authorize()
        def submitted(snap,guard,commit):self.assertTrue(commit())
        self.adapter.invoke7.side_effect=submitted
        r=self.run_once(t);self.assertEqual(r.state,'uncertain');self.assertTrue(r.dispatch_started)
        self.assertEqual(self.run_once(t).state,'refused');self.adapter.invoke7.assert_called_once()
    def test_cancel_after_dispatch_discards_result(self):
        t=self.authorize()
        def stopped(snap,guard,commit):
            self.invoke_success(snap,guard,commit);self.gate.cancel()
        self.adapter.invoke7.side_effect=stopped
        r=self.run_once(t);self.assertEqual(r.state,'uncertain');self.assertIsNone(r.display)
    def test_changed_ui_without_changed_frame_not_verified(self):
        t=self.authorize()
        def no_frame(snap,guard,commit):
            self.assertTrue(commit());self.result=dataclasses.replace(self.result,name='Display is 7')
        self.adapter.invoke7.side_effect=no_frame
        self.assertEqual(self.run_once(t).state,'uncertain')
    def test_pre_settle_requires_distinct_and_new_timestamp_frames(self):
        for cause in ('repeated','same_stamp','future','drift','rollback','same_seq_changed','geometry','stop_wait'):
            with self.subTest(cause=cause):
                self.setUp();t=self.authorize()
                if cause=='repeated':self.advance=False
                if cause=='same_stamp':self.on_sleep=lambda:setattr(self,'frame',dataclasses.replace(self.frame,timestamp=100.0))
                if cause=='future':self.frame=dataclasses.replace(self.frame,timestamp=self.now+1)
                if cause=='drift':self.on_sleep=lambda:setattr(self,'frame',dataclasses.replace(self.frame,jpeg=b'drift'))
                if cause=='rollback':self.on_sleep=lambda:setattr(self,'frame',dataclasses.replace(self.frame,sequence=8))
                if cause=='same_seq_changed':
                    self.advance=False;self.on_sleep=lambda:setattr(self,'frame',dataclasses.replace(self.frame,jpeg=b'drift'))
                if cause=='geometry':self.on_sleep=lambda:setattr(self,'rect',(101,100,301,300))
                if cause=='stop_wait':self.on_sleep=self.gate.cancel
                self.assertEqual(self.run_once(t).state,'refused');self.adapter.invoke7.assert_not_called()
    def test_post_settle_rejects_one_frame_or_late_drift_stop(self):
        for cause in ('one_frame','drift','stop_wait','focus'):
            with self.subTest(cause=cause):
                self.setUp();t=self.authorize()
                def invoked(snap,guard,commit):
                    self.invoke_success(snap,guard,commit)
                    if cause=='one_frame':self.advance=False
                    if cause=='drift':self.on_sleep=lambda:setattr(self,'frame',dataclasses.replace(self.frame,jpeg=b'drift'))
                    if cause=='stop_wait':self.on_sleep=self.gate.cancel
                    if cause=='focus':self.focus=99
                self.adapter.invoke7.side_effect=invoked
                r=self.run_once(t);self.assertEqual(r.state,'uncertain');self.assertTrue(r.dispatch_started);self.assertIsNone(r.display);self.adapter.invoke7.assert_called_once()
    def test_final_frame_move_between_settle_and_commit_refused(self):
        t=self.authorize()
        def changed(snap,guard,commit):
            self.now+=.01;self.frame=dataclasses.replace(self.frame,jpeg=b'drift',sequence=self.frame.sequence+1,timestamp=self.now)
            self.assertFalse(guard());self.assertFalse(commit())
        self.adapter.invoke7.side_effect=changed
        self.assertEqual(self.run_once(t).state,'refused')
    def test_newest_frame_or_age_after_final_scope_reads_refuses(self):
        for cause in ('published','aged'):
            with self.subTest(cause=cause):
                self.setUp();t=self.authorize();original=self.latest;calls=0
                def latest():
                    nonlocal calls
                    calls+=1
                    if calls==2:
                        if cause=='published':
                            self.now+=.01;self.frame=dataclasses.replace(self.frame,sequence=self.frame.sequence+1,timestamp=self.now,jpeg=b'drift')
                        else:self.now+=1.1
                    return original()
                self.latest=latest
                self.assertEqual(self.run_once(t).state,'refused');self.adapter.invoke7.assert_not_called()
    def test_commit_then_exception_uncertain(self):
        t=self.authorize()
        def fail(snap,guard,commit):
            self.assertTrue(commit());raise OSError('native outcome unavailable')
        self.adapter.invoke7.side_effect=fail
        self.assertEqual(self.run_once(t).state,'uncertain');self.adapter.invoke7.assert_called_once()

class NativeAdapterTests(unittest.TestCase):
    def test_exact_production_invoke_path_only_fixed_control(self):
        fx=SliceTests();fx.setUp();snap=fx.preview().snapshot
        adapter=object.__new__(WindowsCalculatorInvoke);adapter.desktop=Mock()
        adapter.process=Mock(return_value=(PATH,101,CALC_FAMILY,ROOT))
        root=adapter.desktop.window.return_value.wrapper_object.return_value.element_info
        root.handle=11;root.process_id=20
        def info(e):
            node=Mock();node.automation_id=e.auto_id;node.control_type=e.control_type;node.process_id=e.pid
            node.runtime_id=e.runtime_id;node.name=e.name;node.visible=e.visible;node.enabled=e.enabled
            node.rectangle=types.SimpleNamespace(left=e.rect[0],top=e.rect[1],right=e.rect[2],bottom=e.rect[3])
            node.iter_children.side_effect=lambda:iter(())
            return node
        button=info(fx.btn);result=info(fx.result)
        root.iter_children.side_effect=lambda:iter((button,result))
        wrapper=Mock();pattern=wrapper.iface_invoke
        module=types.ModuleType('pywinauto.controls.uiawrapper');module.UIAWrapper=Mock(return_value=wrapper)
        with patch('hover_calculator_action.sys.platform','win32'),patch.dict(sys.modules,{'pywinauto.controls.uiawrapper':module}):
            adapter.invoke7(snap,lambda:True,lambda:True)
            pattern.Invoke.assert_called_once_with()
            module.UIAWrapper.assert_called_once_with(button)
            pattern.Invoke.reset_mock()
            result.name='Display is 7'
            with self.assertRaises(CaptureError):adapter.invoke7(snap,lambda:True,lambda:True)
            pattern.Invoke.assert_not_called()
            result.name='Display is 0'
            with self.assertRaises(CaptureError):adapter.invoke7(snap,lambda:True,lambda:False)
            pattern.Invoke.assert_not_called()
            # Fresh capture occurs after obtaining pattern, then exact controls
            # are re-read before commit; drift cannot be authorized.
            committed=Mock(return_value=True)
            refresh=Mock(side_effect=lambda:setattr(result,'name','Display is 7') or True)
            with self.assertRaises(CaptureError):adapter.invoke7(snap,lambda:True,committed,refresh=refresh)
            refresh.assert_called_once();committed.assert_not_called();pattern.Invoke.assert_not_called()
            result.name='Display is 0'
            adapter.invoke7(snap,lambda:True,committed,refresh=lambda:True)
            committed.assert_called_once();pattern.Invoke.assert_called_once_with();pattern.Invoke.reset_mock()
            root.iter_children.side_effect=lambda:iter((button,button,result))
            with self.assertRaises(CaptureError):adapter.invoke7(snap,lambda:True,lambda:True)
            pattern.Invoke.assert_not_called()
    def test_worker_com_apartment_balanced_and_fail_closed(self):
        dll=Mock()
        for value in (0,1,-2147417850):
            dll.reset_mock();dll.CoInitializeEx.return_value=value
            with patch('hover_calculator_action.sys.platform','win32'),patch('hover_calculator_action.ctypes.WinDLL',return_value=dll,create=True):
                if value in (0,1):
                    with native_uia_thread():pass
                    dll.CoUninitialize.assert_called_once_with()
                else:
                    with self.assertRaises(CaptureError):
                        with native_uia_thread():self.fail('COM init failed')
                    dll.CoUninitialize.assert_not_called()

    def test_native_adapter_non_windows_no_dispatch(self):
        fx=SliceTests();fx.setUp()
        adapter=object.__new__(WindowsCalculatorInvoke)
        with patch('hover_calculator_action.sys.platform','linux'),self.assertRaises(CaptureError):
            adapter.invoke7(fx.preview().snapshot,lambda:True,lambda:True)
