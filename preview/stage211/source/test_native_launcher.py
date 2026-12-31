"""Cross-platform bounded geometry and launch-target tests; no actual desktop UI."""
import unittest
from unittest.mock import Mock,patch
import webbrowser
from seyvi_native_launcher import APP_URL,IDLE_W,OPEN_W,HEIGHT,WorkArea,place,open_chat,Launcher

class NativeLauncherTests(unittest.TestCase):
    def test_default_placement(self):
        self.assertEqual(place(WorkArea(0,0,1920,1080),IDLE_W,HEIGHT),(1856,16))
    def test_expanded_clamps(self):
        self.assertEqual(place(WorkArea(0,0,1920,1080),OPEN_W,HEIGHT,1856,16),(1772,16))
    def test_drag_clamps(self):
        self.assertEqual(place(WorkArea(0,0,800,600),OPEN_W,HEIGHT,-20,800),(0,552))
    def test_offset_area(self):
        self.assertEqual(place(WorkArea(-800,0,0,600),IDLE_W,HEIGHT,-1000,0),(-800,0))
    def test_tiny_area(self):
        self.assertEqual(place(WorkArea(10,20,30,40),OPEN_W,HEIGHT),(10,20))
    def test_invalid_bounds(self):
        with self.assertRaises(ValueError):WorkArea(0,0,0,100)
        with self.assertRaises(ValueError):place(WorkArea(0,0,100,100),0,1)
    def test_only_existing_local_url(self):
        calls=[]
        self.assertTrue(open_chat(lambda url,**kwargs:calls.append((url,kwargs)) or True))
        self.assertEqual(calls,[(APP_URL,{"new":1,"autoraise":True})])
        self.assertEqual(APP_URL,"http://127.0.0.1:8765/")
    def test_no_launch_result_not_hidden(self):
        self.assertFalse(open_chat(lambda *a,**k:False))
    def test_launch_error_is_visible_retry(self):
        fail=Mock(side_effect=webbrowser.Error("test"))
        self.assertFalse(open_chat(fail))
        obj=Launcher.__new__(Launcher);obj.open_button=Mock()
        with patch("seyvi_native_launcher.open_chat",return_value=False):
            obj.open()
        obj.open_button.configure.assert_called_once_with(text="Retry")
    def test_idle_expansion_collapse_does_not_launch_browser(self):
        obj=Launcher.__new__(Launcher);obj.expanded=False;obj.render=Mock()
        with patch("seyvi_native_launcher.open_chat") as opener:
            obj.toggle();self.assertTrue(obj.expanded);obj.toggle();self.assertFalse(obj.expanded)
            opener.assert_not_called()
        self.assertEqual(obj.render.call_count,2)
    def test_close_only_destroys_own_window(self):
        obj=Launcher.__new__(Launcher);obj.root=Mock()
        with patch("seyvi_native_launcher.open_chat") as opener:
            obj.close();obj.root.destroy.assert_called_once_with();opener.assert_not_called()
if __name__=="__main__":unittest.main()
