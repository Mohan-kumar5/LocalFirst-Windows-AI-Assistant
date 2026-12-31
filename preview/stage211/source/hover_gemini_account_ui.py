"""Isolated Gemini API key enrollment. No provider requests or live dispatch."""
import secrets, threading, time, sys, re
from pathlib import Path
from hover_native_provider_enrollment import EnrollmentController, _CLIP_EVENTS, _deny_clipboard

MODEL = "gemini-helium"
KEY_PAGE = "https://aistudio.google.com/apikey"
DESTINATION = "https://generativelanguage.googleapis.com"

class GeminiAccountUIBridge:
    provider="gemini"
    model=MODEL
    key_page=KEY_PAGE
    purposes=("save","remove")
    """Only trusted backend and native dialog see keys. Browser is status/consent only."""
    def __init__(self, backend, opener, dialog, *, fixture_only, clock=time.monotonic):
        if not all(callable(x) for x in (backend, opener, dialog)) or type(fixture_only) is not bool:
            raise ValueError("Trusted local account UI required")
        self._backend=backend;self._open=opener;self._dialog=dialog;self._fixture=fixture_only;self._clock=clock
        self._lock=threading.RLock();self._epoch=0;self._ticket=None;self._slot=None;self._purpose=None
        self._deadline=0;self._state="idle";self._worker=None;self._controller=None;self._review=None
        self._commit_outcome=None;self._cancel_receipt=None;self._cleanup_uncertain=False
    def _view(self, ok=True):
        return dict(schema=1,ok=ok,fixture_only=self._fixture,state=self._state,slot=self._slot,
                    ticket=self._ticket,inference_enabled=False,active_model=None,
                    billing_verified=False,model=self.model)
    def _refuse(self):
        return dict(schema=1,ok=False,fixture_only=self._fixture,state="refused",slot=None,
                    ticket=None,inference_enabled=False,active_model=None,billing_verified=False,model=self.model)
    def _cost_ack(self,free_project,cost_reviewed):return free_project is True and cost_reviewed is False
    def _close_controller(self,controller):
        # Cleanup uncertainty is sticky for this isolated bridge lifetime.
        # A subsequent cancel, expiry or Stop/resume must not rearm it.
        with self._lock:
            if self._cleanup_uncertain:return False
            try:controller.close()
            except Exception:
                self._cleanup_uncertain=True
                self._state="cleanup_unconfirmed"
                return False
            return True
    def cancel(self):
        with self._lock:
            # Same lock as the one authorized mutation. Stop may wait for an
            # already-entered CAS; never describe a completed commit as undone.
            if self._ticket is not None and self._slot is not None and self._purpose in ("save","remove"):
                outcome={"saved":"saved_commit_confirmed","removed":"removed_commit_confirmed","failed":"commit_outcome_unconfirmed"}.get(self._commit_outcome,"cancelled_before_commit")
                self._cancel_receipt={"provider":self.provider,"slot":self._slot,"purpose":self._purpose,"outcome":outcome,"inference_enabled":False}
            self._epoch+=1;self._ticket=None;self._slot=None;self._state="cancelled"
            if self._controller:self._close_controller(self._controller)
            if self._cleanup_uncertain:self._state="cleanup_unconfirmed"
            self._controller=None;self._review=None
            # Receipt has no ticket, credential, binding or authority. Retain
            # until next explicit prepare so a racing UI cancel cannot hide it
            # from global Stop. Repeated cancellation cannot mutate storage.
            return dict(self._cancel_receipt) if self._cancel_receipt else None
    def _active(self,epoch,stopped):
        return self._epoch==epoch and not stopped() and self._clock()<self._deadline
    def _begin(self,slot,purpose,epoch,stopped):
        controller=None
        try:
            active=lambda:self._active(epoch,stopped)
            if not active():return
            # The isolated app denies all inference routes and has no provider sessions.
            controller=self._backend(active)
            if type(controller) is not EnrollmentController or not active():return
            review=controller.prepare(self.provider,slot,self.model,purpose)
            with self._lock:
                if not active():return
                self._controller=controller;self._review=review
                # Open only the fixed official page, after explicit confirmation.
                if purpose=="save":
                    if self._open(self.key_page) is not True:raise ValueError("Browser unavailable")
                self._state="browser_requested" if purpose=="save" else "remove_ready"
        except Exception:
            if controller:self._close_controller(controller)
            with self._lock:
                if self._epoch==epoch:
                    self._state="cleanup_unconfirmed" if self._cleanup_uncertain else "failed";self._controller=None;self._review=None
        finally:
            if controller and not self._active(epoch,stopped):self._close_controller(controller)
    def _finish(self,controller,review,epoch,stopped):
        active=lambda:self._active(epoch,stopped)
        outcome=None
        try:
            # Native modal commits through this callback; no secret on HTTP or renderer.
            # A commit result is not a terminal receipt until the modal returns
            # and the controller has been closed. Keep exclusive worker ownership.
            def submit(key=None, *, confirmed=False, free_project=False, cost_reviewed=False, replacement=False):
                nonlocal outcome
                with self._lock:
                    if not active() or self._state!="verifying" or self._controller is not controller:return False
                    self._state="committing"
                    try:
                        if review.purpose=="save":
                            result=controller.save(review,key,confirmed=confirmed,cost_ack=self._cost_ack(free_project,cost_reviewed),replace_ack=replacement)
                            outcome="saved" if result.saved else "failed"
                        else:
                            result=controller.remove(review,confirmed=confirmed)
                            outcome="removed" if not result.saved else "failed"
                    except Exception:outcome="failed"
                    self._commit_outcome=outcome
                    return outcome in ("saved","removed")
            self._dialog(review,active,submit)
            if outcome is None:outcome="cancelled"
        except Exception:
            if outcome is None:outcome="failed"
        finally:
            # EnrollmentController.close revokes the review and is idempotent.
            # If cleanup raises, report uncertainty instead of ordinary
            # success. The sticky bridge guard blocks all subsequent prepares.
            cleaned=self._close_controller(controller)
            with self._lock:
                if self._epoch==epoch:
                    self._controller=None;self._review=None
                    if not cleaned:
                        self._state="cleanup_unconfirmed"
                    elif outcome is not None and (active() or outcome in ("saved","removed")):
                        self._state=outcome
                # Clear only this worker and only after its last state mutation.
                # The following return has no native/credential authority.
                if self._worker is threading.current_thread():self._worker=None
    def dispatch(self,d,stopped):
        if type(d) is not dict:return self._refuse()
        op=d.get("op")
        with self._lock:
            if stopped():self.cancel();return self._refuse()
            if op=="prepare" and set(d)=={"op","provider","slot","model","purpose"}:
                if (d["provider"]!=self.provider or type(d["slot"]) is not int or not 1<=d["slot"]<=5
                    or d["model"]!=self.model or d["purpose"] not in self.purposes
                    or self._cleanup_uncertain
                    or (self._worker and self._worker.is_alive())
                    or self._state in ("preparing","browser_requested","remove_ready","verifying","committing")):return self._refuse()
                self._epoch+=1;self._ticket=secrets.token_urlsafe(24);self._slot=d["slot"];self._purpose=d["purpose"];self._commit_outcome=None;self._cancel_receipt=None
                self._deadline=self._clock()+60;self._state="prepared";return self._view()
            if type(d.get("ticket")) is not str or d["ticket"]!=self._ticket or type(d.get("slot")) is not int or d["slot"]!=self._slot:return self._refuse()
            if op=="cancel" and set(d)=={"op","slot","ticket"}:
                receipt=self.cancel();return {**self._view(),**({"local_record_receipt":receipt} if receipt else {})}
            if self._state not in ("saved","removed","failed","cancelled","expired","record_saved","no_local_key","cleanup_unconfirmed") and self._clock()>=self._deadline:
                self.cancel();self._state="cleanup_unconfirmed" if self._cleanup_uncertain else "expired";return self._view()
            if op=="begin" and set(d)=={"op","slot","ticket","confirmed","plan_consent"}:
                if self._state!="prepared" or d["confirmed"] is not True or d["plan_consent"] is not True:return self._refuse()
                self._state="preparing";self._deadline=self._clock()+300
                self._worker=threading.Thread(target=self._begin,args=(self._slot,self._purpose,self._epoch,stopped),daemon=True)
                self._worker.start();return self._view()
            if op=="status" and set(d)=={"op","slot","ticket"}:return self._view()
            if op=="finish" and set(d)=={"op","slot","ticket","confirmed"}:
                if self._state not in ("browser_requested","remove_ready") or d["confirmed"] is not True or self._controller is None:return self._refuse()
                # Review expires after 120 seconds; stale native save refuses, no retries.
                self._state="verifying";self._worker=threading.Thread(target=self._finish,
                    args=(self._controller,self._review,self._epoch,stopped),daemon=True);self._worker.start();return self._view()
            return self._refuse()

