"""Geometry and scope safety tests; not Windows rendering or input tests."""
from dataclasses import replace
import ctypes
from ctypes import wintypes
import os
import unittest
from unittest.mock import Mock

from seyvi_annotation_fixture import Rect,Scope,Mark,ScopeGate,TargetSnapshot,project,normalized_box,pointer_polygon,Win32,FixtureChoice,callout_rect,geometry_preview,OverlayLease,OverlayRender

class NativeAnnotationTests(unittest.TestCase):
    def setUp(self):
        self.rect=Rect(100,200,800,600)
        self.scope=Scope(123,77,self.rect,96,True,True)
        self.gate=ScopeGate(123,77)
        self.mark=Mark("box",(100,200,600,800))
    def test_geometry_exact(self):
        self.assertEqual(project(self.mark,self.rect),(80,120,480,480))
    def test_negative_monitor_coordinates(self):
        rect=Rect(-1920,0,1920,1080)
        target=Rect(-1728,108,960,540)
        self.assertEqual(normalized_box(rect,target),(100,100,600,600))
        self.assertEqual(project(Mark("circle",(100,100,600,600)),rect),(192,108,1152,648))
    def test_target_not_contained(self):
        for bad in [Rect(90,200,20,20),Rect(890,200,20,20),Rect(100,790,20,20)]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):normalized_box(self.rect,bad)
    def test_reject_invalid_shape_geometry(self):
        for kind,box in [("click",(0,0,100,100)),("box",(0,0,9,100)),("box",(-1,0,100,100)),
                         ("pointer",(0,0,1001,100)),("box",(0,0,10.1,100)),("box",(0,0,False,100))]:
            with self.subTest(kind=kind,box=box),self.assertRaises(ValueError):Mark(kind,box)
    def test_never_show_without_explicit_arm(self):
        self.assertIsNone(self.gate.tick(self.scope,0))
    def test_arm_and_expiry(self):
        self.assertTrue(self.gate.arm(self.scope,self.mark,0))
        self.assertEqual(self.gate.tick(self.scope,7.999),(80,120,480,480))
        self.assertIsNone(self.gate.tick(self.scope,8));self.assertIsNone(self.gate.tick(self.scope,9))
    def test_focus_loss_clears_no_resume_automatically(self):
        self.assertTrue(self.gate.arm(self.scope,self.mark,0))
        self.assertIsNone(self.gate.tick(replace(self.scope,foreground=False),1))
        self.assertIsNone(self.gate.tick(self.scope,2))
    def test_minimized_or_hidden_clears(self):
        self.gate.arm(self.scope,self.mark,0)
        self.assertIsNone(self.gate.tick(replace(self.scope,visible=False),1))
    def test_dpi_change_clears(self):
        self.gate.arm(self.scope,self.mark,0)
        self.assertIsNone(self.gate.tick(replace(self.scope,dpi=144),1))
    def test_move_resize_clear(self):
        for rect in [Rect(101,200,800,600),Rect(100,200,801,600),Rect(100,199,800,600)]:
            self.gate.arm(self.scope,self.mark,0)
            self.assertIsNone(self.gate.tick(replace(self.scope,client=rect),1))
    def test_pid_or_handle_mismatch_refused(self):
        for scope in [replace(self.scope,pid=78),replace(self.scope,hwnd=124),replace(self.scope,dpi=0)]:
            self.assertFalse(self.gate.arm(scope,self.mark,0))
            self.gate.arm(self.scope,self.mark,0)
            self.assertIsNone(self.gate.tick(scope,1))
    def test_clear_is_terminal(self):
        self.gate.arm(self.scope,self.mark,0);self.gate.clear()
        self.assertIsNone(self.gate.tick(self.scope,1))
    def test_nonfinite_time_rejected(self):
        self.assertFalse(self.gate.arm(self.scope,self.mark,float("nan")))
        self.gate.arm(self.scope,self.mark,0)
        self.assertIsNone(self.gate.tick(self.scope,float("inf")))
    def test_bad_rect(self):
        for args in [(0,0,0,20),(0,0,100,-1),(0,0,32769,10),(0.1,0,100,100)]:
            with self.subTest(args=args),self.assertRaises(ValueError):Rect(*args)
    def snapshot(self):
        return TargetSnapshot(456,77,123,Rect(180,320,400,360),True)
    def test_target_exact_scope_valid(self):
        target=self.snapshot()
        self.assertTrue(self.gate.arm(self.scope,self.mark,10,target))
        self.assertEqual(self.gate.tick(self.scope,10.1,target),(80,120,480,480))
    def test_target_moved_hidden_replaced_or_reparented_clears(self):
        target=self.snapshot()
        for changed in [replace(target,client=Rect(181,320,400,360)),
                        replace(target,client=Rect(180,320,401,360)),replace(target,visible=False),
                        replace(target,hwnd=457),replace(target,root=999),replace(target,pid=78),None]:
            with self.subTest(changed=changed):
                self.assertTrue(self.gate.arm(self.scope,self.mark,0,target))
                self.assertIsNone(self.gate.tick(self.scope,1,changed))
                self.assertIsNone(self.gate.tick(self.scope,2,target))
    def test_target_wrong_geometry_and_identity_refused_at_arm(self):
        target=self.snapshot()
        for changed in [replace(target,client=Rect(0,0,20,20)),
                        replace(target,client=Rect(180,320,420,360)),replace(target,hwnd=123),
                        replace(target,hwnd=0),replace(target,pid=78),replace(target,root=999),
                        replace(target,visible=False),replace(target,client=None)]:
            with self.subTest(changed=changed):
                self.assertFalse(self.gate.arm(self.scope,self.mark,0,changed))
    def test_monotonic_clock_rollback_never_resurrects(self):
        target=self.snapshot();self.assertTrue(self.gate.arm(self.scope,self.mark,10,target))
        self.assertIsNotNone(self.gate.tick(self.scope,11,target))
        self.assertIsNone(self.gate.tick(self.scope,10.5,target))
        self.assertIsNone(self.gate.tick(self.scope,12,target))
    def test_malformed_time_and_scope_fail_closed(self):
        for time in [None,False,"1",-1,10**1000,float("nan"),float("inf")]:
            self.assertFalse(self.gate.arm(self.scope,self.mark,time))
        self.assertFalse(self.gate.arm(replace(self.scope,client=None),self.mark,0))
    def test_pointer_never_spills_outside_client(self):
        for width,height in [(1,1),(5,4),(800,600),(2560,1080)]:
            r=Rect(-1050,-20,width,height)
            for coords in [(0,0,1,1),(width-1,height-1,width,height),project(self.mark,r)]:
                points=pointer_polygon(coords,r)
                self.assertEqual(len(points),14)
                self.assertTrue(all(0<=x<width for x in points[::2]))
                self.assertTrue(all(0<=y<height for y in points[1::2]))
    def test_five_mark_styles_and_three_scoped_choices(self):
        for target in ("button","entry","counter"):
            for kind in ("box","circle","underline","pointer","callout"):
                selection=FixtureChoice(target,kind)
                mark=Mark(kind,self.mark.box)
                self.assertTrue(self.gate.arm(self.scope,mark,0,self.snapshot(),selection))
                self.assertEqual(self.gate.tick(self.scope,1,self.snapshot(),selection),(80,120,480,480))
    def test_selection_switch_clears_even_with_identical_geometry(self):
        choice=FixtureChoice("button","box")
        for changed in (FixtureChoice("entry","box"),FixtureChoice("button","underline"),None):
            self.assertTrue(self.gate.arm(self.scope,self.mark,0,self.snapshot(),choice))
            self.assertIsNone(self.gate.tick(self.scope,1,self.snapshot(),changed))
            self.assertIsNone(self.gate.tick(self.scope,2,self.snapshot(),choice))
    def test_uncertain_or_unknown_choice_refused(self):
        with self.assertRaises(ValueError):FixtureChoice("arbitrary_hwnd","box")
        with self.assertRaises(ValueError):FixtureChoice("button","click")
        self.assertFalse(self.gate.arm(self.scope,self.mark,0,self.snapshot(),FixtureChoice("button","circle")))
        self.assertFalse(self.gate.arm(self.scope,self.mark,0,None,FixtureChoice("button","box")))
    def test_pointer_flips_at_edges(self):
        r=Rect(0,0,800,600)
        points=pointer_polygon((790,590,800,600),r)
        self.assertLess(min(points[::2]),points[0])
        self.assertLess(min(points[1::2]),points[1])
        self.assertEqual((points[0],points[1]),(795,595))
    def test_callout_prefers_above_then_below(self):
        r=Rect(0,0,800,600)
        self.assertEqual(callout_rect((100,100,200,150),r,100,20),(100,63,216,93))
        self.assertEqual(callout_rect((100,1,200,50),r,100,20),(100,57,216,87))
    def test_callout_uses_side_if_no_vertical_space(self):
        r=Rect(0,0,400,100)
        self.assertEqual(callout_rect((100,0,200,100),r,80,20),(207,0,303,30))
        self.assertEqual(callout_rect((300,0,400,100),r,80,20),(197,0,293,30))
    def test_callout_never_obscures_target_or_leaves_client(self):
        r=Rect(-800,-200,800,600)
        for x in [0,100,700]:
            for y in [0,100,550]:
                target=(x,y,x+100,y+50)
                box=callout_rect(target,r,120,25)
                self.assertIsNotNone(box)
                l,t,bx,by=box
                self.assertTrue(0<=l<bx<=800 and 0<=t<by<=600)
                self.assertTrue(bx<=target[0] or l>=target[2] or by<=target[1] or t>=target[3])
    def test_callout_impossible_or_malformed_refused(self):
        r=Rect(0,0,100,100)
        self.assertIsNone(callout_rect((0,0,100,100),r,10,10))
        self.assertIsNone(callout_rect((5,5,20,20),r,100,100))
        self.assertIsNone(callout_rect((5,5,20,20),r,False,10))
    def test_adapter_snapshot_only_reads_child(self):
        a=Win32.__new__(Win32);a.pid=Mock(return_value=77);a.top=Mock(return_value=123)
        a.rect=Mock(return_value=self.snapshot().client);a.visible=Mock(return_value=True)
        self.assertEqual(a.target_snapshot(456),self.snapshot())
        for method in (a.pid,a.top,a.rect,a.visible):method.assert_called_once_with(456)
    def preview_read(self, selection=None):
        selection=selection or FixtureChoice("button","box")
        return (self.scope,selection,(
            ("button",TargetSnapshot(456,77,123,Rect(180,320,100,60),True)),
            ("entry",TargetSnapshot(457,77,123,Rect(300,400,140,20),True)),
            ("counter",TargetSnapshot(458,77,123,Rect(400,480,100,20),True))))
    def test_geometry_preview_checks_all_three_targets_without_arming(self):
        for key in ("button","entry","counter"):
            selection=FixtureChoice(key,"circle")
            reader=Mock(return_value=self.preview_read(selection))
            result=geometry_preview(reader,selection,Mock(side_effect=[1,1.01,1.02]))
            self.assertEqual(result.status,"fixture-verified")
            self.assertFalse(result.native_allowed)
            self.assertEqual(reader.call_count,2)
            self.assertIsNone(self.gate.mark)
    def test_geometry_preview_rejects_moved_hidden_overlapping_or_replaced_child(self):
        selection=FixtureChoice("button","box")
        scope,choice,children=self.preview_read(selection)
        child=children[0][1]
        for changed in (replace(child,client=Rect(181,320,100,60)),replace(child,visible=False),
                        replace(child,hwnd=999),replace(child,pid=78),replace(child,root=222),
                        replace(child,client=children[1][1].client)):
            reader=Mock(side_effect=[(scope,choice,children),(scope,choice,(("button",changed),*children[1:]))])
            verdict=geometry_preview(reader,selection,Mock(side_effect=[1,1.01,1.02]))
            self.assertEqual(verdict.status,"preview-only")
            self.assertIsNone(verdict.point)
            self.assertFalse(verdict.native_allowed)
    def test_geometry_preview_rejects_focus_dpi_window_or_selection_changes(self):
        selection=FixtureChoice("button","box")
        first=self.preview_read(selection)
        for scope,choice in ((replace(self.scope,foreground=False),selection),
                             (replace(self.scope,dpi=144),selection),
                             (replace(self.scope,client=Rect(101,200,800,600)),selection),
                             (self.scope,FixtureChoice("entry","box"))):
            verdict=geometry_preview(Mock(side_effect=[first,(scope,choice,first[2])]),selection,
                                     Mock(side_effect=[1,1.01,1.02]))
            self.assertEqual(verdict.status,"preview-only")
    def test_geometry_preview_rejects_unchanged_frame_time_and_old_read(self):
        selection=FixtureChoice("button","box")
        for times in ([1,1,1.02],[1,4,4.01],[1,1.01,1.5]):
            verdict=geometry_preview(Mock(return_value=self.preview_read(selection)),selection,
                                     Mock(side_effect=times))
            self.assertEqual(verdict.status,"preview-only")
            self.assertFalse(verdict.native_allowed)
    def test_geometry_preview_rejects_duplicate_and_overlapping_children(self):
        selection=FixtureChoice("button","box")
        scope,choice,children=self.preview_read(selection)
        for child in (replace(children[1][1],hwnd=456),replace(children[1][1],client=children[0][1].client)):
            reader=Mock(return_value=(scope,choice,(children[0],("entry",child),children[2])))
            verdict=geometry_preview(reader,selection,Mock(side_effect=[1,1.01,1.02]))
            self.assertEqual(verdict.status,"preview-only")
    def test_geometry_preview_reader_failure_is_preview_only(self):
        verdict=geometry_preview(Mock(side_effect=RuntimeError("unavailable")),FixtureChoice("button","box"))
        self.assertEqual(verdict.status,"preview-only")
        self.assertFalse(verdict.native_allowed)
    def adapter(self):
        a=Win32.__new__(Win32);a.c=ctypes;a.w=wintypes
        a.pid=Mock(return_value=os.getpid());a.get_style=Mock(return_value=Win32.REQUIRED)
        a.layer_get=Mock(side_effect=lambda h,c,alpha,flags:(setattr(c._obj,"value",Win32.KEY),setattr(flags._obj,"value",Win32.LWA_COLORKEY),True)[-1])
        a.pos=Mock(return_value=True)
        return a
    def test_verify_click_through_style_and_key(self):
        a=self.adapter();self.assertTrue(a.style_verified(123))
        a.get_style.return_value=Win32.REQUIRED^Win32.WS_EX_TRANSPARENT
        self.assertFalse(a.style_verified(123));self.assertFalse(a.position_own_overlay(123,self.rect));a.pos.assert_not_called()
    def test_foreign_window_refused_before_styling(self):
        a=self.adapter();a.pid.return_value=os.getpid()+1
        self.assertFalse(a.style_verified(123));self.assertFalse(a.configure_own_overlay(123));a.get_style.assert_not_called()
    def test_color_key_missing_refused(self):
        a=self.adapter();a.layer_get.return_value=False;a.layer_get.side_effect=None
        self.assertFalse(a.style_verified(123))
    def test_position_uses_noactivate(self):
        a=self.adapter();self.assertTrue(a.position_own_overlay(123,self.rect))
        self.assertTrue(a.pos.call_args.args[-1]&0x10)
        self.assertEqual(a.pos.call_args.args[2:6],(100,200,800,600))
