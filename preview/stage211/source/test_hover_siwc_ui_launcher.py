"""Actual authenticated bounded account UI lifecycle, synthetic adapter only."""
import io,json,threading,unittest,tempfile
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import Mock
from hover_siwc_ui_launcher import AccountUISession,choose_account_ui,run_account_ui
from hover_siwc_account_ui import SIWCAccountUIBridge
from hover_preview_launcher import PreviewError

class AccountUILaunchTests(unittest.TestCase):
    def test_owner_cancel_and_exact_pin_no_backend_access(self):
        source=Path('/fixture/hover-siwc-isolated-ui-dummy/source')
        confirm=Mock(return_value=False);verify=Mock(return_value=source.parent);factory=Mock()
        self.assertIsNone(choose_account_ui(pin_prompt=lambda:None,confirm=confirm,verify=verify,adapter_factory=factory,source=source))
        verify.assert_not_called();factory.assert_not_called()
        with self.assertRaises(PreviewError):choose_account_ui(pin_prompt=lambda:"wrong",confirm=confirm,verify=verify,adapter_factory=factory,source=source)
        verify.assert_not_called()
        self.assertIsNone(choose_account_ui(pin_prompt=lambda:"a"*64,confirm=confirm,verify=verify,adapter_factory=factory,source=source))
        verify.assert_called_once_with(source.parent,"a"*64,source_dir=source);factory.assert_not_called()
    def test_actual_ready_scope_no_implicit_browser_auth_or_tools(self):
        backend=Mock(side_effect=AssertionError("No login backend should run"))
        handoff=Mock(side_effect=AssertionError("No provider browser"))
        adapter=SIWCAccountUIBridge(backend,fixture_only=True,handoff=handoff)
        opened=threading.Event();stop=threading.Event();results=[];errors=[]
        session=AccountUISession(0,5,adapter)
        def opener(url):
            try:
                self.assertTrue(session.ready);self.assertEqual(url,session.url)
                op=build_opener(ProxyHandler({}))
                def call(path,body=None,auth=True):
                    headers={'Origin':session.server.origin,'Content-Type':'application/json'}
                    if auth:headers['X-LocalFirst-Token']=session.server.token
                    req=Request(session.server.origin+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
                    with op.open(req,timeout=4) as res:return res.read(),res.headers
                page,headers=call("/")
                self.assertIn(b"isolated ChatGPT authorization",page);self.assertIn("display-capture=()",headers["Permissions-Policy"])
                readiness=json.loads(call("/api/provider-connections")[0]);self.assertEqual(readiness["siwc_account_ui"],{"fixture_only":True});self.assertIsNone(readiness["active"])
                self.assertEqual(readiness["provider_requests"],0)
                backend.assert_not_called();handoff.assert_not_called()
                for path in ("/api/chat","/api/chat-stream","/api/native-composer-launch","/api/read-screen","/api/transcribe","/api/agent-preferences"):
                    with self.assertRaises(HTTPError) as e:call(path,{})
                    self.assertEqual(e.exception.code,403)
                with self.assertRaises(HTTPError) as e:call("/api/siwc-account-ui",{"op":"prepare","provider":"gpt","slot":3},auth=False)
                self.assertEqual(e.exception.code,403)
                p=json.loads(call("/api/siwc-account-ui",{"op":"prepare","provider":"gpt","slot":3})[0])
                self.assertEqual(p["state"],"prepared");self.assertFalse(p["inference_enabled"])
                bad=json.loads(call("/api/siwc-account-ui",{"op":"begin","slot":2,"ticket":p["ticket"],"confirmed":True,"plan_consent":True})[0]);self.assertFalse(bad["ok"])
                backend.assert_not_called();handoff.assert_not_called()
                results.append(True)
            except BaseException as e:errors.append(e)
            finally:opened.set();stop.set()
            return True
        from hover_preview_launcher import run_preview
        out=io.StringIO()
        code=run_preview(0,5,open_browser=True,opener=opener,output=out,input_stream=io.StringIO(""),external_stop=stop,session_factory=lambda *_:session)
        self.assertEqual(code,0);self.assertTrue(opened.is_set());self.assertEqual(errors,[]);self.assertEqual(results,[True])
        self.assertIn("READY ",out.getvalue());self.assertIn("Owned preview server stopped",out.getvalue())
        self.assertTrue(session.closed);self.assertIsNone(adapter._ticket);backend.assert_not_called();handoff.assert_not_called()
        print(json.dumps({"actual_authenticated_http":True,"ready_before_browser_request":True,"selected_slot_only":True,"wrong_slot_refused":True,"no_provider_browser":True,"no_backend_or_provider_request":True,"tools_refused":True,"owned_server_stopped":True}))
