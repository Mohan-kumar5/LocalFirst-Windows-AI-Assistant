"""Board/desktop-independent tests of pure geometry; no real screen or UIA."""
import unittest
from dataclasses import replace
from seyvi_target_geometry import (
    PixelRect, FrameEvidence, Candidate, ExpectedTarget, ElementEvidence,
    map_point, reconcile,
)


class TargetGeometryTests(unittest.TestCase):
    def setUp(self):
        self.frame=FrameEvidence("session",1,"old",10,10.0,"a"*64,"proc-birth","window",
            "monitor-left",144,PixelRect(-1920,-200,1920,1080),
            PixelRect(-1800,-100,1000,800),PixelRect(-1780,-70,800,600),400,300,True)
        self.current=replace(self.frame,frame_id="new",sequence=11,captured_at=10.9)
        self.candidate=Candidate("old","frame-pixel",49,39)
        self.target=ExpectedTarget("save-btn","button","Save")
        self.el=ElementEvidence("new","save-btn","button","Save",PixelRect(-1700,-10,60,60),True)

    def verdict(self,seen=None,current=None,candidate=None,expected=None,elements=None,now=11.0):
        return reconcile(self.frame if seen is None else seen,self.current if current is None else current,
            self.candidate if candidate is None else candidate,self.target if expected is None else expected,
            (self.el,) if elements is None else elements,now)

    def preview(self,result):
        self.assertEqual(result.status,"preview-only")
        self.assertIsNone(result.point);self.assertFalse(result.native_allowed)

    def test_exact_negative_origin_cropped_dpi_fixture(self):
        self.assertEqual(map_point(self.frame,self.candidate),(-1681,9))
        result=self.verdict()
        self.assertEqual(result.status,"fixture-verified")
        self.assertEqual(result.point,(-1681,9));self.assertFalse(result.native_allowed)

    def test_grid_coordinates_explicit_and_half_open(self):
        self.assertEqual(map_point(self.frame,Candidate("old","grid-1000",123,131)),(-1681,9))
        for x,y in [(-1,0),(0,-1),(1000,500),(999,1000),(float("nan"),0),(True,0)]:
            self.assertIsNone(map_point(self.frame,Candidate("old","grid-1000",x,y)))

    def test_corners_and_out_of_range(self):
        self.assertEqual(map_point(self.frame,Candidate("old","frame-pixel",0,0)),(-1779,-69))
        self.assertEqual(map_point(self.frame,Candidate("old","frame-pixel",399,299)),(-981,529))
        for x,y in [(400,0),(399,300),(-1,3),(0,-1),(1.2,2),(False,0),(1,float("inf"))]:
            self.preview(self.verdict(candidate=Candidate("old","frame-pixel",x,y)))

    def test_unknown_space_wrong_frame_and_malformed(self):
        for c in [Candidate("other","frame-pixel",49,39),Candidate("old","screen",49,39),
                  Candidate("old",[],49,39),{},False, Candidate(1,"frame-pixel",49,39)]:
            self.preview(self.verdict(candidate=c))

    def test_invalid_rectangles_and_scope(self):
        for vals in [(0,0,0,1),(0,0,1,-1),(0,0,32769,1),(2**31-1,0,2,1),(True,0,1,1)]:
            with self.assertRaises(ValueError): PixelRect(*vals)
        for f in [replace(self.frame,scope_visible=False),replace(self.frame,dpi=0),
                  replace(self.frame,source_width=801),replace(self.frame,capture=PixelRect(-2000,-70,800,600)),
                  replace(self.frame,visible=PixelRect(-1850,-100,2000,800)),
                  replace(self.frame,content_digest="bad"),replace(self.frame,generation=True)]:
            self.preview(self.verdict(seen=f))

    def test_source_and_process_instance_changes(self):
        for k,v in [("source_id","other"),("generation",2),("window_id","other"),
                    ("process_instance","reused-hwnd"),("monitor_id","other"),("dpi",120),
                    ("content_digest","b"*64)]:
            self.preview(self.verdict(current=replace(self.current,**{k:v})))

    def test_same_size_moved_capture_or_visible_stale(self):
        for f in [replace(self.current,capture=PixelRect(-1779,-70,800,600)),
                  replace(self.current,visible=PixelRect(-1801,-100,1000,800)),
                  replace(self.current,source_width=399),replace(self.current,scope_visible=False)]:
            self.preview(self.verdict(current=f))

    def test_stale_missing_fresh_or_reversed_time(self):
        for f in [replace(self.current,frame_id="old"),replace(self.current,sequence=10),
                  replace(self.current,captured_at=10.0),replace(self.current,captured_at=9.9),replace(self.current,captured_at=11.01),
                  replace(self.current,captured_at=10.4)]:
            self.preview(self.verdict(current=f))
        for now in [12.1,1,float("nan"),float("inf"),True,"11"]:
            self.preview(self.verdict(now=now))

    def test_no_independent_evidence_or_wrong_selection(self):
        for es in [(),[],False, (replace(self.el,frame_id="old"),),
                   (replace(self.el,element_id="wrong"),), (replace(self.el,visible=False),),
                   (replace(self.el,role="link"),), (replace(self.el,name="Save all"),)]:
            self.preview(self.verdict(elements=es))
        self.preview(self.verdict(expected=ExpectedTarget("save-btn","button","SAVE")))
        self.preview(self.verdict(expected=ExpectedTarget("save-btn","button","")))
        self.preview(self.verdict(expected=False))

    def test_ambiguous_duplicate_and_overlap(self):
        for other in [replace(self.el,element_id="second"),replace(self.el,name="Cancel"),
                      replace(self.el,element_id="second",name="Cancel")]:
            self.preview(self.verdict(elements=(self.el,other)))
        invisible=replace(self.el,element_id="other",name="Cancel",visible=False)
        self.assertEqual(self.verdict(elements=(self.el,invisible)).status,"fixture-verified")

    def test_visible_window_not_capture_origin(self):
        self.preview(self.verdict(elements=(replace(self.el,rect=PixelRect(-1800,-90,60,60)),)))
        self.preview(self.verdict(elements=(replace(self.el,rect=PixelRect(-1680,10,60,60)),)))

    def test_non_english_labels_exact(self):
        expected=ExpectedTarget("save-btn","button","சேமி")
        element=replace(self.el,name="சேமி")
        self.assertEqual(self.verdict(expected=expected,elements=(element,)).status,"fixture-verified")
        self.preview(self.verdict(expected=expected,elements=(replace(element,name="Save"),)))

    def test_odd_size_portrait_scaling_and_boundary_corpus(self):
        for cw,ch,sw,sh in [(1,1,1,1),(777,1231,363,551),(1001,801,997,799),(1920,1080,960,540)]:
            for dpi in (96,120,144):
                rect=PixelRect(-2000,-300,cw,ch)
                frame=replace(self.frame,monitor=rect,visible=rect,capture=rect,
                    source_width=sw,source_height=sh,dpi=dpi)
                for x in sorted(set([0,sw//2,sw-1])):
                    for y in sorted(set([0,sh//2,sh-1])):
                        p=map_point(frame,Candidate("old","frame-pixel",x,y))
                        self.assertIsNotNone(p);self.assertTrue(rect.contains(*p))
                        self.assertEqual(p,(rect.x+int((x+.5)*cw/sw),rect.y+int((y+.5)*ch/sh)))
                self.assertIsNone(map_point(frame,Candidate("old","frame-pixel",sw,sh-1)))

    def test_no_native_permission_for_any_verdict(self):
        for expected in [self.target,ExpectedTarget("none","button","No target")]:
            self.assertFalse(self.verdict(expected=expected).native_allowed)


if __name__=="__main__":
    unittest.main()