def _native_dialog(review,active,submit):
    """Dedicated native modal on owning worker thread; no key in web content."""
    import tkinter as tk
    from tkinter import ttk
    claude=review.provider=="claude";name="Claude" if claude else "Gemini"
    win=tk.Tk();win.title("Hover — "+name+" protected key");win.resizable(True,True)
    frame=ttk.Frame(win,padding=18);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text=f"{name} slot {review.slot} · {review.model}",font=("",14,"bold")).pack(anchor="w")
    saving=review.purpose=="save";key=None
    if saving:
        ttk.Label(frame,text=("Use only your own existing eligible Claude Console developer key, scoped to one workspace. API usage may cost money; no paid credits or request authorized. No inference enabled." if claude else "Sign in and create an authorization API key in your own AI Studio project.\nInspect billing and free-tier eligibility there. No paid credits or billing.\nFree-tier content may be used to improve Google products.\nNo inference is enabled; eligibility and key remain unverified."),wraplength=540).pack(anchor="w")
        key=ttk.Entry(frame,show="•",exportselection=False,width=60);key.pack(fill="x",pady=8)
        for event in _CLIP_EVENTS:key.bind(event,_deny_clipboard)
    else:ttk.Label(frame,text="Remove only this saved key. This does not revoke it at the provider.").pack(anchor="w")
    confirm=tk.BooleanVar(value=False);free=tk.BooleanVar(value=False);replace=tk.BooleanVar(value=False)
    ttk.Checkbutton(frame,text="I authorize this exact selected slot operation",variable=confirm).pack(anchor="w")
    if saving:
        ttk.Checkbutton(frame,text=("I reviewed API billing and eligibility; I authorize local storage only, not a paid request" if claude else "I personally checked this project is Free Tier, without billing or paid credits"),variable=free).pack(anchor="w")
        if review.saved:ttk.Checkbutton(frame,text="I authorize replacing the saved key",variable=replace).pack(anchor="w")
    def close():
        if key is not None:key.delete(0,"end")
        win.destroy()
    def save():
        if not active():close();return
        try:submit(key.get() if key is not None else None,confirmed=confirm.get(),free_project=free.get() if not claude else False,cost_reviewed=free.get() if claude else False,replacement=replace.get())
        finally:close()
    ttk.Button(frame,text="Save locally" if saving else "Remove local key",command=save).pack(side="left",pady=8)
    ttk.Button(frame,text="Cancel",command=close).pack(side="right",pady=8)
    win.protocol("WM_DELETE_WINDOW",close);win.bind("<Escape>",lambda _e:close())
    def tick():
        if not active():close()
        else:win.after(200,tick)
    win.after(200,tick)
    try:win.mainloop()
    finally:
        try:
            if key is not None:key.delete(0,"end")
            win.destroy()
        except tk.TclError:pass

