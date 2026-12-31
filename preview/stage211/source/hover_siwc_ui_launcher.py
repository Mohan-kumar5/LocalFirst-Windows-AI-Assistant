"""Bounded owner-run isolated ChatGPT account UI, no automatic sign-in."""
from pathlib import Path
import sys,signal,threading,re
SOURCE=Path(__file__).resolve().parent
sys.path.insert(0,str(SOURCE))
from hover_preview_launcher import PreviewSession,PreviewServer,PreviewHandler,PreviewError,run_preview
from localfirst_server import LocalServer
from hover_native_launch import NativeComposerLauncher
from hover_calculator_bridge import CalculatorBridge
from hover_siwc_account_ui import SIWCAccountUIBridge,native_account_ui
from hover_siwc_operator import verify_release

class AccountUIHandler(PreviewHandler):
    HINT=""
    BRAND="Hover · isolated ChatGPT authorization"
    PROFILE="Selected account review only"
    BANNER="Temporary ChatGPT account UI. Settings → Agent logins → ChatGPT → exact slot. Explicit consent precedes protected preflight and official browser request. No model, tools, capture, mic, input or paid request. Do not retry or switch around a usage hold."
    ALLOWED_POSTS=frozenset(("/api/siwc-account-ui","/api/stop","/api/resume"))
    def send_header(self,key,value):
        if key.casefold()=="permissions-policy":return super(PreviewHandler,self).send_header(key,"camera=(), microphone=(), display-capture=(), on-device-speech-recognition=()")
        return super().send_header(key,value)

class AccountUIServer(PreviewServer):
    def __init__(self,port,assistant,adapter):
        if type(adapter) is not SIWCAccountUIBridge:raise PreviewError("Exact selected ChatGPT adapter required.")
        LocalServer.__init__(self,port,assistant,siwc_account_ui=adapter,
            native_factory=lambda p,n,a:NativeComposerLauncher(p,n,a,allowed_ports=()),
            calculator_factory=lambda p,n,a:CalculatorBridge(p,n,a,allowed_ports=()))
        self.RequestHandlerClass=AccountUIHandler

class AccountUISession(PreviewSession):
    def __init__(self,port,seconds,adapter):
        self.adapter=adapter
        super().__init__(port,seconds,server_factory=lambda p,a:AccountUIServer(p,a,adapter))
    def _check_account_readiness(self,readiness):
        self._check_disabled_provider_state(readiness)
        if readiness.get("siwc_account_ui")!={"fixture_only":self.adapter._fixture} or any(k in readiness for k in self.ACCOUNT_CAPABILITIES-{"siwc_account_ui"}):
            raise PreviewError("Exact isolated ChatGPT capability unavailable.")
    def close(self):
        clean=super().close()
        worker=self.adapter._worker
        if worker is not None:
            worker.join(3)
            clean=clean and not worker.is_alive()
        return clean

def choose_account_ui(*,pin_prompt,confirm,verify=verify_release,adapter_factory=native_account_ui,source=SOURCE):
    pin=pin_prompt()
    if pin is None:return None
    if type(pin) is not str or not re.fullmatch(r'[a-f0-9]{64}',pin):raise PreviewError("Exact external release pin required.")
    root=source.parent
    # Never discover or switch to another protected root. Exact dedicated
    # source location and externally supplied digest must pass verification.
    if not re.fullmatch(r'hover-siwc-isolated-ui-[A-Za-z0-9-]{1,70}',root.name):raise PreviewError("Use a distinct isolated UI release folder.")
    if verify(root,pin,source_dir=source)!=root:raise PreviewError("Release verification refused.")
    if confirm(str(root)) is not True:return None
    adapter=adapter_factory(root)
    if type(adapter) is not SIWCAccountUIBridge or adapter._fixture:raise PreviewError("Native account UI candidate unavailable.")
    return adapter

def run_account_ui(adapter,*,open_browser=True,external_stop=None,**kwargs):
    return run_preview(0,900,open_browser=open_browser,external_stop=external_stop,
                       session_factory=lambda port,seconds:AccountUISession(port,seconds,adapter),**kwargs)

def main():
    if sys.platform!="win32":
        print("Native ChatGPT account UI unavailable outside Windows; no account access.");return 2
    try:
        import tkinter as tk
        from tkinter import simpledialog,messagebox
        root=tk.Tk();root.withdraw()
        try:
            adapter=choose_account_ui(pin_prompt=lambda:simpledialog.askstring("Verify Hover release","Paste the independently verified source-manifest SHA-256 (not a credential):",parent=root),
                confirm=lambda path:messagebox.askyesno("Open isolated local account UI","Open only this isolated release?\n"+path+"\nNo automatic login, vault inspection, model request or usage reset. Select exact slot and explicitly consent in Hover.",parent=root))
        finally:root.destroy()
        if adapter is None:print("Cancelled. No account operation or browser.");return 0
    except Exception:
        print("Isolated account UI refused. Exact approved release and dedicated root required.");return 2
    stopped=threading.Event();old=signal.signal(signal.SIGTERM,lambda *_:stopped.set())
    try:return run_account_ui(adapter,external_stop=stopped)
    finally:signal.signal(signal.SIGTERM,old)

if __name__=="__main__":raise SystemExit(main())
