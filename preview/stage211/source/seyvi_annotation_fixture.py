"""Native Windows visual guidance fixture, opt-in and scoped to its own window.

No capture, network, input synthesis, arbitrary HWND selector, or AI model.
The mark remains valid only while its selected child identity/size/position
and parent focus, geometry, visibility and DPI are unchanged.
Manual Windows test only: click Show, click/type in the underlying fixture,
move/resize/minimize it, switch apps, or press Clear. The separate blue shape
must disappear on stale scope and must not intercept the physical cursor.

Win32 references:
https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features
https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setlayeredwindowattributes
https://learn.microsoft.com/en-us/windows/desktop/api/winuser/nf-winuser-setwindowpos
https://learn.microsoft.com/en-us/windows/win32/hidpi/high-dpi-desktop-application-development-on-windows
"""
from dataclasses import dataclass
import math
import hashlib
import os
import sys
import time

MARK_KINDS=("box","circle","underline","pointer","callout")
TARGET_KEYS=("button","entry","counter")

@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int
    def __post_init__(self):
        if not all(type(v) is int for v in (self.left,self.top,self.width,self.height)) or not(1<=self.width<=32768 and 1<=self.height<=32768):
            raise ValueError("Invalid rectangle")

@dataclass(frozen=True)
class Scope:
    hwnd: int
    pid: int
    client: Rect
    dpi: int
    foreground: bool
    visible: bool

@dataclass(frozen=True)
class TargetSnapshot:
    """Read-only identity and screen geometry of one selected fixture child."""
    hwnd: int
    pid: int
    root: int
    client: Rect
    visible: bool

@dataclass(frozen=True)
class Mark:
    kind: str
    box: tuple
    def __post_init__(self):
        if self.kind not in MARK_KINDS or not isinstance(self.box,tuple) or len(self.box)!=4:
            raise ValueError("Invalid mark")
        l,t,r,b=self.box
        if not all(type(v) is int and 0<=v<=1000 for v in self.box) or r-l<10 or b-t<10:
            raise ValueError("Invalid mark bounds")

