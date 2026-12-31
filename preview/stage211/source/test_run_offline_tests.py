import errno
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from unittest.mock import patch
import urllib.request

from run_offline_tests import exact_loopback_host, scoped_bypass, CountResult
from hover_test_capabilities import create_hardlink, windows_access_denied

class RelayFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append(self.path)
        data=self.server.message
        self.send_response(200);self.send_header("Content-Length",str(len(data)));self.end_headers()
        self.wfile.write(data)
    def log_message(self,*args):pass

class RunnerTests(unittest.TestCase):
    def test_exact_literal_and_no_suffix_or_credentials(self):
        for host in ("127.0.0.1","127.0.0.1:8765","localhost","LOCALHOST:1","::1","[::1]:8765"):
            self.assertTrue(exact_loopback_host(host),host)
        for host in ("127.0.0.2","127.0.0.1.evil.invalid","evil.localhost","localhost.invalid",
                     "evil@localhost","localhost@evil.invalid","localhost:abc","localhost/path","localhost?x"," localhost","[::2]:80"):
            self.assertFalse(exact_loopback_host(host),host)
        calls=[]
        bypass=scoped_bypass(lambda h:(calls.append(h),h=="external-approved.invalid")[1])
        self.assertTrue(bypass("localhost:8765"));self.assertEqual(calls,[])
        self.assertFalse(bypass("outside.invalid"));self.assertTrue(bypass("external-approved.invalid"))
        self.assertEqual(calls,["outside.invalid","external-approved.invalid"])

    def test_actual_loopback_and_external_still_proxied(self):
        target=ThreadingHTTPServer(("127.0.0.1",0),RelayFixture)
        proxy=ThreadingHTTPServer(("127.0.0.1",0),RelayFixture)
        for server,body in ((target,b"direct"),(proxy,b"proxy")):
            server.message=body;server.seen=[]
            threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            # Synthetic proxy URL points only to this local fixture, so no
            # DNS lookup or external request is made.
            ambient={"http_proxy":f"http://127.0.0.1:{proxy.server_port}",
                     "https_proxy":f"http://127.0.0.1:{proxy.server_port}"}
            with patch.dict(os.environ,ambient,clear=True),patch("urllib.request.proxy_bypass",scoped_bypass(lambda h:False)):
                opener=urllib.request.build_opener()
                local=f"http://127.0.0.1:{target.server_port}/health"
                with opener.open(local,timeout=2) as r:self.assertEqual(r.read(),b"direct")
                for nonlocal_url in ("http://outside.invalid/check","http://evil.localhost/check","http://127.0.0.1.evil.invalid/check"):
                    with opener.open(nonlocal_url,timeout=2) as r:self.assertEqual(r.read(),b"proxy")
                self.assertEqual(target.seen,["/health"])
                self.assertEqual(proxy.seen,["http://outside.invalid/check","http://evil.localhost/check","http://127.0.0.1.evil.invalid/check"])
                self.assertEqual(os.environ["http_proxy"],ambient["http_proxy"])
                self.assertNotIn("NO_PROXY",os.environ)
        finally:
            for server in (target,proxy):server.shutdown();server.server_close()

    def test_count_methods_separate_subtest_failures_skips_and_class_error(self):
        class Example(unittest.TestCase):
            def test_pass(self):pass
            def test_skip(self):self.skipTest("capability")
            def test_partial(self):
                with self.subTest(x=1):self.skipTest("partial")
                with self.subTest(x=2):self.assertTrue(True)
            def test_failure(self):
                for x in (1,2):
                    with self.subTest(x=x):self.assertEqual(x,0)
            def test_error(self):raise RuntimeError("synthetic")
        class SetupError(unittest.TestCase):
            @classmethod
            def setUpClass(cls):raise RuntimeError("setup")
            def test_not_started(self):pass
        suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(Example),unittest.defaultTestLoader.loadTestsFromTestCase(SetupError)])
        n=suite.countTestCases()
        r=unittest.TextTestRunner(stream=io.StringIO(),resultclass=CountResult).run(suite).report(n)
        self.assertEqual((r["discovered"],r["started"],r["passed"],r["skipped"],r["partial_skip"],r["failed"],r["errors"],r["unstarted"]),(6,5,1,1,1,1,1,1))
        self.assertEqual((r["failure_records"],r["error_records"],r["skip_records"]),(2,2,2))
        self.assertFalse(r["ok"])

class HardlinkFixtureTests(unittest.TestCase):
    def test_windows_permission_only_classification(self):
        error=PermissionError(errno.EACCES,"synthetic")
        error.winerror=5
        self.assertTrue(windows_access_denied(error,"nt"))
        self.assertFalse(windows_access_denied(error,"posix"))
        error.winerror=32
        self.assertFalse(windows_access_denied(error,"nt"))
        self.assertFalse(windows_access_denied(OSError(errno.EIO,"synthetic"),"nt"))

    def test_skip_does_not_hide_unexpected_failure_or_mutated_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/"src";dst=Path(folder)/"dst";src.write_text("synthetic",encoding="utf-8")
            denied=PermissionError(errno.EACCES,"fixture")
            with patch("hover_test_capabilities.os.link",side_effect=denied),patch("hover_test_capabilities.windows_access_denied",return_value=True):
                with self.assertRaisesRegex(unittest.SkipTest,"not exercised"):create_hardlink(self,src,dst)
            with patch("hover_test_capabilities.os.link",side_effect=OSError(errno.EIO,"fixture")):
                with self.assertRaises(OSError):create_hardlink(self,src,dst)
            def mutates(a,b):dst.write_text("unexpected",encoding="utf-8");raise denied
            with patch("hover_test_capabilities.os.link",side_effect=mutates),patch("hover_test_capabilities.windows_access_denied",return_value=True):
                with self.assertRaises(PermissionError):create_hardlink(self,src,dst)

if __name__=="__main__":unittest.main()