class OverlayRenderTests(unittest.TestCase):
    """Run actual Show/tick controller with instrumented no-OS adapter."""
    def setUp(self):
        self.scope=Scope(123,77,Rect(-800,200,800,600),96,True,True)
        self.target=TargetSnapshot(456,77,123,Rect(-720,320,400,360),True)
        self.choice=FixtureChoice("button","box")
        self.now=1.0
        self.lease=OverlayLease(ScopeGate(123,77),lambda:self.now)
        self.events=[]
        def read():
            self.events.append("read");self.now+=.001
            return self.scope,self.choice,self.target
        self.read=Mock(side_effect=read)
        def op(name):
            def f(*args):self.events.append(name);return True
            return Mock(side_effect=f)
        self.prepare=op("prepare");self.map=op("map");self.verify=op("verify")
        self.draw=op("draw");self.hide=op("hide")
        self.render=OverlayRender(self.lease,self.read,self.prepare,self.map,self.verify,self.draw,self.hide)
    def test_actual_show_path_fresh_reads_around_mapping_and_draw(self):
        token=self.render.show();self.assertTrue(self.lease.current(token))
        self.assertEqual(self.events,["hide","read","read","prepare","read","map","read","verify","read","draw","read","verify","read"])
        self.assertTrue(self.render.tick(token));self.assertEqual(self.events[-3:],["read","verify","read"])
        self.draw.assert_called_once()
    def test_failed_preparation_never_maps_or_draws(self):
        self.prepare.side_effect=lambda:False
        self.assertIsNone(self.render.show());self.map.assert_not_called();self.draw.assert_not_called()
        self.assertIsNone(self.lease.active);self.assertEqual(self.hide.call_count,2)
    def test_changed_target_pre_map_refuses_mapping(self):
        def moved():
            self.target=replace(self.target,client=Rect(-719,320,400,360));return True
        self.prepare.side_effect=moved
        self.assertIsNone(self.render.show());self.map.assert_not_called();self.draw.assert_not_called()
        self.assertEqual(self.hide.call_count,2)
    def test_changed_focus_during_mapping_never_draws(self):
        def wrong():
            self.scope=replace(self.scope,foreground=False);return True
        self.map.side_effect=wrong
        self.assertIsNone(self.render.show());self.draw.assert_not_called();self.assertIsNone(self.lease.active)
    def test_style_refused_after_map_never_draws(self):
        self.verify.side_effect=lambda:False
        self.assertIsNone(self.render.show());self.draw.assert_not_called();self.assertEqual(self.hide.call_count,2)
    def test_selection_changed_during_drawing_hides(self):
        def changed(*args):self.choice=FixtureChoice("counter","box")
        self.draw.side_effect=changed
        self.assertIsNone(self.render.show());self.assertEqual(self.hide.call_count,2)
    def test_stop_during_map_prevents_drawing(self):
        def stop():self.render.clear();return True
        self.map.side_effect=stop
        self.assertIsNone(self.render.show());self.draw.assert_not_called()
    def test_stop_during_verify_never_draws(self):
        def stop():self.render.clear();return True
        self.verify.side_effect=stop
        self.assertIsNone(self.render.show());self.draw.assert_not_called()
    def test_late_old_tick_cannot_hide_or_read_new_generation(self):
        first=self.render.show();second=self.render.show()
        self.assertNotEqual(first,second);count=self.read.call_count;hides=self.hide.call_count
        self.assertFalse(self.render.tick(first));self.assertEqual(self.read.call_count,count)
        self.assertEqual(self.hide.call_count,hides);self.assertTrue(self.render.tick(second))
    def test_slow_callback_refused_without_rearming(self):
        token=self.render.show();self.now+=.401
        self.assertFalse(self.render.tick(token));self.assertFalse(self.lease.current(token))
        self.assertFalse(self.render.tick(token));self.assertEqual(self.hide.call_count,2)
    def test_slow_read_blocks_render(self):
        def slow():
            self.now+=.151
            return self.scope,self.choice,self.target
        self.read.side_effect=slow
        self.assertIsNone(self.render.show());self.prepare.assert_not_called()
    def test_moved_or_hidden_or_wrong_handle_during_tick_hides(self):
        for change in ({"visible":False},{"hwnd":222},{"dpi":144},{"client":Rect(-799,200,800,600)}):
            with self.subTest(change=change):
                self.scope=Scope(123,77,Rect(-800,200,800,600),96,True,True)
                token=self.render.show();self.scope=replace(self.scope,**change)
                self.assertFalse(self.render.tick(token));self.assertIsNone(self.lease.active)
    def test_missing_or_invalid_read_hides(self):
        token=self.render.show();self.read.side_effect=OSError("window no longer available")
        self.assertFalse(self.render.tick(token));self.assertIsNone(self.lease.active)
    def test_verify_style_changed_during_tick_hides(self):
        token=self.render.show();self.verify.side_effect=lambda:False
        self.assertFalse(self.render.tick(token));self.assertEqual(self.hide.call_count,2)
    def test_topmost_required_independently_of_transparency(self):
        api=Win32.__new__(Win32);api.style_verified=Mock(return_value=True)
        api.get_style=Mock(return_value=Win32.REQUIRED)
        self.assertFalse(api.topmost_verified(123))
        api.get_style.return_value|=Win32.WS_EX_TOPMOST
        self.assertTrue(api.topmost_verified(123));api.style_verified.return_value=False
        self.assertFalse(api.topmost_verified(123))
    def test_expired_absolute_deadline_refuses_even_regular_ticks(self):
        token=self.render.show()
        while self.now<8.8:
            self.now+=.2;self.assertTrue(self.render.tick(token))
        self.now=9.1
        self.assertFalse(self.render.tick(token));self.assertIsNone(self.lease.active)
    def test_bad_clock_prevents_show(self):
        self.now=float("nan")
        self.assertIsNone(self.render.show());self.prepare.assert_not_called()

if __name__=="__main__":unittest.main()
