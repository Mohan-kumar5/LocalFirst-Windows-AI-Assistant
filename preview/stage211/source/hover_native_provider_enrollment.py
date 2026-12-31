"""Native-only manual Claude/Gemini developer API-key enrollment candidate.

No browser UI or route, network access, remote identity check, credential output,
clipboard import, or automatic account rotation. Production entry fails closed
until Windows storage/input acceptance and separately authorized integration.
"""
from dataclasses import dataclass
from threading import RLock
import time
import re
from hover_provider_adapters import MODELS, HOST, ProviderError
from hover_provider_store import SlotMetadata

INFO={
    "claude": ("Claude developer API key", "https://platform.claude.com/docs/en/manage-claude/api-keys"),
    "gemini": ("Gemini developer API key", "https://aistudio.google.com/docs/api-key"),
}
COST="API requests may cost money; consumer chat plan is not proof of API entitlement."
STATUS="Saved locally, not verified or connected."

def _fail():
    raise ProviderError("Current selected-slot review or protected credential service unavailable.") from None

@dataclass(frozen=True)
class EnrollmentReview:
    provider:str
    slot:int
    model:str
    purpose:str
    saved:bool
    revision:int
    expires:float
    @property
    def destination(self):return "https://"+HOST[self.provider]

@dataclass(frozen=True)
class EnrollmentResult:
    provider:str
    slot:int
    model:str|None
    saved:bool
    status:str
    destination:str
    verified:bool=False
    # Safe for later app status bridge: no key, account identity, revision or binding.

class EnrollmentController:
    """Backend only, single reviewed manual mutation. Native shell must use
    verified gate and a session invalidator for ALL matching scoped sessions.
    """
    def __init__(self,store,clear_slot_sessions,clock=time.monotonic):
        if not callable(clear_slot_sessions):_fail()
        self._store=store;self._clear=clear_slot_sessions;self._clock=clock
        self._lock=RLock();self._review=None;self._closed=False

    def close(self):
        with self._lock:self._review=None;self._closed=True

    def cancel_review(self):
        with self._lock:self._review=None

    def prepare(self,provider,slot,model,purpose):
        with self._lock:
            self._review=None
            if self._closed or type(provider) is not str or provider not in MODELS or type(slot) is not int or not 1<=slot<=5 or purpose not in ("save","remove"):_fail()
            try:m=self._store.metadata(provider,slot)
            except Exception:_fail()
            if type(m) is not SlotMetadata or (m.provider,m.slot)!=(provider,slot) or type(m.saved) is not bool or type(m.revision) is not int or m.revision<0:_fail()
            if purpose=="remove":
                if not m.saved or m.selected_model not in MODELS[provider]:_fail()
                model=m.selected_model
            elif type(model) is not str or model not in MODELS[provider]:_fail()
            r=EnrollmentReview(provider,slot,model,purpose,m.saved,m.revision,self._clock()+120)
            self._review=r;return r

    def _take(self,r,purpose,confirmed,cost_ack,replace_ack):
        valid=(not self._closed and type(r) is EnrollmentReview and r is self._review and
              r.purpose==purpose and self._clock()<r.expires and confirmed is True and
              (purpose=="remove" or (cost_ack is True and (not r.saved or replace_ack is True))))
        # A failed or canceled review may not be reused.
        self._review=None
        if not valid:_fail()
        m=self._store.metadata(r.provider,r.slot)
        if type(m) is not SlotMetadata or (m.provider,m.slot,m.revision,m.saved)!=(r.provider,r.slot,r.revision,r.saved):_fail()
        # Before mutation cancel all relevant active work and discard context.
        # This callback must explicitly affirm completion, not mere submission.
        if self._clear(r.provider,r.slot) is not True:_fail()

    @staticmethod
    def _result(r,m,expected_saved):
        if (type(m) is not SlotMetadata or (m.provider,m.slot,m.saved)!=(r.provider,r.slot,expected_saved) or
            type(m.revision) is not int or m.revision<=r.revision or
            m.selected_model!=(r.model if expected_saved else None)):_fail()
        status=STATUS if m.saved else "Removed locally; remote API key not revoked."
        return EnrollmentResult(r.provider,r.slot,m.selected_model,m.saved,status,r.destination)

    def save(self,r,key,*,confirmed,cost_ack,replace_ack=False):
        with self._lock:
            try:
                if type(key) is not str or not re.fullmatch(r"[A-Za-z0-9_.~+/-]{16,512}",key):
                    self._review=None;_fail()
                self._take(r,"save",confirmed,cost_ack,replace_ack)
                m=self._store.save_selected(r.provider,r.slot,r.model,key,
                                  expected_revision=r.revision,authorized=True)
                return self._result(r,m,True)
            except Exception:_fail()

    def remove(self,r,*,confirmed):
        with self._lock:
            try:
                self._take(r,"remove",confirmed,False,False)
                m=self._store.sign_out_selected(r.provider,r.slot,
                                  expected_revision=r.revision,authorized=True)
                return self._result(r,m,False)
            except Exception:_fail()

