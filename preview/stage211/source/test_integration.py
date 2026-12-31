"""Additional isolation, routing and first-launch regression tests."""
import tempfile
import unittest
from pathlib import Path
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels, ModelError
from localfirst_workspace import Registry
from setup_demo import ensure_demo
from test_core import FakeModels

class IntegrationTests(unittest.TestCase):
    def test_gateway_rejects_wrong_scope(self):
        calls=[]
        m=LoopbackModels(key="dummy")
        def wrong(url,body=None,key=None,timeout=None):
            calls.append(url)
            return {"data":[{"id":"maus-free"},{"id":"other"}]}
        m._http=wrong
        with self.assertRaises(ModelError):m.complete("synthetic","gateway",allow_remote=True)
        self.assertEqual(calls,["http://127.0.0.1:20128/v1/models"])

    def test_gateway_limit_has_no_fallback(self):
        m=LoopbackModels(key="dummy");calls=[]
        def fail(url,body=None,key=None,timeout=None):
            calls.append(url)
            if body is None:return {"data":[{"id":"maus-free"}]}
            raise ModelError("Provider rate limit")
        m._http=fail
        with self.assertRaises(ModelError):m.complete("synthetic","gateway",allow_remote=True)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(":20128/v1/" in u for u in calls))

    def test_auto_consent_and_local_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/"demo").mkdir()
            m=FakeModels();a=LocalFirst(root,m)
            self.assertEqual(a.chat("demo","calculate 8*9","auto",True)["text"],"72")
            self.assertEqual(m.calls,[])
            self.assertTrue(a.chat("demo","Compare two synthetic options","auto",False)["ok"])
            self.assertEqual(m.calls[-1][1],"local")
            self.assertTrue(a.chat("demo","Compare two synthetic options","auto",True)["ok"])
            self.assertEqual(m.calls[-1],("Compare two synthetic options","gateway",{"allow_remote":True}))

    def test_cache_invalidation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/"alpha";p.mkdir();f=p/"demo.txt"
            f.write_text("initial apples",encoding="utf-8")
            r=Registry(root);w=r.get("alpha")
            self.assertTrue(w.search("apples"))
            f.write_text("replacement bananas and cherries",encoding="utf-8")
            self.assertFalse(w.search("apples"))
            self.assertTrue(w.search("bananas"))
            f.unlink()
            self.assertFalse(w.search("bananas"))

    def test_demo_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            app=Path(td);root=app/"workspaces"
            (app/"sample_project.md").write_text("public sample",encoding="utf-8")
            ensure_demo(app,root);f=root/"demo"/"demo.md"
            self.assertEqual(f.read_text(),"public sample")
            f.write_text("user changes")
            ensure_demo(app,root);self.assertEqual(f.read_text(),"user changes")

if __name__=="__main__":unittest.main()