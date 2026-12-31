"""Local-only browser UI server; no third-party scripts or remote file hosting."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import argparse
import hmac
import html
import json
import secrets
import select
import sys
import threading
import time
import webbrowser
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels,ModelError
from setup_demo import ensure_demo
from hover_native_launch import NativeComposerLauncher,RELEASE_DIGEST
from hover_calculator_bridge import CalculatorBridge
from hover_provider_connections import connection_readiness
from hover_siwc_bridge import SIWCFixtureBridge
from hover_siwc_account_ui import SIWCAccountUIBridge
from hover_account_hub import AccountReviewHub
from hover_account_record_review import ProtectedAccountRecordReview
from hover_gemini_account_ui import GeminiAccountUIBridge
from hover_claude_account_ui import ClaudeAccountUIBridge
from hover_openrouter_account_ui import OpenRouterAccountUIBridge
from hover_groq_account_ui import GroqAccountUIBridge
from hover_claude_code_discovery import ClaudeCodeStatusBridge
from hover_copilot_account_review import CopilotAccountReview
from hover_acp_discovery import ACPDiscoveryBridge
from hover_siwc_enrollment_status import SIWCEnrollmentStatus
from localfirst_siwc_identity import _json_object
from hover_mock_selector import MockSelector

from localfirst_policy import PolicyError

APP_DIR=Path(__file__).resolve().parent
STATIC={'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/mic-worklet.js':('mic-worklet.js','text/javascript; charset=utf-8')}
POST_PATHS={'/api/account-record-review','/api/acp-discovery','/api/siwc-account-ui','/api/siwc-enrollment-status','/api/siwc-fixture','/api/native-calculator-preview','/api/native-calculator-launch','/api/native-calculator-status','/api/native-calculator-cancel','/api/native-calculator-child-alive','/api/native-calculator-child-claim','/api/native-calculator-child-permit','/api/native-calculator-child-receipt','/api/native-calculator-child-cancel','/api/mock-selector','/api/github-account-preview','/api/gateway-check','/api/plugin-preferences','/api/agent-preferences','/api/slot-labels','/api/chat','/api/chat-stream','/api/approval','/api/stop','/api/resume','/api/vision','/api/read-screen','/api/enable-windows-ocr','/api/cancel-read-screen','/api/transcribe','/api/cancel-speech','/api/native-composer-launch','/api/native-composer-close'}
class StreamClosed(RuntimeError):pass

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,port,assistant,*,native_factory=None,calculator_factory=None,siwc_fixture=None,siwc_status=None,siwc_account_ui=None,acp_discovery=None,account_ui_hub=None,account_record_review=None,native_manifest_sha256=None):
        if native_manifest_sha256 is not None and (
            type(native_manifest_sha256) is not str or not RELEASE_DIGEST.fullmatch(native_manifest_sha256)
            or native_factory is not None or calculator_factory is not None
            or any(x is not None for x in (siwc_fixture,siwc_status,siwc_account_ui,acp_discovery,account_ui_hub,account_record_review))):
            raise ValueError("Exact reviewed native release manifest pin requires the ordinary server, no alternate factory or account review.")
        super().__init__(('127.0.0.1',port),Handler)
        self.assistant=assistant
        # Stop is a multi-stage transition. Resume must not clear the stopped
        # state before every cancellation callback has returned. A failed
        # cleanup requires a fresh successful Stop, not an automatic retry.
        self.control_transition=threading.Lock()
        self.stop_cleanup_pending=False
        self.token=secrets.token_urlsafe(32)
        self.origin=f'http://127.0.0.1:{self.server_port}'
        self.host=f'127.0.0.1:{self.server_port}'
        factory=NativeComposerLauncher if native_factory is None else native_factory
        self.native_composer=factory(APP_DIR,self.server_port,assistant,**({"manifest_sha256":native_manifest_sha256} if native_manifest_sha256 is not None else {}))
        calc_factory=CalculatorBridge if calculator_factory is None else calculator_factory
        self.calculator_bridge=calc_factory(APP_DIR,self.server_port,assistant,**({"manifest_sha256":native_manifest_sha256} if native_manifest_sha256 is not None else {}))
        self.mock_selector=MockSelector()
        if siwc_fixture is not None and type(siwc_fixture) is not SIWCFixtureBridge:raise ValueError("Synthetic bridge required")
        self.siwc_fixture=siwc_fixture
        if siwc_status is not None and (type(siwc_status) is not SIWCEnrollmentStatus or siwc_fixture is not None):raise ValueError("Separate status-only review required")
        self.siwc_status=siwc_status
        if siwc_account_ui is not None and (type(siwc_account_ui) not in (SIWCAccountUIBridge,GeminiAccountUIBridge,ClaudeAccountUIBridge,OpenRouterAccountUIBridge,GroqAccountUIBridge,ClaudeCodeStatusBridge,CopilotAccountReview) or siwc_fixture is not None or siwc_status is not None):raise ValueError("Separate account UI required")
        self.siwc_account_ui=siwc_account_ui
        if account_ui_hub is not None and (type(account_ui_hub) is not AccountReviewHub or any(x is not None for x in (siwc_fixture,siwc_status,siwc_account_ui,acp_discovery))):raise ValueError("Separate synthetic account review hub required")
        self.account_ui_hub=account_ui_hub
        if account_record_review is not None and (type(account_record_review) is not ProtectedAccountRecordReview or any(x is not None for x in (siwc_fixture,siwc_status,siwc_account_ui,acp_discovery,account_ui_hub))):raise ValueError("Separate existing protected review only")
        self.account_record_review=account_record_review
        if acp_discovery is not None and (type(acp_discovery) is not ACPDiscoveryBridge or any(x is not None for x in (siwc_fixture,siwc_status,siwc_account_ui))):raise ValueError("Separate synthetic ACP discovery required")
        self.acp_discovery=acp_discovery

    def server_close(self):
        # Normal shutdown closes only the process this server explicitly owns.
        manager=getattr(self,'native_composer',None)
        try:
            try:
                if manager is not None:manager.shutdown()
            finally:
                calculator=getattr(self,"calculator_bridge",None)
                if calculator is not None:calculator.shutdown()
        finally:
            if getattr(self,"siwc_fixture",None) is not None:self.siwc_fixture.cancel()
            if getattr(self,"siwc_account_ui",None) is not None:self.siwc_account_ui.cancel()
            if getattr(self,"account_ui_hub",None) is not None:self.account_ui_hub.cancel()
            if getattr(self,"acp_discovery",None) is not None:self.acp_discovery.cancel()
            super().server_close()

class Handler(BaseHTTPRequestHandler):
    server_version='LocalFirst'
    sys_version=''
    def log_message(self,*args):
        # Avoid logging URLs, text, screen captures or credentials.
        return
    def _headers(self,code,content_type,length):
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        if length is None:
            self.send_header('Connection','close')
            self.close_connection=True
        else:self.send_header('Content-Length',str(length))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Permissions-Policy','camera=(), microphone=(self), display-capture=(self), on-device-speech-recognition=(self)')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
    def _bytes(self,code,ct,b):
        self._headers(code,ct,len(b))
        try:self.wfile.write(b)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
    def _json(self,code,body):self._bytes(code,'application/json; charset=utf-8',json.dumps(body,ensure_ascii=False,allow_nan=False).encode())
    def _host(self):
        return self.client_address[0]=='127.0.0.1' and self.headers.get('Host')==self.server.host
    def _auth(self,post=False):
        if not self._host():return False
        token=self.headers.get('X-LocalFirst-Token','')
        if not hmac.compare_digest(token,self.server.token):return False
        # Browser POST always sends the exact same origin; deny absent or foreign origins.
        if post and self.headers.get('Origin')!=self.server.origin:return False
        return True
    def do_GET(self):
        if not self._host():return self._json(403,{'ok':False,'text':'Local host required'})
        if self.path=='/':
            page=(APP_DIR/'index.html').read_text(encoding='utf-8-sig').replace('__SESSION_TOKEN__',self.server.token)
            # The user chose Hover and explicitly retired the former brand.
            # No legacy private brand-name/artwork is read or displayed.
            page=page.replace('__DISPLAY_BRAND__','Hover')
            profile='Local profile'
            try:
                profile_file=APP_DIR/'private'/'profile-name.txt'
                if profile_file.is_file():profile=profile_file.read_text(encoding='utf-8').strip()[:32] or profile
            except (OSError,UnicodeError):pass
            page=page.replace('__DISPLAY_PROFILE__',html.escape(profile))
            return self._bytes(200,'text/html; charset=utf-8',page.encode())
        if self.path in ('/hover-logo.png','/brand.png'):
            # The legacy public path is an alias of the new, exact local asset.
            logo=APP_DIR/'hover-logo.png'
            try:
                if logo.is_file() and logo.stat().st_size<=2_000_000:
                    return self._bytes(200,'image/png',logo.read_bytes())
            except OSError:pass
            return self._json(404,{'ok':False,'text':'Not found'})
        if self.path in STATIC:
            fn,ct=STATIC[self.path]
            return self._bytes(200,ct,(APP_DIR/fn).read_bytes())
        if self.path=='/api/status':
            if not self._auth():return self._json(403,{'ok':False,'text':'Unauthorized local session'})
            return self._json(200,self.server.assistant.status())
        if self.path=='/api/slot-labels':
            if not self._auth() or self.headers.get('Origin') not in (None,self.server.origin):return self._json(403,{'ok':False,'text':'Unauthorized local session'})
            return self._json(200,self.server.assistant.local_slot_labels())
        if self.path=='/api/provider-connections':
            if not self._auth() or self.headers.get('Origin') not in (None,self.server.origin):
                return self._json(403,{'ok':False,'text':'Unauthorized local session'})
            a=self.server.assistant
            # No provider, model, credential-store or network probe.
            view=connection_readiness(a.agents.snapshot({},stopped=a.approvals.stopped),a.approvals.stopped)
            if self.server.acp_discovery is not None:view["acp_discovery"]={"fixture_only":True,"live_enabled":False,"profile":1}
            if self.server.siwc_fixture is not None:view["siwc_fixture_enabled"]=True
            if self.server.siwc_status is not None:view["siwc_status_review"]=True
            if self.server.siwc_account_ui is not None:
                key={GeminiAccountUIBridge:"gemini_account_ui",ClaudeAccountUIBridge:"claude_account_ui",OpenRouterAccountUIBridge:"openrouter_account_ui",GroqAccountUIBridge:"groq_account_ui",ClaudeCodeStatusBridge:"claude_code_review",CopilotAccountReview:"copilot_account_review",SIWCAccountUIBridge:"siwc_account_ui"}[type(self.server.siwc_account_ui)]
                view[key]=self.server.siwc_account_ui.capability() if type(self.server.siwc_account_ui) in (ClaudeAccountUIBridge,SIWCAccountUIBridge) else {"fixture_only":self.server.siwc_account_ui._fixture}
            if self.server.account_ui_hub is not None:view.update(self.server.account_ui_hub.capabilities())
            if self.server.account_record_review is not None:view["account_record_review"]=self.server.account_record_review.capability()
            return self._json(200,view)
        if self.path=='/api/native-composer':
            if not self._auth() or self.headers.get('Origin') not in (None,self.server.origin):
                return self._json(403,{'ok':False,'text':'Unauthorized local session'})
            return self._json(200,self.server.native_composer.status())
        return self._json(404,{'ok':False,'text':'Not found'})
    def _stream_chat(self,data):
        # Auth, same-origin, content type and size have already been verified.
        # HTTP/1.0 close-delimited NDJSON; flush every event, no cache.
        # A disconnected client is detected on the next write, not by claiming
        # an upstream provider has cancelled. Only final results are authoritative.
        try:
            self._headers(200,'application/x-ndjson; charset=utf-8',None)
            self.connection.settimeout(5)
        except OSError:return
        def emit(event):
            packet=(json.dumps(event,ensure_ascii=False,allow_nan=False)+'\n').encode('utf-8')
            try:self.wfile.write(packet);self.wfile.flush()
            except OSError:raise StreamClosed("Client disconnected") from None
        try:
            result=self.server.assistant.chat(data.get('project',''),data.get('prompt',''),
                data.get('mode','offline'),data.get('allow_remote') is True,data.get('history'),
                on_delta=lambda text:emit({'type':'delta','text':text}),continuation=data.get('continuation_id'),auth_scope=self.server.token)
            emit({'type':'final','result':result})
        except StreamClosed:pass
        except Exception:
            try:emit({'type':'final','result':{'ok':False,'text':'Local stream failed unexpectedly'}})
            except StreamClosed:pass

    def _reject_post(self,code,message):
        # Send refusal first, then discard only a bounded, declared small body.
        # Windows can reset a TCP connection with unread request bytes; allow
        # the client to receive the refusal without parsing or logging payload.
        self.close_connection=True
        self._json(code,{'ok':False,'text':message})
        lengths=self.headers.get_all('Content-Length',[])
        if self.headers.get('Transfer-Encoding') or len(lengths)!=1:return
        raw=lengths[0]
        if not raw.isascii() or not raw.isdecimal() or len(raw)>6:return
        remaining=int(raw)
        if not 0<remaining<=65536:return
        deadline=time.monotonic()+0.35
        try:
            while remaining:
                left=deadline-time.monotonic()
                if left<=0:break
                self.connection.settimeout(left)
                chunk=self.rfile.read1(min(remaining,8192))
                if not chunk:break
                remaining-=len(chunk)
        except OSError:pass

    def _native_connected(self):
        # A complete authenticated POST is required. Refuse an already
        # readable/closed connection (including pipelining) before dispatch.
        # Disconnect after this check cannot atomically undo an issued launch.
        try:
            readable,_,errors=select.select([self.connection],[],[self.connection],0)
            return not readable and not errors
        except (OSError,ValueError):return False

    def do_POST(self):
        if not self._auth(post=True):return self._reject_post(403,'Unauthorized local session')
        if self.path not in POST_PATHS:return self._reject_post(404,'Not found')
        if self.server.account_record_review is not None and self.path not in ('/api/account-record-review','/api/stop','/api/resume'):
            return self._reject_post(403,'Existing protected account review is read only')
        if self.server.acp_discovery is not None and self.path not in ('/api/acp-discovery','/api/stop','/api/resume'):
            return self._reject_post(403,'Isolated synthetic ACP discovery only')
        if (self.server.siwc_account_ui is not None or self.server.account_ui_hub is not None) and self.path not in ('/api/siwc-account-ui','/api/stop','/api/resume'):
            return self._reject_post(403,'Isolated account UI only')
        if self.server.siwc_status is not None and self.path not in ('/api/siwc-enrollment-status','/api/stop','/api/resume'):
            return self._reject_post(403,'Protected status review is read only')
        if self.path in ('/api/siwc-fixture','/api/siwc-enrollment-status','/api/siwc-account-ui','/api/acp-discovery','/api/account-record-review') and any(len(self.headers.get_all(h,[]))!=1 for h in ('Host','Origin','X-LocalFirst-Token')):
            return self._reject_post(403,'Exact local session headers required')
        if self.headers.get_content_type()!='application/json':return self._reject_post(415,'JSON required')
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))!=1:
            return self._reject_post(400,'Invalid request framing')
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size<=0 or size>1_100_000:raise ValueError()
            if self.path in ('/api/siwc-fixture','/api/siwc-enrollment-status','/api/siwc-account-ui','/api/acp-discovery','/api/account-record-review') and size>8192:return self._reject_post(400,'Fixture request too large')
            raw=self.rfile.read(size)
            data=_json_object(raw,8192) if self.path in ('/api/siwc-fixture','/api/siwc-enrollment-status','/api/siwc-account-ui','/api/acp-discovery','/api/account-record-review') else json.loads(raw)
            if not isinstance(data,dict):raise ValueError()
        except (ValueError,UnicodeError,OSError):
            return self._json(400,{'ok':False,'text':'Invalid or too large request'})
        if self.path=='/api/chat-stream':return self._stream_chat(data)
        if self.path=='/api/account-record-review':
            if self.server.account_record_review is None:return self._json(404,{'ok':False,'text':'Existing account record review unavailable'})
            adapter=self.server.account_record_review;a=self.server.assistant
            generation=a.generation
            return self._json(200,adapter.inspect(data,lambda:a.approvals.stopped or a.generation!=generation or self.server.account_record_review is not adapter))
        if self.path=='/api/acp-discovery':
            if self.server.acp_discovery is None:return self._json(404,{'ok':False,'text':'ACP discovery unavailable'})
            return self._json(200,self.server.acp_discovery.dispatch(data,lambda:self.server.assistant.approvals.stopped))
        if self.path=='/api/siwc-account-ui':
            if self.server.account_ui_hub is not None:
                a=self.server.assistant;generation=a.generation
                return self._json(200,self.server.account_ui_hub.dispatch(data,lambda:a.approvals.stopped or a.generation!=generation))
            if self.server.siwc_account_ui is None:return self._json(404,{'ok':False,'text':'Account UI unavailable'})
            a=self.server.assistant;generation=a.generation
            return self._json(200,self.server.siwc_account_ui.dispatch(data,lambda:a.approvals.stopped or a.generation!=generation))
        if self.path=='/api/siwc-enrollment-status':
            if self.server.siwc_status is None:return self._json(404,{'ok':False,'text':'Protected enrollment status unavailable'})
            return self._json(200,self.server.siwc_status.inspect(data,lambda:self.server.assistant.approvals.stopped))
        if self.path=='/api/siwc-fixture':
            if size>8192:return self._json(400,{'ok':False,'text':'Fixture request too large'})
            if self.server.siwc_fixture is None:return self._json(404,{'ok':False,'text':'Live sign-in unavailable'})
            return self._json(200,self.server.siwc_fixture.dispatch(data,lambda:self.server.assistant.approvals.stopped))
        if self.path=='/api/mock-selector':
            if size>8192:return self._json(400,{'ok':False,'text':'Mock request too large'})
            return self._json(200,self.server.mock_selector.dispatch(data))
        a=self.server.assistant
        try:
            if self.path=='/api/gateway-check':result=a.check_gateway() if data=={} else {'ok':False,'text':'Connection check accepts no payload.'}
            elif self.path=='/api/github-account-preview':
                result=a.github_account_preview(data.get('repo'),data.get('consent')) if set(data)=={'repo','consent'} else {'ok':False,'text':'Exact repository and consent required.'}
            elif self.path=='/api/plugin-preferences':
                result=a.plugin_preferences(data.get('id'),data.get('enabled'),data.get('revision')) if set(data)=={'id','enabled','revision'} else {'ok':False,'text':'Invalid plugin settings; no changes made.'}
            elif self.path=='/api/slot-labels':
                result=a.rename_slot_label(data.get('provider'),data.get('slot'),data.get('label'),data.get('revision')) if set(data)=={'provider','slot','label','revision'} else {'ok':False,'text':'Invalid local label fields.'}
            elif self.path=='/api/agent-preferences':
                result=a.agent_preferences(data.get('preferences'),data.get('profiles')) if set(data)=={'preferences','profiles'} else {'ok':False,'text':'Invalid preference data; no changes made.'}
            elif self.path=='/api/chat':
                result=a.chat(data.get('project',''),data.get('prompt',''),data.get('mode','offline'),data.get('allow_remote') is True,data.get('history'),auth_scope=self.server.token)
            elif self.path=='/api/approval':
                result=a.approve(data.get('project',''),data.get('id',''),data.get('digest',''),data.get('approve'))
            elif self.path=='/api/cancel-read-screen':
                result=a.cancel_read_screen(data['request_id']) if set(data)=={'request_id'} else {'ok':False,'text':'Invalid local OCR cancellation'}
            elif self.path=='/api/enable-windows-ocr':
                result=a.enable_windows_ocr(data['allow_local']) if set(data)=={'allow_local'} else {'ok':False,'text':'Invalid Windows OCR setup request'}
            elif self.path=='/api/read-screen':
                if set(data)=={'frame','allow_local','request_id'}:result=a.read_screen(data['frame'],data['allow_local'],data['request_id'])
                elif set(data)=={'frame','allow_local','request_id','include_layout'} and data['include_layout'] is True:result=a.read_screen(data['frame'],data['allow_local'],data['request_id'],True)
                elif set(data) in ({'frame','allow_local','request_id','project','review_scope'},{'frame','allow_local','request_id','project','review_scope','include_layout'}) and data.get('include_layout',True) is True:
                    result=a.read_screen(data['frame'],data['allow_local'],data['request_id'],data.get('include_layout',False),project=data['project'],review_scope=data['review_scope'],auth_scope=self.server.token)
                else:result={'ok':False,'text':'Invalid local OCR request'}
            elif self.path=='/api/vision':
                result=a.vision(data.get('frame',''),data.get('prompt',''),data.get('allow_local'))
            elif self.path=='/api/transcribe':
                result=a.transcribe(data['wav'],data['lang'],data['allow_local'],request_id=data['request_id']) if set(data)=={'wav','lang','allow_local','request_id'} and isinstance(data['request_id'],str) else {'ok':False,'text':'Exact dictation request ID required'}
            elif self.path=='/api/cancel-speech':result=a.cancel_speech(data.get('request_id')) if set(data)=={'request_id'} else {'ok':False,'text':'Exact dictation request ID required'}
            elif self.path=='/api/native-calculator-preview':
                result=self.server.calculator_bridge.preview(data)
            elif self.path=='/api/native-calculator-launch':
                result=self.server.calculator_bridge.launch(data,connected=self._native_connected)
            elif self.path=='/api/native-calculator-status':
                result=self.server.calculator_bridge.status(data)
            elif self.path=='/api/native-calculator-cancel':
                result=self.server.calculator_bridge.cancel(data)
            elif self.path.startswith('/api/native-calculator-child-'):
                result=self.server.calculator_bridge.child(self.path.rsplit('-',1)[1],data)
            elif self.path=='/api/native-composer-launch':
                result=self.server.native_composer.launch(data,connected=self._native_connected)
            elif self.path=='/api/native-composer-close':
                result=self.server.native_composer.close(data,connected=self._native_connected)
            elif self.path in ('/api/stop','/api/resume'):
                server=self.server
                if not server.control_transition.acquire(blocking=self.path=='/api/stop'):
                    return self._json(409,{'ok':False,'text':'Stop or Resume transition is still running; no new transition occurred.'})
                try:
                    if self.path=='/api/resume':
                        if server.stop_cleanup_pending:
                            return self._json(409,{'ok':False,'text':'Stop cleanup unconfirmed. Retry Stop before Resume.'})
                        result=a.resume();server.mock_selector.resume()
                    else:
                        server.stop_cleanup_pending=True
                        try:result=a.stop()
                        finally:
                            try:self.server.mock_selector.stop();self.server.native_composer.global_stop()
                            finally:
                                try:self.server.calculator_bridge.stop()
                                finally:
                                    if self.server.siwc_fixture is not None:self.server.siwc_fixture.cancel()
                                    if self.server.siwc_account_ui is not None:
                                        receipt=self.server.siwc_account_ui.cancel()
                                        if type(self.server.siwc_account_ui) in (GeminiAccountUIBridge,ClaudeAccountUIBridge) and receipt is not None:result["local_record_receipt"]=receipt
                                    if self.server.account_ui_hub is not None:
                                        receipt=self.server.account_ui_hub.cancel()
                                        if receipt is not None:result["local_record_receipt"]=receipt
                                    if self.server.acp_discovery is not None:self.server.acp_discovery.cancel()
                        server.stop_cleanup_pending=False
                finally:
                    server.control_transition.release()
            return self._json(200,result)
        except Exception:
            # No server traceback or request body in the browser.
            return self._json(500,{'ok':False,'text':'Local request failed unexpectedly'})
    def do_OPTIONS(self):return self._json(405,{'ok':False,'text':'Cross-origin requests not supported'})

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--open-browser',action='store_true')
    p.add_argument('--native-source-manifest-sha256',help='Explicit independently reviewed SHA-256 of fixed adjacent release source-manifest.json; no native launch on startup')
    p.add_argument('--workspace-root',type=Path,default=APP_DIR/'workspaces')
    p.add_argument('--local-model',help='Exact already-installed non-cloud Ollama model; no automatic download')
    p.add_argument('--local-model-port',type=int,choices=(11434,11435),help='Explicit local Ollama port (11435 is isolated test instance; no automatic service start)')
    p.add_argument('--confirm-ollama-offline',action='store_true',help='Operator confirms Ollama cloud features are disabled; does not change Ollama settings')
    ocr=p.add_mutually_exclusive_group()
    ocr.add_argument('--local-ocr-sha256',help='Explicit SHA-256 of reviewed installed Windows Tesseract executable; no download')
    ocr.add_argument('--windows-local-ocr',action='store_true',help='Opt in to built-in local Windows OCR; installed recognition language only; no download')
    args=p.parse_args()
    if args.native_source_manifest_sha256 is not None and not RELEASE_DIGEST.fullmatch(args.native_source_manifest_sha256):p.error("Exact lowercase 64-digit reviewed release SHA-256 required.")
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    ensure_demo(APP_DIR,args.workspace_root)
    models=None
    if args.local_model is not None or args.confirm_ollama_offline or args.local_model_port is not None:
        if args.local_model is None or not args.confirm_ollama_offline:
            p.error('The explicit local-model launch requires both --local-model and --confirm-ollama-offline')
        try: LoopbackModels._name(args.local_model)
        except ModelError as exc: p.error(str(exc))
        # Explicit local-only launch does not inherit a gateway key or vision route.
        models=LoopbackModels(local_model=args.local_model,vision_model='',key='',offline_confirmed=True,local_port=args.local_model_port or 11434)
    assistant=LocalFirst(args.workspace_root,models=models)
    if args.windows_local_ocr:
        from hover_windows_ocr import WindowsOCR
        assistant.ocr=WindowsOCR()
        if not assistant.ocr.probe():print("Built-in Windows OCR unavailable; no installed supported language or worker unavailable. OCR disabled; no fallback.",file=sys.stderr,flush=True)
    if args.local_ocr_sha256:
        from hover_local_ocr import LocalOCR,OCRError
        try: assistant.ocr=LocalOCR.windows(args.local_ocr_sha256)
        except OCRError as exc:p.error(str(exc))
        if not assistant.ocr.ready():p.error("Reviewed local OCR executable unavailable or mismatched.")
    with LocalServer(args.port,assistant,native_manifest_sha256=args.native_source_manifest_sha256) as server:
        print(f"Hover AI available at {server.origin}/",flush=True)
        if args.open_browser: webbrowser.open(server.origin+"/",new=1)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__':main()


