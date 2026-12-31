"""Actual bounded localhost launcher lifecycle with dummy status adapter only."""
import json,threading,io,time,tempfile,unittest,hashlib
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import Mock,patch
from hover_claude_existing_launcher import ExistingReviewSession,choose_review,SOURCE
from hover_preview_launcher import run_preview,PreviewError
from hover_claude_account_ui import ClaudeAccountUIBridge,MODEL
from localfirst_siwc_vault import VaultError

ROOT=r"C:\Fixture\hover-siwc-isolated-claude-demo\protected-claude-store"

class OwnerLauncherTests(unittest.TestCase):
    def setUp(self):
        self.backend=Mock(side_effect=AssertionError("No credential creation"))
        self.opener=Mock(side_effect=AssertionError("No provider browser"))
        self.dialog=Mock(side_effect=AssertionError("No key entry"))
        self.read=Mock(side_effect=lambda slot,active:slot==2 and active())
        self.adapter=ClaudeAccountUIBridge(self.backend,self.opener,self.dialog,fixture_only=True,existing_reader=self.read,existing_only=True)
    def tearDown(self):
        for x in (self.backend,self.opener,self.dialog):x.assert_not_called()
    def test_owner_selection_and_cancel_no_discovery_or_native_access(self):
        verify=Mock();factory=Mock();folder=Mock(return_value=ROOT);confirm=Mock(return_value=False)
        self.assertIsNone(choose_review(pin_prompt=lambda:None,folder_prompt=folder,confirm=confirm,verify=verify,adapter_factory=factory))
        verify.assert_not_called();folder.assert_not_called();factory.assert_not_called()
        pin="a"*64
        self.assertIsNone(choose_review(pin_prompt=lambda:pin,folder_prompt=folder,confirm=confirm,verify=verify,adapter_factory=factory))
        verify.assert_called_once_with(SOURCE,pin);confirm.assert_called_once_with(ROOT);factory.assert_not_called()
        with self.assertRaises(VaultError):choose_review(pin_prompt=lambda:pin,folder_prompt=lambda:r"C:\Fixture\wrong",confirm=lambda _:True,verify=verify,adapter_factory=factory)
        factory.assert_not_called()
        # Native-shaped adapter injection only; no actual native constructor.
        native=ClaudeAccountUIBridge(self.backend,self.opener,self.dialog,fixture_only=False,existing_reader=self.read,existing_only=True)
        factory.return_value=native
        self.assertIs(choose_review(pin_prompt=lambda:pin,folder_prompt=lambda:ROOT,confirm=lambda _:True,verify=verify,adapter_factory=factory),native)
        factory.assert_called_once_with(r"C:\Fixture\hover-siwc-isolated-claude-demo",existing_only=True)
        self.read.assert_not_called()
    def test_actual_extracted_pin_refuses_wrong_hash_before_folder_picker(self):
        path=SOURCE.parent/"source-manifest.json"
        if not path.is_file():self.skipTest("Exact adjacent release manifest unavailable in checkout")
        pin=hashlib.sha256(path.read_bytes()).hexdigest();folder=Mock(return_value=None);factory=Mock()
        with self.assertRaises(Exception):choose_review(pin_prompt=lambda:"0"*64,folder_prompt=folder,confirm=lambda _:True,adapter_factory=factory)
        folder.assert_not_called();factory.assert_not_called()
        self.assertIsNone(choose_review(pin_prompt=lambda:pin,folder_prompt=folder,confirm=lambda _:True,adapter_factory=factory))
        folder.assert_called_once();factory.assert_not_called();self.read.assert_not_called()
    def test_actual_authenticated_browser_entry_no_hidden_operations_and_cleanup(self):
        stop=threading.Event();output=io.StringIO();sessions=[];errors=[]
        def factory(port,seconds):
            s=ExistingReviewSession(port,seconds,self.adapter);sessions.append(s);return s
        def opener(url):
            try:
                s=sessions[0];self.assertTrue(s.ready);self.read.assert_not_called()
                self.assertEqual(url,s.url)
                def call(path,data=None,auth=True,origin=True):
                    h={"Content-Type":"application/json"}
                    if auth:h["X-LocalFirst-Token"]=s.server.token
                    if origin:h["Origin"]=s.server.origin
                    with build_opener(ProxyHandler({})).open(Request(s.server.origin+path,data=None if data is None else json.dumps(data).encode(),headers=h),timeout=5) as r:
                        return r.read(),r.headers
                body,headers=call("/")
                self.assertIn(b"existing-only Claude review",body)
                self.assertIn("display-capture=()",headers.get("Permissions-Policy"))
                cap=json.loads(call("/api/provider-connections")[0])["claude_account_ui"]
                self.assertEqual(cap,{"fixture_only":True,"existing_only":True,"inspect_existing":True})
                for path in ("/api/chat","/api/chat-stream","/api/read-screen","/api/transcribe","/api/native-composer-launch","/api/agent-preferences"):
                    with self.assertRaises(HTTPError) as e:call(path,{})
                    self.assertEqual(e.exception.code,403)
                d=dict(op="prepare",provider="claude",slot=2,model=MODEL,purpose="inspect")
                for auth,origin in ((False,True),(True,False)):
                    with self.assertRaises(HTTPError) as e:call("/api/siwc-account-ui",d,auth,origin)
                    self.assertEqual(e.exception.code,403)
                for purpose in ("save","remove"):
                    self.assertFalse(json.loads(call("/api/siwc-account-ui",{**d,"purpose":purpose})[0])["ok"])
                p=json.loads(call("/api/siwc-account-ui",d)[0]);self.assertEqual(p["state"],"prepared");self.read.assert_not_called()
                command=dict(slot=2,ticket=p["ticket"])
                call("/api/siwc-account-ui",{**command,"op":"begin","confirmed":True,"plan_consent":True})
                until=time.monotonic()+4
                while time.monotonic()<until:
                    r=json.loads(call("/api/siwc-account-ui",{**command,"op":"status"})[0])
                    if r["state"]=="record_saved":break
                    time.sleep(.02)
                self.assertEqual(r["state"],"record_saved");self.assertFalse(r["billing_verified"] or r["identity_verified"] or r["inference_enabled"])
                self.read.assert_called_once()
            except BaseException as exc:errors.append(exc)
            finally:stop.set()
            return True
        self.assertEqual(run_preview(0,10,open_browser=True,input_stream=io.StringIO(""),output=output,opener=opener,session_factory=factory,external_stop=stop),0)
        if errors:raise errors[0]
        self.assertTrue(sessions[0].closed);self.assertFalse(Path(sessions[0].temp.name).exists())
        self.assertIn("READY http://127.0.0.1:",output.getvalue());self.assertIn("URL expired",output.getvalue())
        self.assertNotIn(ROOT,output.getvalue())
        print(json.dumps({"actual_authenticated_bounded_review":True,"synthetic_only":True,"browser_request_injected":True,"provider_requests":0,"cleanup_verified":True}))
    def test_wrong_capability_prevents_browser_and_cleanup(self):
        output=io.StringIO();opener=Mock();sessions=[]
        def factory(port,seconds):
            s=ExistingReviewSession(port,seconds,self.adapter);sessions.append(s);return s
        with patch.object(self.adapter,"capability",return_value={"fixture_only":True,"inspect_existing":True}),patch("hover_preview_launcher.STARTUP_SECONDS",.3):
            self.assertEqual(run_preview(0,2,open_browser=True,input_stream=io.StringIO(""),output=output,opener=opener,session_factory=factory),2)
        opener.assert_not_called();self.read.assert_not_called();self.assertTrue(sessions[0].closed)
        self.assertNotIn("READY http",output.getvalue())
if __name__=="__main__":unittest.main()