def pointer_polygon(coords,rect):
    """Flip pointer direction at an edge and confine all vertices to client."""
    x1,y1,x2,y2=coords
    x=max(0,min(rect.width-1,(x1+x2)//2))
    y=max(0,min(rect.height-1,(y1+y2)//2))
    shape=(0,0,0,22,7,16,14,23,18,19,10,11,20,10)
    sx=1 if x+20<rect.width else -1
    sy=1 if y+23<rect.height else -1
    return tuple(max(0,min((rect.width if i%2==0 else rect.height)-1,
                           (x+sx*v if i%2==0 else y+sy*v))) for i,v in enumerate(shape))

def callout_rect(coords,rect,text_width,text_height):
    """Place fixed local label outside the target, or refuse if no clear room."""
    if not all(type(n) is int and n>0 for n in (text_width,text_height)):
        return None
    w=text_width+16;h=text_height+10;gap=7
    if w>rect.width or h>rect.height:return None
    x1,y1,x2,y2=coords
    # Prefer above, then below, then right and left. Clamp in the
    # perpendicular direction only; never overlap the marked control.
    for x,y in ((max(0,min(x1,rect.width-w)),y1-h-gap),
                (max(0,min(x1,rect.width-w)),y2+gap),
                (x2+gap,max(0,min(y1,rect.height-h))),
                (x1-w-gap,max(0,min(y1,rect.height-h)))):
        if 0<=x and 0<=y and x+w<=rect.width and y+h<=rect.height:
            if x+w<=x1 or x>=x2 or y+h<=y1 or y>=y2:
                return (x,y,x+w,y+h)
    return None

@dataclass(frozen=True)
class FixtureChoice:
    target: str
    kind: str
    def __post_init__(self):
        if self.target not in TARGET_KEYS or self.kind not in MARK_KINDS:
            raise ValueError("Unknown fixture selection")


def project(mark, rect):
    l,t,r,b=mark.box
    return (round(l*rect.width/1000),round(t*rect.height/1000),round(r*rect.width/1000),round(b*rect.height/1000))

def normalized_box(outer:Rect, target:Rect):
    if not (outer.left<=target.left<target.left+target.width<=outer.left+outer.width and
            outer.top<=target.top<target.top+target.height<=outer.top+outer.height):
        raise ValueError("Target exceeds selected client area")
    return (round((target.left-outer.left)*1000/outer.width),round((target.top-outer.top)*1000/outer.height),
            round((target.left+target.width-outer.left)*1000/outer.width),round((target.top+target.height-outer.top)*1000/outer.height))

class ScopeGate:
    """Fail closed on lost focus, resize/move, DPI change, identity change, expiry."""
    def __init__(self, expected_hwnd, expected_pid):
        if type(expected_hwnd) is not int or type(expected_pid) is not int or expected_hwnd<=0 or expected_pid<=0:
            raise ValueError("Invalid fixture identity")
        self.hwnd=expected_hwnd;self.pid=expected_pid;self.clear()
    def clear(self):
        self.original=None;self.mark=None;self.target=None;self.deadline=0;self.last_tick=None;self.choice=None
    def eligible(self, scope):
        return (isinstance(scope,Scope) and type(scope.hwnd) is int and type(scope.pid) is int and scope.hwnd==self.hwnd and scope.pid==self.pid and
                scope.foreground is True and scope.visible is True and isinstance(scope.client,Rect) and type(scope.dpi) is int and scope.dpi>0)
    @staticmethod
    def valid_time(now):
        return type(now) in (int,float) and 0<=now<=1e12 and math.isfinite(now)
    def eligible_target(self,scope,target,mark):
        if (not isinstance(target,TargetSnapshot) or type(target.hwnd) is not int or target.hwnd<=0 or
            target.hwnd==scope.hwnd or type(target.pid) is not int or target.pid!=self.pid or
            type(target.root) is not int or target.root!=self.hwnd or target.visible is not True or
            not isinstance(target.client,Rect)):
            return False
        try:return normalized_box(scope.client,target.client)==mark.box
        except ValueError:return False
    def arm(self, scope, mark, now, target=None, choice=None):
        self.clear()
        if not self.eligible(scope) or not isinstance(mark,Mark) or not self.valid_time(now):
            return False
        if choice is not None and (not isinstance(choice,FixtureChoice) or choice.kind!=mark.kind or target is None):
            return False
        if target is not None and not self.eligible_target(scope,target,mark):
            return False
        self.original=scope;self.mark=mark;self.target=target;self.choice=choice;self.deadline=now+8.0;self.last_tick=now
        return True
    def tick(self, scope, now, target=None, choice=None):
        if (self.original is None or not isinstance(scope,Scope) or not self.eligible(scope) or
                not self.valid_time(now) or now<self.last_tick or now>=self.deadline or
                scope.client!=self.original.client or scope.dpi!=self.original.dpi or
                choice!=self.choice or
                (self.target is not None and (target!=self.target or not self.eligible_target(scope,target,self.mark)))):
            self.clear();return None
        self.last_tick=now
        return project(self.mark,scope.client)

# Reference design only: Nūs Companion v0.1.43, Apache-2.0,
# commit 419ea77bec13ad3100567fec5832ff2a0113ff5b, overlay-mouse.js.
# Independent own-window preparation/lifecycle; no upstream code copied.
class OverlayLease:
    """Frame-free own-window metadata lease, not authorization for another app.

    A delayed GUI callback may not touch a newer lease. Multiple fresh metadata
    reads surround mapping/drawing; stale callbacks do not replay or refresh.
    The polling delay is not a guaranteed native watchdog when Tk is stalled.
    """
    MAX_READ_SECONDS=0.15
    MAX_GAP_SECONDS=0.4
    def __init__(self,gate,clock=time.monotonic):
        self.gate=gate;self.clock=clock;self.generation=0;self.active=None
    def clear(self):
        self.generation+=1;self.active=None;self.gate.clear()
    def current(self,token):
        return type(token) is int and self.active is not None and token==self.active
    def _read(self,read):
        before=self.clock()
        result=read()
        after=self.clock()
        if (not self.gate.valid_time(before) or not self.gate.valid_time(after) or
                after<before or after-before>self.MAX_READ_SECONDS or
                type(result) is not tuple or len(result)!=3):
            raise RuntimeError("Metadata observation unavailable or stale")
        return (*result,after)
    def arm(self,read):
        self.clear()
        token=self.generation
        try:
            scope,selection,target,now=self._read(read)
            if token!=self.generation:return None
            if type(selection) is not FixtureChoice or type(target) is not TargetSnapshot:
                raise ValueError("No selected own-window target")
            mark=Mark(selection.kind,normalized_box(scope.client,target.client))
            if not self.gate.arm(scope,mark,now,target,selection):
                raise RuntimeError("Own-window target refused")
            self.active=token
            if self.check(token,read) is None:return None
            return token
        except (ValueError,RuntimeError,TypeError,AttributeError,OSError):
            if token==self.generation:self.clear()
            return None
    def check(self,token,read):
        if not self.current(token):return None
        try:
            scope,selection,target,now=self._read(read)
            if not self.current(token):return None
            if now-self.gate.last_tick>self.MAX_GAP_SECONDS:
                raise RuntimeError("Overlay verification gap exceeded")
            coords=self.gate.tick(scope,now,target,selection)
            if coords is None:raise RuntimeError("Overlay scope changed")
            return coords
        except (ValueError,RuntimeError,TypeError,AttributeError,OSError):
            if self.current(token):self.clear()
            return None

class OverlayRender:
    """Actual fixture preparation/show/tick path with injectable native adapter.

    prepare must keep the window hidden and verify safe style; map must not draw
    any content. verify must check exact original overlay handle, geometry and
    safe styles. All operations are own-window only; never synthesize input.
    """
    def __init__(self,lease,read,prepare,map_empty,verify,draw,hide):
        self.lease=lease;self.read=read;self.prepare=prepare;self.map_empty=map_empty
        self.verify=verify;self.draw=draw;self.hide=hide
    def clear(self):
        self.lease.clear()
        self.hide()
    def _check(self,token):
        coords=self.lease.check(token,self.read)
        if coords is None:raise RuntimeError("Overlay target lease lost")
        return coords
    def _fail(self,token):
        # A cancelled obsolete callback must not hide a later user request.
        if self.lease.generation==token or self.lease.active is None:
            self.clear()
    def show(self):
        self.clear()
        token=self.lease.arm(self.read)
        if token is None:return None
        try:
            if not self.prepare():raise RuntimeError("Unsafe overlay preparation")
            self._check(token)
            if not self.map_empty():raise RuntimeError("Unsafe overlay mapping")
            self._check(token)
            if not self.verify():raise RuntimeError("Unverified overlay geometry or styles")
            coords=self._check(token)
            self.draw(self.lease.gate.mark,coords)
            self._check(token)
            if not self.verify():raise RuntimeError("Overlay changed during rendering")
            self._check(token)
            return token
        except (ValueError,RuntimeError,TypeError,AttributeError,OSError):
            self._fail(token);return None
    def tick(self,token):
        if not self.lease.current(token):return False
        try:
            self._check(token)
            if not self.verify():raise RuntimeError("Unverified overlay geometry or styles")
            self._check(token)
            return True
        except (ValueError,RuntimeError,TypeError,AttributeError,OSError):
            self._fail(token);return False

# Diagnostic only: frame metadata is synthesized from owned child geometry,
# not pixels or model output. It cannot arm ScopeGate or draw a native mark.
def geometry_preview(read, selection, clock=time.monotonic):
    from seyvi_target_geometry import (PixelRect, FrameEvidence, Candidate,
        ExpectedTarget, ElementEvidence, GeometryResult, reconcile)
    def refuse(reason):
        return GeometryResult("preview-only",reason)
    def collect(sequence):
        scope, current_choice, children = read()
        if (type(scope) is not Scope or current_choice != selection or
                not ScopeGate(scope.hwnd,scope.pid).eligible(scope) or
                type(children) is not tuple or
                tuple(k for k,_ in children)!=TARGET_KEYS):
            raise ValueError("Scope or selection changed")
        outer=scope.client
        # The synthetic coordinate system starts at the fixture client origin.
        # No monitor identity or actual capture is claimed.
        bounds=PixelRect(0,0,outer.width,outer.height)
        elements=[]
        handles=set()
        for key,child in children:
            if (type(child) is not TargetSnapshot or child.hwnd<=0 or
                    child.hwnd==scope.hwnd or child.hwnd in handles or
                    child.pid!=scope.pid or child.root!=scope.hwnd or
                    child.visible is not True):
                raise ValueError("Child unavailable")
            handles.add(child.hwnd)
            rect=child.client
            relative=PixelRect(rect.left-outer.left,rect.top-outer.top,rect.width,rect.height)
            if not relative.inside(bounds):raise ValueError("Child outside fixture")
            elements.append(ElementEvidence("synthetic-"+str(sequence),key,"fixture-child",key,relative,True))
        # Digest of geometry and fixed identities only; no text, screenshots,
        # microphone/audio, clipboard or user content is read or persisted.
        digest=hashlib.sha256(repr((scope,current_choice,children)).encode()).hexdigest()
        frame=FrameEvidence("own-fixture-geometry",1,"synthetic-"+str(sequence),sequence,
            clock(),digest,"synthetic-process","synthetic-window","synthetic-client",
            scope.dpi,bounds,bounds,bounds,bounds.width,bounds.height,True)
        return frame,tuple(elements)
    try:
        if type(selection) is not FixtureChoice:return refuse("Unknown selection")
        seen,first=collect(1)
        hit=next(e for e in first if e.element_id==selection.target)
        candidate=Candidate(seen.frame_id,"frame-pixel",
            hit.rect.x+hit.rect.width//2,hit.rect.y+hit.rect.height//2)
        current,elements=collect(2)
        return reconcile(seen,current,candidate,
                         ExpectedTarget(selection.target,"fixture-child",selection.target),elements,clock())
    except (ValueError,RuntimeError,TypeError,AttributeError,StopIteration):
        return refuse("Fixture geometry unavailable or changed")


class Win32:
    """Small read-only geometry and own-window styling adapter."""
    GWL_EXSTYLE=-20
    WS_EX_LAYERED=0x80000
    WS_EX_TRANSPARENT=0x20
    WS_EX_NOACTIVATE=0x08000000
    WS_EX_TOOLWINDOW=0x80
    WS_EX_TOPMOST=0x8
    REQUIRED=WS_EX_LAYERED|WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW
    KEY=0x00ff00ff # COLORREF for magenta
    LWA_COLORKEY=1
    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        self.c=ctypes;self.w=w
        self.u=ctypes.WinDLL("user32",use_last_error=True)
        def api(name,args,result):
            f=getattr(self.u,name);f.argtypes=args;f.restype=result;return f
        self.ancestor=api("GetAncestor",[w.HWND,w.UINT],w.HWND)
        self.pid_api=api("GetWindowThreadProcessId",[w.HWND,ctypes.POINTER(w.DWORD)],w.DWORD)
        self.client_api=api("GetClientRect",[w.HWND,ctypes.POINTER(w.RECT)],w.BOOL)
        self.screen_api=api("ClientToScreen",[w.HWND,ctypes.POINTER(w.POINT)],w.BOOL)
        self.foreground=api("GetForegroundWindow",[],w.HWND)
        self.visible=api("IsWindowVisible",[w.HWND],w.BOOL)
        self.iconic=api("IsIconic",[w.HWND],w.BOOL)
        self.dpi=api("GetDpiForWindow",[w.HWND],w.UINT)
        self.get_style=api("GetWindowLongW",[w.HWND,ctypes.c_int],ctypes.c_long)
        self.set_style=api("SetWindowLongW",[w.HWND,ctypes.c_int,ctypes.c_long],ctypes.c_long)
        self.layer=api("SetLayeredWindowAttributes",[w.HWND,w.DWORD,w.BYTE,w.DWORD],w.BOOL)
        self.layer_get=api("GetLayeredWindowAttributes",[w.HWND,ctypes.POINTER(w.DWORD),ctypes.POINTER(w.BYTE),ctypes.POINTER(w.DWORD)],w.BOOL)
        self.pos=api("SetWindowPos",[w.HWND,w.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.UINT],w.BOOL)
    def set_dpi_awareness(self):
        # Must be called before Tk creates any window. Refuse if not proven.
        f=self.u.SetProcessDpiAwarenessContext;f.argtypes=[self.c.c_void_p];f.restype=self.w.BOOL
        if f(self.c.c_void_p(-4)):return True
        get=self.u.GetThreadDpiAwarenessContext;get.argtypes=[];get.restype=self.c.c_void_p
        equal=self.u.AreDpiAwarenessContextsEqual;equal.argtypes=[self.c.c_void_p,self.c.c_void_p];equal.restype=self.w.BOOL
        return bool(equal(get(),self.c.c_void_p(-4)))
    def top(self,hwnd):
        return int(self.ancestor(hwnd,2) or 0)
    def pid(self,hwnd):
        n=self.w.DWORD()
        if not self.pid_api(hwnd,self.c.byref(n)):return 0
        return n.value
    def rect(self,hwnd):
        r=self.w.RECT();p=self.w.POINT()
        if not self.client_api(hwnd,self.c.byref(r)) or not self.screen_api(hwnd,self.c.byref(p)):
            raise RuntimeError("Client geometry unavailable")
        return Rect(p.x,p.y,r.right-r.left,r.bottom-r.top)
    def scope(self,hwnd):
        return Scope(hwnd,self.pid(hwnd),self.rect(hwnd),self.dpi(hwnd),int(self.foreground() or 0)==hwnd,
                     bool(self.visible(hwnd) and not self.iconic(hwnd)))
    def target_snapshot(self,hwnd):
        # No screen capture: only the child identity, visibility and geometry.
        return TargetSnapshot(hwnd,self.pid(hwnd),self.top(hwnd),self.rect(hwnd),bool(self.visible(hwnd)))
    def style_verified(self,hwnd):
        if self.pid(hwnd)!=os.getpid():return False
        if (self.get_style(hwnd,self.GWL_EXSTYLE)&self.REQUIRED)!=self.REQUIRED:return False
        clr=self.w.DWORD();alpha=self.w.BYTE();flags=self.w.DWORD()
        return bool(self.layer_get(hwnd,self.c.byref(clr),self.c.byref(alpha),self.c.byref(flags)) and clr.value==self.KEY and flags.value&self.LWA_COLORKEY)
    def configure_own_overlay(self,hwnd):
        if self.pid(hwnd)!=os.getpid():return False
        self.c.set_last_error(0)
        before=self.get_style(hwnd,self.GWL_EXSTYLE)
        if before==0 and self.c.get_last_error():return False
        self.c.set_last_error(0)
        prev=self.set_style(hwnd,self.GWL_EXSTYLE,before|self.REQUIRED)
        if prev==0 and self.c.get_last_error():return False
        return bool(self.layer(hwnd,self.KEY,255,self.LWA_COLORKEY) and self.style_verified(hwnd))
    def topmost_verified(self,hwnd):
        return self.style_verified(hwnd) and bool(self.get_style(hwnd,self.GWL_EXSTYLE)&self.WS_EX_TOPMOST)
    def position_own_overlay(self,hwnd,rect):
        if not self.style_verified(hwnd):return False
        # Nonactivating placement. No keyboard, pointer movement or focus APIs.
        return bool(self.pos(hwnd,self.w.HWND(-1),rect.left,rect.top,rect.width,rect.height,0x10|0x200|0x20))

def run_fixture(tk,api):
    root=tk.Tk();root.title("Hover annotation fixture — no screen capture");root.geometry("760x500")
    root.configure(bg="#182232")
    status=tk.StringVar(value="Idle · user must choose Show")
    counter=tk.IntVar(value=0)
    tk.Label(root,text="Native visual guidance test",font=("Segoe UI",18),bg="#182232",fg="white").pack(pady=15)
    tk.Label(root,text="Choose one fixture target and shape. Click or type yourself while the mark is visible.",bg="#182232",fg="white").pack()
    kind=tk.StringVar(value="box")
    select=tk.Frame(root,bg="#182232");select.pack(pady=10)
    for tag in MARK_KINDS:
        tk.Radiobutton(select,text=tag,variable=kind,value=tag).pack(side="left")
    chosen=tk.StringVar(value="button")
    chooser=tk.Frame(root,bg="#182232");chooser.pack(pady=5)
    for name in TARGET_KEYS:
        tk.Radiobutton(chooser,text=name,variable=chosen,value=name).pack(side="left")
    target=tk.Button(root,text="Click me (your mouse)",command=lambda:counter.set(counter.get()+1),width=28,height=3)
    target.pack(pady=12)
    counter_label=tk.Label(root,textvariable=counter,bg="#182232",fg="white",font=("Segoe UI",16),width=8)
    counter_label.pack()
    text=tk.Entry(root,width=34);text.pack(pady=6);text.insert(0,"Type here while mark is visible")
    targets={"button":target,"entry":text,"counter":counter_label}
    def choice():
        return FixtureChoice(chosen.get(),kind.get())
    def snapshot(selection):
        return api.target_snapshot(targets[selection.target].winfo_id())
    buttons=tk.Frame(root);buttons.pack(pady=6)
    tk.Label(root,textvariable=status,bg="#182232",fg="white",wraplength=680).pack()
    root.update_idletasks();fixture=api.top(root.winfo_id())
    if not fixture or api.pid(fixture)!=os.getpid():
        root.destroy();raise RuntimeError("Own fixture not resolved")
    gate=ScopeGate(fixture,os.getpid())
    lease=OverlayLease(gate)

    overlay=tk.Toplevel(root);overlay.withdraw();overlay.overrideredirect(True);overlay.configure(bg="#ff00ff")
    canvas=tk.Canvas(overlay,bg="#ff00ff",highlightthickness=0,borderwidth=0)
    canvas.pack(fill="both",expand=True)
    overlay.update_idletasks()
    state={"timer":None,"handle":None}
    def hide():
        timer=state["timer"];state["timer"]=None
        # Withdraw first, then delete. Do not publish a new mark on error.
        try:
            overlay.withdraw();canvas.delete("all")
        except tk.TclError:
            # If hiding fails, destroy the overlay rather than retain an
            # unverified topmost window. Close fixture if destruction fails.
            try:overlay.destroy()
            except tk.TclError:root.destroy()
        if timer is not None:
            try:root.after_cancel(timer)
            except tk.TclError:pass  # old generation is already invalid
        state["handle"]=None;state.pop("callout_font",None)
    def clear(message="Cleared · no input or capture"):
        render.clear();status.set(message)
    def read_scope():
        selection=choice()
        return api.scope(fixture),selection,snapshot(selection)
    def prepare():
        h=api.top(overlay.winfo_id())
        if not h or h==fixture or not api.configure_own_overlay(h):return False
        state["handle"]=h
        return api.position_own_overlay(h,gate.original.client)
    def map_empty():
        # Prepared transparent window only. Do not draw until after mapping
        # identity, no-activation/click-through style and geometry rechecks.
        overlay.deiconify();overlay.update_idletasks()
        return api.top(overlay.winfo_id())==state["handle"]
    def verify():
        h=api.top(overlay.winfo_id())
        if not h or h==fixture or h!=state["handle"] or gate.original is None:return False
        rect=gate.original.client
        return (bool(api.visible(h)) and not api.iconic(h) and
                api.topmost_verified(h) and api.rect(h)==rect and
                canvas.winfo_width()==rect.width and canvas.winfo_height()==rect.height)
    def draw(mark,coords):
        x1,y1,x2,y2=coords
        canvas.delete("all")
        color="#53adff"
        if mark.kind=="circle":canvas.create_oval(x1,y1,x2,y2,outline=color,width=4)
        elif mark.kind=="underline":canvas.create_line(x1,y2-3,x2,y2-3,fill=color,width=4)
        else:
            if mark.kind in ("box","callout"):canvas.create_rectangle(x1,y1,x2,y2,outline=color,width=4)
        if mark.kind in ("box","pointer"):
            canvas.create_polygon(*pointer_polygon(coords,gate.original.client),fill=color,outline="#12345c")
        # Fixed local label, never from user or model. The callout uses
        # measured font dimensions and refuses an overlapping placement.
        if mark.kind=="callout":
            from tkinter import font
            label="Hover · "+gate.choice.target
            face=font.Font(root=overlay,family="Segoe UI",size=10,weight="bold")
            bounds=callout_rect(coords,gate.original.client,face.measure(label),face.metrics("linespace"))
            if bounds is None:raise RuntimeError("No room for callout")
            l,t,r,b=bounds
            canvas.create_rectangle(l,t,r,b,fill="#182232",outline=color,width=2)
            canvas.create_text((l+r)//2,(t+b)//2,text=label,fill=color,font=face)
            # Retain font object while Tk canvas uses its named font.
            state["callout_font"]=face
        else:
            canvas.create_text(x1+2,max(8,y1-10),anchor="w",text="Hover · fixture",fill=color,font=("Segoe UI",10,"bold"))
    render=OverlayRender(lease,read_scope,prepare,map_empty,verify,draw,hide)
    def tick(token):
        if not lease.current(token):return
        state["timer"]=None
        try:
            if not render.tick(token):
                status.set("Cleared · freshness, target, geometry, focus or transparent style changed");return
            state["timer"]=root.after(80,lambda:tick(token))
        except (ValueError,RuntimeError,tk.TclError,OSError):
            if lease.current(token) or lease.active is None:clear("Cleared · window unavailable")
    def show():
        try:
            token=render.show()
            if token is None:
                status.set("Refused · style, geometry, freshness or fixture focus could not be verified");return
            status.set("Visible fixture mark · clears after 8s or when verification stops; click/type yourself")
            state["timer"]=root.after(80,lambda:tick(token))
        except (ValueError,RuntimeError,tk.TclError,OSError):
            clear("Refused · style, geometry or fixture focus could not be verified")
    def preview():
        clear()
        try:
            selection=choice()
            def read():
                return (api.scope(fixture),choice(),
                        tuple((key,api.target_snapshot(targets[key].winfo_id())) for key in TARGET_KEYS))
            result=geometry_preview(read,selection)
            if result.status=="fixture-verified":
                status.set("Synthetic geometry check passed · two own-window metadata reads; no capture, mark or input")
            else:
                status.set("Synthetic geometry preview only · "+result.reason+"; no mark or input")
        except (ValueError,RuntimeError,tk.TclError):
            status.set("Synthetic geometry preview unavailable · no mark or input")
        # Snapshot-only status, not ongoing permission or a current live target.
    # Changing selector never automatically re-arms or displays a target.
    for variable in (chosen,kind):
        variable.trace_add("write",lambda *_:clear("Selection changed · click Show to arm a new mark"))
    tk.Button(buttons,text="Show",command=show).pack(side="left",padx=5)
    tk.Button(buttons,text="Check geometry (synthetic)",command=preview).pack(side="left",padx=5)
    tk.Button(buttons,text="Clear / stop",command=clear).pack(side="left",padx=5)
    def close():
        clear();root.destroy()
    tk.Button(buttons,text="Close",command=close).pack(side="left",padx=5)
    root.bind("<Escape>",lambda _:clear())
    def focus_or_visibility(event):
        if event.widget is not root or lease.active is None:return
        try:
            if not gate.eligible(api.scope(fixture)):clear("Cleared · fixture lost focus or visibility")
        except (ValueError,RuntimeError,tk.TclError,OSError):
            clear("Cleared · window unavailable")
    root.bind("<FocusOut>",focus_or_visibility,add="+")
    root.bind("<Unmap>",focus_or_visibility,add="+")
    root.protocol("WM_DELETE_WINDOW",close)
    root.mainloop()

def main():
    if sys.platform!="win32":
        print("Windows fixture only; no desktop action occurred.",file=sys.stderr);return 2
    try:
        api=Win32()
        if not api.set_dpi_awareness():
            print("Per-monitor DPI context not verified; fixture refused.",file=sys.stderr);return 2
        import tkinter as tk
        try:run_fixture(tk,api)
        except tk.TclError:
            print("Windows fixture could not open; no capture or input occurred.",file=sys.stderr);return 2
    except (AttributeError,ImportError,OSError,RuntimeError,ValueError):
        print("Windows fixture prerequisite unavailable; no capture or input occurred.",file=sys.stderr);return 2
    return 0
if __name__=="__main__":raise SystemExit(main())
