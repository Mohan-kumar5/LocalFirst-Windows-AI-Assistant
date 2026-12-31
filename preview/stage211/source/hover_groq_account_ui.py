"""One-slot Groq native API-key enrollment; no live provider or inference."""
import secrets,threading,time,sys,re
from pathlib import Path
from localfirst_siwc_vault import _json,_encode
from hover_native_provider_enrollment import _CLIP_EVENTS,_deny_clipboard

KEY_PAGE="https://console.groq.com/keys"
BILLING_PAGE="https://console.groq.com/settings/billing/manage"
MODEL="openai/gpt-oss-120b"
CONTEXT=b"Hover|Groq|isolated-one-profile|v1"
class Refused(ValueError):pass
def fail():raise Refused("Groq protected account unavailable or changed.") from None
def key_ok(k):return type(k) is str and re.fullmatch(r"gsk_[A-Za-z0-9_-]{16,512}",k) is not None

class ProtectedGroqProfile:
    def __init__(self,store,protector):
        self.store=store;self.protector=protector;self.lock=threading.RLock();self.uncertain=False
    def _read(self):
        if self.uncertain:fail()
        raw=self.store.read()
        if raw is None:return None,{"version":1,"revision":0,"state":"empty"}
        if type(raw) is not bytes or not 0<len(raw)<=32768:fail()
        d=_json(self.protector.unprotect(raw,CONTEXT),8192)
        if type(d.get("version")) is not int or d["version"]!=1 or type(d.get("revision")) is not int or not 1<=d["revision"]<2**53:fail()
        state=d.get("state");fields={"version","revision","state"}
        if state=="saved":
            fields|={"model","key"}
            if d.get("model")!=MODEL or not key_ok(d.get("key")):fail()
        if state not in ("empty","saved") or set(d)!=fields:fail()
        return raw,d
    def status(self):
        with self.lock:
            _,d=self._read();return d["state"],d["revision"]
    def _commit(self,raw,d):
        try:
            data=_encode(d);sealed=self.protector.protect(data,CONTEXT)
            if type(sealed) is not bytes or sealed==data or self.protector.unprotect(sealed,CONTEXT)!=data:fail()
            if self.store.compare_exchange(raw,sealed) is not True:fail()
            reread,v=self._read()
            if reread!=sealed or v!=d:fail()
        except Exception:self.uncertain=True;fail()
    def save(self,revision,key,confirmed,free_review):
        with self.lock:
            raw,d=self._read()
            if d["state"]!="empty" or d["revision"]!=revision or confirmed is not True or free_review is not True or not key_ok(key):fail()
            self._commit(raw,{"version":1,"revision":revision+1,"state":"saved","model":MODEL,"key":key})
    def remove(self,revision,confirmed):
        with self.lock:
            raw,d=self._read()
            if d["state"]!="saved" or d["revision"]!=revision or confirmed is not True:fail()
            self._commit(raw,{"version":1,"revision":revision+1,"state":"empty"})

class GroqAccountUIBridge:
    def __init__(self,backend,opener,dialog,*,fixture_only):
        self.backend=backend;self.opener=opener;self.dialog=dialog;self._fixture=fixture_only
        self.lock=threading.RLock();self.epoch=0;self.ticket=None;self.state="idle";self.purpose=None
        self.profile=None;self.revision=None;self.worker=None;self.timer=None;self.deadline=0
    def view(self,ok=True):
        return dict(schema=1,ok=ok,state=self.state if ok else "refused",ticket=self.ticket if ok else None,fixture_only=self._fixture,
                    profile=1,model=MODEL,billing_verified=False,inference_enabled=False)
    def cancel(self):
        with self.lock:
            self.epoch+=1;self.ticket=None;self.state="cancelled";self.profile=None
            if self.timer:self.timer.cancel();self.timer=None
    def active(self,e,stopped):return e==self.epoch and not stopped() and time.monotonic()<self.deadline
    def expire(self,e):
        with self.lock:
            if e==self.epoch:self.cancel()
    def run(self,op,e,stopped):
        active=lambda:self.active(e,stopped)
        try:
            if not active():return
            if op=="begin":
                profile=self.backend()
                if type(profile) is not ProtectedGroqProfile:fail()
                state,revision=profile.status()
                with self.lock:
                    if not active():return
                    self.profile=profile;self.revision=revision
                    if self.purpose=="inspect":self.state="record_saved" if state=="saved" else "record_empty"
                    elif self.purpose=="save":
                        if state=="saved":self.state="already_saved";return
                        if self.opener(KEY_PAGE) is not True:fail()
                        self.state="browser_requested"
                    else:self.state="remove_ready" if state=="saved" else "record_empty"
            else:
                with self.lock:
                    if not active() or self.profile is None:fail()
                    profile,revision,purpose=self.profile,self.revision,self.purpose
                def submit(key=None,*,confirmed=False,free_review=False):
                    with self.lock:
                        if not active() or self.state!="native_dialog":return False
                        self.state="committing"
                        try:
                            if purpose=="save":profile.save(revision,key,confirmed,free_review);self.state="saved"
                            else:profile.remove(revision,confirmed);self.state="removed"
                        except Exception:self.state="failed"
                        return self.state in ("saved","removed")
                self.dialog(purpose,active,submit)
                with self.lock:
                    if active() and self.state=="native_dialog":self.state="cancelled"
        except Exception:
            with self.lock:
                if self.epoch==e:self.state="failed"
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self.view(False)
        with self.lock:
            if stopped():self.cancel();return self.view(False)
            op=d.get("op")
            if op=="prepare" and set(d)=={"op","profile","model","purpose"}:
                if type(d["profile"]) is not int or d["profile"]!=1 or d["model"]!=MODEL or d["purpose"] not in ("save","inspect","remove") or self.worker and self.worker.is_alive() or self.state in ("preparing","browser_requested","remove_ready","native_dialog","committing"):return self.view(False)
                self.cancel();self.epoch+=1;self.ticket=secrets.token_urlsafe(24);self.state="prepared";self.purpose=d["purpose"];self.deadline=time.monotonic()+180
                self.timer=threading.Timer(180,self.expire,args=(self.epoch,));self.timer.daemon=True;self.timer.start();return self.view()
            if type(d.get("ticket")) is not str or d["ticket"]!=self.ticket or time.monotonic()>=self.deadline:return self.view(False)
            if op=="cancel" and set(d)=={"op","ticket"}:self.cancel();return self.view()
            if op=="status" and set(d)=={"op","ticket"}:return self.view()
            if op in ("begin","finish") and set(d)=={"op","ticket","confirmed"} and d["confirmed"] is True:
                if self.state not in (("prepared",) if op=="begin" else ("browser_requested","remove_ready")) or self.worker and self.worker.is_alive():return self.view(False)
                self.state="preparing" if op=="begin" else "native_dialog";self.worker=threading.Thread(target=self.run,args=(op,self.epoch,stopped),daemon=True);self.worker.start();return self.view()
            return self.view(False)

