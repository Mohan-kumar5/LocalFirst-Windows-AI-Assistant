"""Owner-run bounded existing-only Claude record review, no provider operation."""
from pathlib import Path
import sys,signal,threading
SOURCE=Path(__file__).resolve().parent
sys.path.insert(0,str(SOURCE))
from hover_preview_launcher import PreviewSession,PreviewServer,PreviewHandler,PreviewError,run_preview
from localfirst_server import LocalServer
from hover_native_launch import NativeComposerLauncher,_inventory
from hover_calculator_bridge import CalculatorBridge
from hover_claude_account_ui import ClaudeAccountUIBridge,native_claude_account_ui
from hover_account_record_review import _role_path

class ExistingReviewHandler(PreviewHandler):
    HINT=""
    BRAND="Hover · existing-only Claude review"
    PROFILE="Stored status only"
    BANNER="Temporary existing-only Claude review. Select Settings, Agent logins, Claude slot, then Inspect existing Claude key. No save, removal, browser sign-in, model, provider request, purchase or entitlement verification. Missing storage is unavailable."
    ALLOWED_POSTS=frozenset(("/api/siwc-account-ui","/api/stop","/api/resume"))
    def send_header(self,key,value):
        if key.casefold()=="permissions-policy":return super(PreviewHandler,self).send_header(key,"camera=(), microphone=(), display-capture=(), on-device-speech-recognition=()")
        return super().send_header(key,value)

class ExistingReviewServer(PreviewServer):
    def __init__(self,port,assistant,adapter):
        if type(adapter) is not ClaudeAccountUIBridge or adapter._existing_only is not True or adapter.purposes!=("inspect",):
            raise PreviewError("Exact read-only Claude adapter required.")
        LocalServer.__init__(self,port,assistant,
            native_factory=lambda p,n,a:NativeComposerLauncher(p,n,a,allowed_ports=()),
            calculator_factory=lambda p,n,a:CalculatorBridge(p,n,a,allowed_ports=()),siwc_account_ui=adapter)
        self.RequestHandlerClass=ExistingReviewHandler

class ExistingReviewSession(PreviewSession):
    def __init__(self,port,seconds,adapter):
        self.adapter=adapter
        super().__init__(port,seconds,server_factory=lambda p,a:ExistingReviewServer(p,a,adapter))
    def _check_account_readiness(self,readiness):
        self._check_disabled_provider_state(readiness)
        expected={"fixture_only":self.adapter._fixture,"inspect_existing":True,"existing_only":True}
        if readiness.get("claude_account_ui")!=expected or any(k in readiness for k in self.ACCOUNT_CAPABILITIES-{"claude_account_ui"}):
            raise PreviewError("Exact existing-only Claude capability unavailable.")
    def close(self):
        clean=super().close()
        worker=self.adapter._worker
        if worker is not None:
            worker.join(3)
            clean=clean and not worker.is_alive()
        return clean

def choose_review(*,pin_prompt,folder_prompt,confirm,verify=_inventory,adapter_factory=native_claude_account_ui):
    """No data read until explicit authenticated selected-slot inspection.

    The owner chooses a specific root; no discovery or fallback. The exact
    external release digest must be supplied, never calculated from untrusted
    current source. Injectable functions are trusted tests only.
    """
    pin=pin_prompt()
    if pin is None:return None
    verify(SOURCE,pin)
    folder=folder_prompt()
    if folder is None or folder=="":return None
    exact=_role_path(folder,"claude")
    if confirm(str(exact)) is not True:return None
    adapter=adapter_factory(str(exact.parent),existing_only=True)
    if type(adapter) is not ClaudeAccountUIBridge or adapter._fixture or adapter._existing_only is not True:
        raise PreviewError("Native existing-only review unavailable.")
    return adapter

def main():
    if sys.platform!="win32":
        print("Existing-only native review unavailable outside Windows. No account access.")
        return 2
    try:
        import tkinter as tk
        from tkinter import simpledialog,filedialog,messagebox
        root=tk.Tk();root.withdraw()
        try:
            adapter=choose_review(
                pin_prompt=lambda:simpledialog.askstring("Verify Hover release","Paste the independently verified release source-manifest SHA-256 (not a password or key):",parent=root),
                folder_prompt=lambda:filedialog.askdirectory(title="Select your existing protected-claude-store folder",mustexist=True,parent=root),
                confirm=lambda path:path_confirm(messagebox,root,path))
        finally:root.destroy()
        if adapter is None:
            print("Cancelled. No protected record read or local server launched.");return 0
    except Exception:
        print("Existing-only review refused. Exact approved release and supported existing root required. No browser launch.")
        return 2
    stopped=threading.Event()
    old=signal.signal(signal.SIGTERM,lambda *_:stopped.set())
    try:return run_preview(0,900,open_browser=True,external_stop=stopped,session_factory=lambda port,seconds:ExistingReviewSession(port,seconds,adapter))
    finally:signal.signal(signal.SIGTERM,old)

def path_confirm(messagebox,root,path):
    # Fixed local dialog; no credentials or sensitive content collected.
    return messagebox.askyesno("Confirm existing-only review","Open a temporary isolated review of this exact folder?\n"+path+"\nNo save, removal, key entry, provider login or request. Select a slot and explicitly Inspect in Hover.",parent=root)

if __name__=="__main__":raise SystemExit(main())
