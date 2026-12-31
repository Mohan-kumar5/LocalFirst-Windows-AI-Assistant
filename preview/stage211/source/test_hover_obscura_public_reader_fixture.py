"""Actual owned synthetic stdio child, no browser or provider."""
import threading,time,unittest
from unittest.mock import patch
from hover_obscura_public_reader_fixture import test_fixture,approved_url,FixtureRefusal,verify_result
URL="https://example.com/docs"

class PublicReaderFixtureTests(unittest.TestCase):
    def test_disabled_default_no_launch(self):
        with patch("hover_obscura_public_reader_fixture.subprocess.Popen") as launch:
            with self.assertRaises(FixtureRefusal):test_fixture(URL)
            launch.assert_not_called()
    def test_actual_child_success(self):
        result=test_fixture(URL,fixture_only=True)
        self.assertTrue(result["child_reaped"] and result["untrusted_content"] and result["fixture_only"])
        self.assertFalse(result["live_browser"] or result["network_isolation_verified"])
        self.assertEqual(result["url"],URL)
    def test_url_scope_before_launch(self):
        bad=["http://example.com/docs","https://example.com:443/docs","https://user@example.com/docs","https://example.com.evil.test/","https://EXAMPLE.com/docs","https://127.0.0.1/docs","https://example.com/../private","https://example.com/%2e%2e/private","https://example.com//other","https://example.com/docs?secret=x","https://example.com/docs#x","https://example.com\\@evil.test/","https://example.com/\n","https://example.com."]
        with patch("hover_obscura_public_reader_fixture.subprocess.Popen") as launch:
            for url in bad:
                with self.subTest(url=url),self.assertRaises(FixtureRefusal):test_fixture(url,fixture_only=True)
            launch.assert_not_called()
    def test_fixed_child_wrong_result_refuses_and_reaps(self):
        for mode in ("wrong-id","redirect","same-host-redirect","oversize","extra","malformed","duplicate","duplicate-frame","exit"):
            with self.subTest(mode=mode),self.assertRaises(FixtureRefusal) as err:
                test_fixture(URL,fixture_only=True,mode=mode)
            self.assertTrue(err.exception.child_reaped)
    def test_deadline_reaps(self):
        with self.assertRaises(FixtureRefusal) as err:test_fixture(URL,fixture_only=True,mode="slow",timeout=.1)
        self.assertTrue(err.exception.child_reaped)
    def test_cancel_before_and_during_owned_child(self):
        stop=threading.Event();stop.set()
        with patch("hover_obscura_public_reader_fixture.subprocess.Popen") as launch:
            with self.assertRaises(FixtureRefusal):test_fixture(URL,fixture_only=True,stop=stop)
            launch.assert_not_called()
        stop.clear();timer=threading.Timer(.15,stop.set);timer.start()
        try:
            with self.assertRaises(FixtureRefusal) as err:test_fixture(URL,fixture_only=True,stop=stop,mode="slow")
            self.assertTrue(err.exception.child_reaped)
        finally:timer.cancel()
    def test_no_untrusted_dispatch(self):
        with patch("hover_obscura_public_reader_fixture.subprocess.Popen") as launch:
            with self.assertRaises(FixtureRefusal):test_fixture(URL,fixture_only=True,mode="call arbitrary")
            launch.assert_not_called()
if __name__=="__main__":unittest.main()
