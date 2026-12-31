"""Tests of production WGC adapter boundary; no actual Windows capture in cloud."""
import io,json,unittest
from unittest.mock import Mock,patch
from seyvi_native_capture import *

class Source:
    def __init__(self,**kw):self.kw=kw;self.events={};self.control=Mock();self.control.is_finished.return_value=False
    def event(self,f):self.events[f.__name__]=f;return f
    def start_free_threaded(self):return self.control

class NativeCaptureTests(unittest.TestCase):
    def setUp(self):
        self.target=WindowIdentity(123,5,6,"Safe fixture","class")
        self.current=self.target;self.native=None;self.time=100
        def factory(**kw):self.native=Source(**kw);return self.native
        self.adapter=NativeCapture(lambda hwnd:self.current,factory,lambda frame:(b"png",b"jpeg",640,360),clock=lambda:self.time)
    def test_concrete_wgc_exact_hwnd_and_latest_only(self):
        self.adapter.start(self.target)
        self.assertEqual(self.native.kw,{"cursor_capture":False,"draw_border":True,"secondary_window":False,"minimum_update_interval":100,"dirty_region":False,"monitor_index":None,"window_name":None,"window_hwnd":123})
        ctrl=Mock()
        for _ in range(3):self.native.events["on_frame_arrived"](object(),ctrl)
        g,f=self.adapter.latest()
        self.assertEqual(f.sequence,3);self.assertEqual(f.jpeg,b"jpeg")
        self.time+=4;self.assertIsNone(self.adapter.latest())
    def test_slow_encode_does_not_refresh_arrival_age(self):
        self.adapter.start(self.target);ctrl=Mock()
        def slow(frame):self.time+=4;return b"png",b"jpeg",640,360
        self.adapter.encode=slow
        self.native.events["on_frame_arrived"](None,ctrl)
        self.assertEqual(self.adapter.frame.timestamp,100);self.assertIsNone(self.adapter.latest())
    def test_out_of_order_encoding_cannot_replace_newest(self):
        self.adapter.start(self.target);ctrl=Mock();entered=threading.Event();release=threading.Event()
        def encode(frame):
            if frame=="old":entered.set();release.wait(2)
            return b"png",frame.encode(),640,360
        self.adapter.encode=encode
        t=threading.Thread(target=self.native.events["on_frame_arrived"],args=("old",ctrl));t.start()
        try:
            self.assertTrue(entered.wait(1));self.time+=.1
            self.native.events["on_frame_arrived"]("new",ctrl)
            self.assertEqual(self.adapter.latest()[1].jpeg,b"new")
        finally:release.set();t.join(2)
        self.assertEqual(self.adapter.latest()[1].sequence,2);self.assertEqual(self.adapter.latest()[1].jpeg,b"new")
    def test_scope_changes_during_encode_does_not_publish(self):
        self.adapter.start(self.target);ctrl=Mock()
        def encode(frame):self.current=None;return b"png",b"jpeg",640,360
        self.adapter.encode=encode;self.native.events["on_frame_arrived"](None,ctrl)
        self.assertFalse(self.adapter.active);self.assertIsNone(self.adapter.latest());ctrl.stop.assert_called_once()
    def test_stop_drops_frames_and_refuses_overlapping_session(self):
        self.adapter.start(self.target);control=Mock()
        self.native.events["on_frame_arrived"](object(),control)
        self.adapter.stop();self.assertIsNone(self.adapter.latest())
        self.native.control.stop.assert_called_once()
        self.native.events["on_frame_arrived"](object(),control)
        control.stop.assert_called_once()
        with self.assertRaises(CaptureError):self.adapter.start(self.target)
        self.native.control.is_finished.return_value=True
        self.assertTrue(self.adapter.reap())
        self.adapter.start(self.target)
    def test_window_identity_changed_before_or_during_capture(self):
        self.current=WindowIdentity(123,5,7,"Safe fixture","class")
        with self.assertRaises(CaptureError):self.adapter.start(self.target)
        self.current=self.target;self.adapter.start(self.target);ctrl=Mock()
        self.current=WindowIdentity(123,5,6,"new title","class")
        self.native.events["on_frame_arrived"](object(),ctrl)
        ctrl.stop.assert_called_once();self.assertFalse(self.adapter.active);self.assertIsNone(self.adapter.latest())
    def test_scope_check_without_frames_and_native_closed(self):
        self.adapter.start(self.target);self.current=None
        self.assertIsNone(self.adapter.latest())
        for _ in range(100):
            if not self.adapter.stopping:break
            time.sleep(.001)
        self.native.control.stop.assert_called_once()
        self.native.control.is_finished.return_value=True;self.adapter.reap();self.current=self.target
        self.adapter.start(self.target);self.native.events["on_closed"]()
        self.assertFalse(self.adapter.active);self.assertIsNone(self.adapter.latest())
    def test_stop_during_slow_native_thread_clears_preview_immediately(self):
        self.adapter.start(self.target);self.native.events["on_frame_arrived"](None,Mock())
        event=threading.Event();entered=threading.Event()
        def slow():entered.set();event.wait(1)
        self.native.control.stop.side_effect=slow
        self.adapter.stop(defer=True)
        try:
            self.assertTrue(entered.wait(1));self.assertIsNone(self.adapter.latest());self.assertFalse(self.adapter.reap())
        finally:event.set()
        for _ in range(100):
            if not self.adapter.stopping:break
            time.sleep(.001)
        self.native.control.is_finished.return_value=True;self.assertTrue(self.adapter.reap())
    def test_encoder_failure_does_not_leak_old_preview(self):
        self.adapter.start(self.target);ctrl=Mock()
        self.native.events["on_frame_arrived"](None,ctrl)
        self.adapter.encode=Mock(side_effect=ValueError())
        self.native.events["on_frame_arrived"](None,ctrl)
        self.assertFalse(self.adapter.active);self.assertIsNone(self.adapter.latest())
    def test_local_vision_request_fixed_scope(self):
        calls=[]
        class Resp(io.BytesIO):
            def __enter__(self):return self
            def __exit__(self,*_):self.close()
        opener=Mock()
        def open_(request,timeout):
            calls.append((request,timeout))
            if isinstance(request,str):return Resp(b'<meta name="localfirst-token" content="synthetic_token_123456789">')
            return Resp(json.dumps({"ok":True,"route":"local vision only","text":"blue"}).encode())
        opener.open=open_
        with patch("seyvi_native_capture.build_opener",return_value=opener):
            self.assertEqual(ask_local(b"fakejpeg","what?"),"blue")
        req,timeout=calls[1]
        self.assertEqual(req.full_url,APP+"/api/vision");self.assertEqual(timeout,40)
        self.assertEqual(set(json.loads(req.data)),{"frame","prompt","allow_local"})
        self.assertEqual(json.loads(req.data)["prompt"],"what?")
        self.assertTrue(json.loads(req.data)["allow_local"])
    def test_real_loopback_vision_endpoint_and_emergency_stop(self):
        import tempfile
        from pathlib import Path
        from localfirst_core import LocalFirst
        from localfirst_server import LocalServer
        from test_core import FakeModels
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"demo").mkdir()
            model=FakeModels();app=LocalFirst(root,model)
            with LocalServer(0,app) as server:
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                try:
                    with patch("seyvi_native_capture.APP",server.origin):
                        self.assertEqual(ask_local(b"synthetic-jpeg","describe"),"frame described")
                        self.assertEqual(model.calls,[("vision","describe")])
                        app.stop()
                        self.assertIn("consent required",ask_local(b"synthetic-jpeg","describe"))
                        self.assertEqual(len(model.calls),1)
                finally:server.shutdown();t.join(2)
    def test_no_automatic_capture_nonwindows(self):
        with patch("seyvi_native_capture.sys.platform","linux"):
            self.assertEqual(main(),2)
            with self.assertRaises(CaptureError):WinWindows()
class LiveAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.now=100.;self.watch=LiveAnalysis(clock=lambda:self.now)
    def frame(self,seq,content=b"jpeg",gen=1,age=0):
        return gen,PreviewFrame(b"png",content,seq,self.now-age,640,360)
    def test_opt_in_no_duplicate_no_overlap_latest_only(self):
        self.assertIsNone(self.watch.next(self.frame(1)))
        self.watch.start(1,"Describe changes")
        ticket,f,prompt=self.watch.next(self.frame(1))
        self.assertEqual(prompt,"Describe changes");self.assertEqual(f.sequence,1)
        self.now+=10
        self.assertIsNone(self.watch.next(self.frame(2,b"changed")))
        self.assertTrue(self.watch.finish(ticket,1))
        self.assertIsNone(self.watch.next(self.frame(3))) # same contents
        ticket,f,_=self.watch.next(self.frame(4,b"changed again"))
        self.assertEqual(f.sequence,4);self.assertTrue(self.watch.finish(ticket,1))
        self.assertIsNone(self.watch.next(self.frame(5,b"new")))
        self.now+=3
        self.assertIsNotNone(self.watch.next(self.frame(6,b"latest")))
    def test_stop_discard_and_block_restart_while_inflight(self):
        self.watch.start(1,"watch")
        ticket,_,_=self.watch.next(self.frame(1));self.watch.stop()
        self.assertIsNone(self.watch.next(self.frame(2,b"new")))
        with self.assertRaises(CaptureError):self.watch.start(1,"again")
        self.assertFalse(self.watch.finish(ticket,1))
        self.watch.start(2,"watch second");self.assertIsNotNone(self.watch.next(self.frame(3,gen=2)))
    def test_expired_frame_generation_and_prompt_checks(self):
        with self.assertRaises(CaptureError):self.watch.start(1,"")
        self.watch.start(1,"watch")
        self.assertIsNone(self.watch.next(self.frame(1,age=4)))
        self.assertIsNone(self.watch.next(self.frame(2,gen=2)))
        self.assertFalse(self.watch.enabled)
    def test_real_loopback_continuous_changed_frames_and_stop(self):
        import tempfile
        from pathlib import Path
        from localfirst_core import LocalFirst
        from localfirst_server import LocalServer
        from test_core import FakeModels
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"demo").mkdir()
            model=FakeModels();app=LocalFirst(root,model)
            with LocalServer(0,app) as server:
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                try:
                    with patch("seyvi_native_capture.APP",server.origin):
                        self.watch.start(1,"Watch selected screen")
                        for seq,jpeg in [(1,b"one"),(2,b"one"),(3,b"two"),(4,b"three")]:
                            self.now+=4
                            job=self.watch.next(self.frame(seq,jpeg))
                            if seq==2:
                                self.assertIsNone(job);continue
                            ticket,frame,prompt=job
                            self.assertEqual(ask_local(frame.jpeg,prompt,require_ok=True),"frame described")
                            self.assertTrue(self.watch.finish(ticket,1))
                        self.assertEqual(len(model.calls),3)
                        self.watch.stop()
                        self.assertIsNone(self.watch.next(self.frame(5,b"four")))
                        with self.assertRaises(CaptureError):ask_local(b"four","watch",should_continue=lambda:False)
                        self.assertEqual(len(model.calls),3)
                        app.stop()
                        with self.assertRaises(CaptureError):ask_local(b"five","watch",require_ok=True)
                        self.assertEqual(len(model.calls),3)
                finally:server.shutdown();t.join(2)
if __name__=="__main__":unittest.main()