def _open_verified_native_enrollment():
    # Fail closed. Do not derive proof from a command argument, fake test result,
    # environment flag, device presence, or user checkbox. Requires reviewed
    # Windows synthetic storage/input proof AND separately authorized native
    # owner integration with actual all-session invalidation service.
    raise ProviderError("Native enrollment is not enabled; Windows acceptance and owner authorization required.")

def show_native_enrollment(parent):
    """Future production entry point; gate checked before importing/creating UI."""
    controller=_open_verified_native_enrollment()
    return _show_dialog(parent,controller)

def _deny_clipboard(_event=None):
    return "break"

# Prevent default Tk virtual clipboard and common keyboard/selection paste paths.
# Do not read clipboard; Windows key entry is manual. This is not a secure
# keyboard sandbox or protection against hostile same-user software.
_CLIP_EVENTS=("<<Paste>>","<<PasteSelection>>","<<Copy>>","<<Cut>>",
              "<Control-v>","<Control-V>","<Control-c>","<Control-C>",
              "<Control-x>","<Control-X>","<Shift-Insert>",
              "<Control-Insert>","<Shift-Delete>","<Button-2>","<Button-3>")

class _DialogFlow:
    """Shared actual Tk event logic, tested with synthetic widget doubles."""
    def __init__(self,controller,key_entry,render):
        self.controller=controller;self.key_entry=key_entry;self.render=render
        self.review=None;self.result=None
        for event in _CLIP_EVENTS:key_entry.bind(event,_deny_clipboard)
    def clear_key(self):self.key_entry.delete(0,"end")
    def reset(self):
        self.clear_key();self.controller.cancel_review();self.review=None
    def prepare(self,provider,slot,model,purpose):
        self.reset()
        try:
            r=self.controller.prepare(provider,slot,model,purpose);self.review=r
            self.render(f"{INFO[r.provider][0]} • Slot {r.slot} • {r.model}\n"
                        f"Destination for future inference: {r.destination}\n"
                        f"{'Replacement of existing saved credential' if r.saved and purpose=='save' else 'Local sign-out' if purpose=='remove' else 'Empty slot'}\n"
                        f"{COST}\nOfficial key instructions: {INFO[r.provider][1]}")
            return True
        except Exception:
            self.render("Select a valid provider, slot and model; protected readiness not verified.")
            return False
    def save(self,confirmed,cost_ack,replace_ack):
        try:
            if self.review is None:_fail()
            # Entry.get only inside native process, never to browser or log.
            key=self.key_entry.get()
            self.result=self.controller.save(self.review,key,confirmed=confirmed,cost_ack=cost_ack,replace_ack=replace_ack)
            self.render(self.result.status);return self.result
        except Exception:
            self.render("Credential not saved or status uncertain. Review the selected slot again.")
            return None
        finally:
            self.reset()
    def remove(self,confirmed):
        try:
            if self.review is None:_fail()
            self.result=self.controller.remove(self.review,confirmed=confirmed)
            self.render(self.result.status);return self.result
        except Exception:
            self.render("Credential not removed or status uncertain. Review the selected slot again.")
            return None
        finally:self.reset()
    def close(self):
        self.reset();self.controller.close()