def _native_dialog(purpose,active,submit):
    import tkinter as tk
    from tkinter import ttk
    win=tk.Tk();win.title("Hover — Groq protected project key")
    frame=ttk.Frame(win,padding=18);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="Groq slot 1 · "+MODEL,font=("",14,"bold")).pack(anchor="w")
    saving=purpose=="save";entry=None
    if saving:
        ttk.Label(frame,text="Verify your chosen Groq organization/project is on the Free plan.\nDo not enable Developer, paid credits or pay-as-you-go.\nKey and entitlement are unverified; no inference enabled.",wraplength=540).pack(anchor="w")
        entry=ttk.Entry(frame,show="•",exportselection=False,width=60);entry.pack(fill="x",pady=8)
        for event in _CLIP_EVENTS:entry.bind(event,_deny_clipboard)
    else:ttk.Label(frame,text="Remove this local key only; revoke it yourself at Groq if needed.").pack(anchor="w")
    yes=tk.BooleanVar(value=False);free=tk.BooleanVar(value=False)
    ttk.Checkbutton(frame,text="I authorize this exact slot operation",variable=yes).pack(anchor="w")
    if saving:ttk.Checkbutton(frame,text="I personally checked Free plan; no paid credits or pay-as-you-go",variable=free).pack(anchor="w")
    def close():
        if entry is not None:entry.delete(0,"end")
        win.destroy()
    def act():
        try:
            if active():submit(entry.get() if entry is not None else None,confirmed=yes.get(),free_review=free.get())
        finally:close()
    ttk.Button(frame,text="Save locally" if saving else "Remove locally",command=act).pack(side="left")
    ttk.Button(frame,text="Cancel",command=close).pack(side="right")
    win.protocol("WM_DELETE_WINDOW",close);win.bind("<Escape>",lambda _e:close())
    def tick():
        if active():win.after(200,tick)
        else:close()
    win.after(200,tick)
    try:win.mainloop()
    finally:
        try:
            if entry is not None:entry.delete(0,"end")
            win.destroy()
        except tk.TclError:pass

def native_groq_account_ui(root):
    p=Path(root)
    if sys.platform!="win32" or not p.is_absolute() or not re.fullmatch(r"hover-siwc-isolated-groq-[A-Za-z0-9-]{1,64}",p.name):fail()
    def backend():
        from hover_provider_store import synthetic_storage_self_test
        from localfirst_windows_vault import _NativeStore
        from localfirst_dpapi_fixture import _DPAPICandidate
        proof=synthetic_storage_self_test(p/("hover-api-dpapi-synthetic-"+secrets.token_hex(12)))
        if proof!={"two_provider_restart":True,"selected_signout_restart":True,"old_binding_refused":True,"live_inference_enabled":False}:fail()
        return ProtectedGroqProfile(_NativeStore(p/"protected-groq-store","api-profiles.bin"),_DPAPICandidate())
    def opener(url):
        import os
        if url!=KEY_PAGE:fail()
        os.startfile(KEY_PAGE,"open");return True
    return GroqAccountUIBridge(backend,opener,_native_dialog,fixture_only=False)
