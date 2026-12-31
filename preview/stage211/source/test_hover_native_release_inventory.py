"""Pinned release inventory + actual authenticated HTTP, no native launch.

Existing file identity/link guards are exercised in temporary synthetic roots.
The full extracted source-only package is verified with its exact manifest.
"""
import hashlib,http.client,io,json,os,shutil,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from hover_native_launch import (_inventory,LaunchError,MAX_FILES,MAX_FILE,MAX_TOTAL,
    MAX_RELEASE_FILES,MAX_RELEASE_MANIFEST,COMPOSER_SHA256,NativeComposerLauncher)
from hover_native_composer import readiness_frame
from hover_calculator_bridge import CalculatorBridge,PINNED
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
import test_hover_native_launch as native_tests
import test_hover_calculator_bridge as calc_tests

def digest(b):return hashlib.sha256(b).hexdigest()

class ReleaseInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.source=self.root/"source";self.source.mkdir()
        for name in ("hover_native_composer.py",*PINNED):
            shutil.copyfile(Path(__file__).with_name(name),self.source/name)
        # More than the documented legacy cap, exact known synthetic files.
        for i in range(MAX_FILES+1):
            (self.source/f"fixture_native_{i:03d}.py").write_bytes(b"# synthetic source only\n")
        self.asset=self.source/"fixture-ui.json";self.asset.write_bytes(b"{}")
        self.manifest=self.root/"source-manifest.json"
        self.expected={p.name:digest(p.read_bytes()) for p in self.source.iterdir()}
        self.pin=self.write_manifest(self.expected)
    def write_manifest(self,data):
        raw=(json.dumps(data,sort_keys=True,indent=2)+"\n").encode()
        self.manifest.write_bytes(raw);return digest(raw)
    def refuse(self,pin=None):
        with self.assertRaises((LaunchError,OSError)):
            _inventory(self.source,self.pin if pin is None else pin)
    def test_exact_release_beyond_legacy_cap_never_raises_unmanifested_cap(self):
        with self.assertRaisesRegex(LaunchError,"inventory exceeds limit"):_inventory(self.source)
        out=_inventory(self.source,self.pin)
        self.assertEqual(len(out[1]),len(self.expected))
        self.assertGreater(sum(n.endswith(".py") for n,_,_ in out[1]),MAX_FILES)
        self.assertEqual({n:d for n,_,d in out[1]},self.expected)
        self.assertEqual(out[2][2],self.pin)
        (self.source/"workspaces").mkdir();(self.source/"workspaces"/"json.py").write_bytes(b"# ignored; no traversal")
        (self.source/"__pycache__").mkdir()
        self.assertEqual(_inventory(self.source,self.pin),out)
        # An extra regular file with runtime directory name is not accepted.
        shutil.rmtree(self.source/"__pycache__");(self.source/"__pycache__").write_bytes(b"x")
        self.refuse()
    def test_missing_extra_wrong_digest_shadowing_and_wrong_pin(self):
        p=self.source/"fixture_native_000.py";raw=p.read_bytes()
        p.unlink();self.refuse();p.write_bytes(raw)
        for name in ("extra.py","unknown.txt","json.py","unexpected.pyd"):
            x=self.source/name;x.write_bytes(b"unknown")
            self.refuse();x.unlink()
        # Exact asset bytes are also covered, not just Python files.
        self.asset.write_bytes(b"changed");self.refuse();self.asset.write_bytes(b"{}")
        p.write_bytes(b"source changed");self.refuse();p.write_bytes(raw)
        self.refuse("0"*64);self.refuse("A"*64);self.refuse("../source-manifest.json")
        self.assertEqual(len(_inventory(self.source,self.pin)[1]),len(self.expected))
    def test_malformed_manifest_with_its_own_matching_pin_refused(self):
        old=self.manifest.read_bytes()
        cases=[
            {**self.expected,"../outside.py":"a"*64},
            {**self.expected,"CON.py":"a"*64},
            {**self.expected,"FIXTURE_NATIVE_000.PY":"a"*64},
            {**self.expected,"hover_native_composer.py":"a"*64},
            {**self.expected,"extra.py":{"digest":"a"*64}},
            {**self.expected,"workspaces":"a"*64},
            {f"fixture_{i}.py":"a"*64 for i in range(MAX_RELEASE_FILES+1)},
        ]
        for data in cases:
            self.refuse(self.write_manifest(data))
        for body in (b'{"duplicate":"a","duplicate":"b"}',b'["not a map"]',b'\xff',b'x'*(MAX_RELEASE_MANIFEST+1)):
            self.manifest.write_bytes(body);self.refuse(digest(body))
        self.manifest.write_bytes(old);self.assertEqual(len(_inventory(self.source,self.pin)[1]),len(self.expected))
    def test_exact_hash_does_not_override_file_and_aggregate_size_caps(self):
        path=self.source/"too-large.txt";path.write_bytes(b"x"*(MAX_FILE+1))
        self.refuse(self.write_manifest({**self.expected,path.name:digest(path.read_bytes())}))
        path.unlink();extra={}
        for i in range(MAX_TOTAL//MAX_FILE+1):
            p=self.source/f"bounded_{i}.txt";data=b"x"*MAX_FILE
            p.write_bytes(data);extra[p.name]=digest(data)
        self.refuse(self.write_manifest({**self.expected,**extra}))
    def test_manifest_and_module_hardlinks_refused(self):
        if not hasattr(os,"link"):self.skipTest("Hardlinks unavailable on this platform.")
        link=self.root/"manifest-linked"
        try:os.link(self.manifest,link)
        except OSError as exc:
            # No safety claim for unsupported link creation; preserve actual
            # failures unrelated to known filesystem/permission restrictions.
            if exc.errno in (1,13,18,38,95) or getattr(exc,"winerror",None) in (5,50,1314):
                self.skipTest("Hardlink fixture unavailable on test filesystem.")
            raise
        self.refuse();link.unlink()
        link=self.root/"source-linked";file=self.source/"fixture_native_000.py"
        os.link(file,link);self.refuse();link.unlink()
        self.assertEqual(len(_inventory(self.source,self.pin)[1]),len(self.expected))
    def test_manifest_and_runtime_directory_symlinks_refused(self):
        raw=self.manifest.read_bytes();outside=self.root/"copied-manifest";outside.write_bytes(raw)
        self.manifest.unlink()
        try:self.manifest.symlink_to(outside)
        except (OSError,NotImplementedError) as exc:
            if isinstance(exc,NotImplementedError) or exc.errno in (1,13,38,95) or getattr(exc,"winerror",None) in (5,50,1314):
                self.skipTest("Symlink fixture unavailable on test filesystem.")
            raise
        self.refuse();self.manifest.unlink();self.manifest.write_bytes(raw)
        outside_dir=self.root/"outside-dir";outside_dir.mkdir()
        (self.source/"workspaces").symlink_to(outside_dir,target_is_directory=True);self.refuse()
    def test_server_refuses_ambiguous_pin_factory_and_account_review(self):
        workspace=self.root/"workspace";workspace.mkdir()
        app=LocalFirst(workspace,models=FakeModels())
        for kw in ({"native_manifest_sha256":"invalid"},
                   {"native_manifest_sha256":self.pin,"native_factory":lambda *a:None},
                   {"native_manifest_sha256":self.pin,"calculator_factory":lambda *a:None},
                   {"native_manifest_sha256":self.pin,"account_ui_hub":object()}):
            with self.assertRaises(ValueError):LocalServer(0,app,**kw)
    def test_release_pin_is_rechecked_after_read_and_before_launch(self):
        old=self.manifest.read_bytes()
        # Modify a previously visited exact source file after a later read.
        import hover_native_launch as module
        read=module._file
        changed=self.source/"fixture_native_000.py"
        def mutate(path):
            row=read(path)
            if path.name=="hover_native_composer.py":changed.write_bytes(b"changed after checked")
            return row
        with patch.object(module,"_file",side_effect=mutate):self.refuse()
        changed.write_bytes(b"# synthetic source only\n")
        # A verified manager must refuse an otherwise valid old nonce after
        # the pinned manifest is replaced, even if source bytes are unchanged.
        exe=self.root/"python.exe";exe.write_bytes(b"not executable")
        workspace=self.root/"workspace";workspace.mkdir()
        app=LocalFirst(workspace,models=FakeModels())
        calls=[]
        manager=NativeComposerLauncher(self.source,18766,app,platform="win32",
           executable=exe,popen=lambda *a,**kw:calls.append(a),tk_present=lambda:True,
           environ={"SystemRoot":"C:\\Windows"},manifest_sha256=self.pin)
        state=manager.status();self.assertEqual(state["state"],"ready")
        self.manifest.write_bytes(old+b" ")
        self.assertFalse(manager.launch({"nonce":state["nonce"],"confirm":True})["ok"])
        self.assertEqual(calls,[]);manager.shutdown()

class ActualReleaseHTTPTests(unittest.TestCase):
    def test_full_extracted_release_dispatches_only_owned_dummy_processes(self):
        source=Path(__file__).resolve().parent
        manifest=source.parent/"source-manifest.json"
        if not manifest.is_file():self.skipTest("Exact adjacent source-only release manifest unavailable in source checkout.")
        raw=manifest.read_bytes();pin=digest(raw)
        expected=json.loads(raw)
        self.assertGreater(sum(n.endswith(".py") for n in expected),MAX_FILES)
        with self.assertRaisesRegex(LaunchError,"inventory exceeds limit"):_inventory(source)
        rows=_inventory(source,pin)
        self.assertEqual(len(rows[1]),len(expected))
        self.assertEqual({n:d for n,_,d in rows[1]},expected)
        self.assertEqual(rows[2][2],pin)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();exe=root/"python.exe";exe.write_bytes(b"never an executable")
            workspace=root/"workspace";workspace.mkdir();(workspace/"demo").mkdir()
            models=native_tests.LocalReady();app=LocalFirst(workspace,models=models)
            calls=[];children=[]
            def spawn(args,**kw):
                self.assertFalse(kw["shell"]);self.assertEqual(str(exe),args[0])
                # No subprocess: return existing bounded owned fixture handles.
                if "hover_native_composer.py" in Path(args[7]).name:
                    child=native_tests.Child(stdout=io.BytesIO(readiness_frame(args[-1])))
                else:child=calc_tests.Child()
                calls.append((args,kw));children.append(child);return child
            def composer_factory(project,port,assistant,**kw):
                self.assertEqual(project,source);self.assertEqual(kw,{"manifest_sha256":pin})
                return NativeComposerLauncher(project,port,assistant,platform="win32",executable=exe,popen=spawn,
                    tk_present=lambda:True,environ={"SystemRoot":"C:\\Windows"},allowed_ports=(port,),**kw)
            def calculator_factory(project,port,assistant,**kw):
                self.assertEqual(project,source);self.assertEqual(kw,{"manifest_sha256":pin})
                return CalculatorBridge(project,port,assistant,platform="win32",executable=exe,popen=spawn,
                    dependency=lambda _:root,environ={"SystemRoot":"C:\\Windows"},allowed_ports=(port,),**kw)
            with patch("localfirst_server.NativeComposerLauncher",side_effect=composer_factory),patch("localfirst_server.CalculatorBridge",side_effect=calculator_factory):
                server=LocalServer(0,app,native_manifest_sha256=pin)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(path,data=None,auth=True,origin=True):
                conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=10)
                headers={}
                if auth:headers["X-LocalFirst-Token"]=server.token
                if origin:headers["Origin"]=server.origin
                if data is not None:headers["Content-Type"]="application/json"
                try:
                    conn.request("POST" if data is not None else "GET",path,
                                 body=None if data is None else json.dumps(data).encode(),headers=headers)
                    response=conn.getresponse();return response.status,json.loads(response.read())
                finally:conn.close()
            try:
                self.assertEqual(call("/api/native-composer",auth=False)[0],403)
                _,state=call("/api/native-composer")
                self.assertEqual(state["state"],"ready");self.assertFalse(state["window_verified"]);self.assertEqual(calls,[])
                data={"nonce":state["nonce"],"confirm":True}
                self.assertEqual(call("/api/native-composer-launch",data,origin=False)[0],403)
                self.assertFalse(call("/api/native-composer-launch",{**data,"manifest_sha256":pin})[1]["ok"])
                self.assertTrue(call("/api/native-composer-launch",data)[1]["ok"])
                self.assertTrue(server.native_composer.ready_pipe.done.wait(1))
                reported=call("/api/native-composer")[1]
                self.assertEqual(reported["composer_readiness"],"self_reported");self.assertFalse(reported["window_verified"])
                self.assertFalse(call("/api/native-composer-launch",data)[1]["ok"])
                # A separate existing view-only companion permit. No action,
                # capture or microphone; only injected process handle.
                preview=call("/api/native-calculator-preview",{"project":"demo","action":"screen.view"})[1]
                self.assertTrue(preview["launch_enabled"]);self.assertEqual(len(calls),1)
                decision={"task":preview["task"],"challenge":preview["challenge"],"confirm":True}
                self.assertFalse(call("/api/native-calculator-launch",{**decision,"manifest_sha256":pin})[1]["ok"])
                self.assertTrue(call("/api/native-calculator-launch",decision)[1]["ok"])
                self.assertEqual(len(calls),2)
                self.assertIn("--bridge-view-only",calls[-1][0])
                self.assertTrue(call("/api/stop",{})[1]["stopped"])
                self.assertEqual([c.terminated for c in children],[1,1])
                self.assertEqual(call("/api/native-composer")[1]["state"],"stopped")
                self.assertFalse(call("/api/native-calculator-launch",decision)[1]["ok"])
            finally:server.shutdown();server.server_close();thread.join(2)
            self.assertEqual(models.calls,[])
        self.assertEqual(_inventory(source,pin),rows)
        print(json.dumps({"actual_extracted_release":True,"manifest_files":len(expected),
           "python_files":sum(n.endswith(".py") for n in expected),"manifest_sha256":pin,
           "total_source_bytes":sum(st[4] for _,st,_ in rows[1]),"legacy_cap":MAX_FILES,
           "authenticated_loopback":True,"owned_dummy_launches":2,
           "actual_native_processes":0,"native_screen_input_actions":0,"provider_requests":0}))

if __name__=="__main__":unittest.main()