def _show_dialog(parent,controller):
    """Native Tk modal. Internal candidate only, never invoked by browser.
    Tests exercise event flow without a display or actual key. No secret memory
    erasure promise for immutable Python/Tk copies; entry cleared on all paths.
    """
    import tkinter as tk
    from tkinter import ttk
    win=tk.Toplevel(parent);win.title("Hover • API credential slots")
    win.transient(parent);win.resizable(True,True);win.minsize(560,380)
    frame=ttk.Frame(win,padding=16);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="Choose your own developer API account",font=("",13,"bold")).pack(anchor="w")
    ttk.Label(frame,text=COST,wraplength=520).pack(anchor="w",pady=(4,12))
    choices=ttk.Frame(frame);choices.pack(fill="x")
    provider=tk.StringVar(value="");slot=tk.StringVar(value="");model=tk.StringVar(value="")
    p=ttk.Combobox(choices,textvariable=provider,values=("claude","gemini"),state="readonly",width=12)
    s=ttk.Combobox(choices,textvariable=slot,values=tuple(str(x) for x in range(1,6)),state="readonly",width=4)
    m=ttk.Combobox(choices,textvariable=model,values=(),state="readonly",width=25)
    for col,(label,widget) in enumerate((("Provider",p),("Slot",s),("Model",m))):
        ttk.Label(choices,text=label).grid(row=0,column=col,sticky="w",padx=(0,8))
        widget.grid(row=1,column=col,sticky="ew",padx=(0,8))
    choices.columnconfigure(2,weight=1)
    status=tk.StringVar(value="No account selected. Saved credentials are not verified connections.")
    ttk.Label(frame,textvariable=status,wraplength=520,justify="left").pack(fill="x",anchor="w",pady=10)
    ttk.Label(frame,text="Developer API key (manual typing only)").pack(anchor="w")
    key=ttk.Entry(frame,show="•",exportselection=False)
    key.pack(fill="x",pady=(4,8));key.state(["disabled"])
    confirm=tk.BooleanVar(value=False);cost=tk.BooleanVar(value=False);replace=tk.BooleanVar(value=False)
    for var,txt in ((confirm,"I authorize this exact slot operation"),
                    (cost,"I understand future API usage may incur charges"),
                    (replace,"I authorize replacing the saved credential if present")):
        ttk.Checkbutton(frame,text=txt,variable=var).pack(anchor="w")
    flow=_DialogFlow(controller,key,status.set)
    outcome=[]
    def blank():
        outcome.clear()
        key.state(["!disabled"]);flow.reset();key.state(["disabled"])
        for v in (confirm,cost,replace):v.set(False)
        status.set("Review the chosen slot before manually entering a key.")
    def provider_changed(_event):
        blank();model.set("");m.configure(values=tuple(sorted(MODELS.get(provider.get(),()))))
    p.bind("<<ComboboxSelected>>",provider_changed)
    s.bind("<<ComboboxSelected>>",lambda _event:blank())
    m.bind("<<ComboboxSelected>>",lambda _event:blank())
    def review(purpose):
        blank()
        try:chosen_slot=int(slot.get())
        except ValueError:chosen_slot=0
        key.state(["!disabled"])
        if flow.prepare(provider.get(),chosen_slot,model.get(),purpose) and purpose=="save":key.focus_set()
        else:key.state(["disabled"])
    buttons=ttk.Frame(frame);buttons.pack(fill="x",pady=10)
    ttk.Button(buttons,text="Review save / replace",command=lambda:review("save")).pack(side="left")
    ttk.Button(buttons,text="Review local sign-out",command=lambda:review("remove")).pack(side="left",padx=6)
    def mutate(purpose):
        outcome.clear()
        key.state(["!disabled"])
        r=flow.save(confirm.get(),cost.get(),replace.get()) if purpose=="save" else flow.remove(confirm.get())
        key.state(["disabled"])
        for v in (confirm,cost,replace):v.set(False)
        if r is not None:outcome[:]=[r]
    actions=ttk.Frame(frame);actions.pack(fill="x")
    ttk.Button(actions,text="Save key locally",command=lambda:mutate("save")).pack(side="left")
    ttk.Button(actions,text="Remove local key",command=lambda:mutate("remove")).pack(side="left",padx=6)
    def close():
        key.state(["!disabled"]);flow.close();win.destroy()
    ttk.Button(actions,text="Close",command=close).pack(side="right")
    win.protocol("WM_DELETE_WINDOW",close);win.bind("<Escape>",lambda _event:close())
    try:
        win.grab_set();parent.wait_window(win)
    finally:
        controller.close()
        try:key.delete(0,"end")
        except tk.TclError:pass
    return outcome[-1] if outcome else None