def native_gemini_account_ui(root):
    # Dedicated new operator root, not the actual pending ChatGPT vault.
    p=Path(root)
    if sys.platform!="win32" or not p.is_absolute() or not re.fullmatch(r"hover-siwc-isolated-gemini-[A-Za-z0-9-]{1,64}",p.name):
        raise ValueError("Dedicated isolated Gemini account root required")
    def backend(active):
        from hover_provider_store import synthetic_storage_self_test,_open_native_candidate
        from uuid import uuid4
        # Native protected-store proof every new operation, using only dummy keys.
        if not active():raise ValueError("Cancelled")
        proof=synthetic_storage_self_test(p/("hover-api-dpapi-synthetic-"+uuid4().hex))
        if proof!={"two_provider_restart":True,"selected_signout_restart":True,"old_binding_refused":True,"live_inference_enabled":False} or not active():
            raise ValueError("Protected storage unavailable")
        return EnrollmentController(_open_native_candidate(p/"protected-gemini-store"),lambda provider,slot:provider=="gemini" and active())
    def opener(url):
        import os
        if url!=KEY_PAGE:raise ValueError("Invalid official destination")
        os.startfile(KEY_PAGE,"open");return True
    return GeminiAccountUIBridge(backend,opener,_native_dialog,fixture_only=False)
