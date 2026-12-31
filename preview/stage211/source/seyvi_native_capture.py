"""Optional native selected-window preview using windows-capture 2.0.1 (MIT).

Real Windows Graphics Capture adapter, not a screen or cursor simulator.
Manually launch this companion; it does not auto-start capture or install
dependencies. No arbitrary desktop input, raw media retention or cloud routing.
See https://github.com/NiiightmareXD/windows-capture and PyPI 2.0.1.
"""
from importlib.metadata import version, PackageNotFoundError
import argparse
import base64
import ctypes
import hashlib
import json
import os
import re
import sys
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

APP = "http://127.0.0.1:8765"
CAPTURE_VERSION = "2.0.1"
MAX_DIM = 8192
PREVIEW_W, PREVIEW_H = 960, 540
MAX_PNG = 2_500_000
MAX_JPEG = 400_000
MAX_AGE = 3.0
# Conservative convenience filter; not a privacy boundary. The operator must
# choose a non-sensitive window, and no window is ever selected automatically.
SENSITIVE_TITLE = re.compile(r"password|1password|bitwarden|keepass|banking|bank account|payment|secret|credential", re.I)

from hover_capture_types import CaptureError, WindowIdentity, PreviewFrame
from hover_dpi_context import initialize_physical_dpi,require_physical_dpi
from hover_fresh_capture import FreshSelectedCapture,FreshPhase
from hover_screen_settle import VisualFrame, ObservationError, valid_rect, valid_roi, observe_change

class WinWindows:
    """Only local top-level window identity, no screenshots or content read."""
    def __init__(self):
        if sys.platform != "win32":
            raise CaptureError("Native Windows capture requires Windows.")
        from ctypes import wintypes as w
        self.w=w
        self.u=ctypes.WinDLL("user32",use_last_error=True)
        self.k=ctypes.WinDLL("kernel32",use_last_error=True)
        self.u.GetWindowTextLengthW.argtypes=[w.HWND];self.u.GetWindowTextLengthW.restype=ctypes.c_int
        self.u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
        self.u.GetClassNameW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
        self.u.IsWindow.argtypes=[w.HWND];self.u.IsWindowVisible.argtypes=[w.HWND];self.u.IsIconic.argtypes=[w.HWND]
        self.u.GetAncestor.argtypes=[w.HWND,w.UINT];self.u.GetAncestor.restype=w.HWND
        self.u.GetWindowThreadProcessId.argtypes=[w.HWND,ctypes.POINTER(w.DWORD)]
        self.u.GetForegroundWindow.argtypes=[];self.u.GetForegroundWindow.restype=w.HWND
        self.u.GetWindowRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)];self.u.GetWindowRect.restype=w.BOOL
        self.k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];self.k.OpenProcess.restype=w.HANDLE
        self.k.GetProcessTimes.argtypes=[w.HANDLE,*([ctypes.POINTER(w.FILETIME)]*4)]
        self.k.CloseHandle.argtypes=[w.HANDLE]
        self.enumproc=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
        self.u.EnumWindows.argtypes=[self.enumproc,w.LPARAM]

    def identity(self,hwnd):
        u,k,w=self.u,self.k,self.w
        if not hwnd or not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd) or u.GetAncestor(hwnd,2)!=hwnd:
            return None
        n=u.GetWindowTextLengthW(hwnd)
        if not 1<=n<=240:return None
        title=ctypes.create_unicode_buffer(n+2)
        if not u.GetWindowTextW(hwnd,title,len(title)):return None
        t=title.value.strip()
        if not t or not t.isprintable() or SENSITIVE_TITLE.search(t):return None
        cls=ctypes.create_unicode_buffer(256)
        if not u.GetClassNameW(hwnd,cls,len(cls)):return None
        if cls.value in ("Progman","WorkerW","Shell_TrayWnd"):return None
        pid=w.DWORD()
        if not u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid)) or pid.value==os.getpid():return None
        h=k.OpenProcess(0x1000,False,pid.value)
        if not h:return None
        try:
            created,exited,kernel,user=(w.FILETIME() for _ in range(4))
            if not k.GetProcessTimes(h,ctypes.byref(created),ctypes.byref(exited),ctypes.byref(kernel),ctypes.byref(user)):return None
            born=(created.dwHighDateTime<<32)|created.dwLowDateTime
        finally:k.CloseHandle(h)
        # Verify HWND ownership again after reading metadata.
        check=w.DWORD();u.GetWindowThreadProcessId(hwnd,ctypes.byref(check))
        if check.value!=pid.value or not born:return None
        return WindowIdentity(int(hwnd),pid.value,born,t,cls.value)

    def foreground(self):
        return int(self.u.GetForegroundWindow() or 0)

    def geometry(self,hwnd):
        try:require_physical_dpi(self.u)
        except CaptureError:return None
        r=self.w.RECT()
        if not hwnd or not self.u.GetWindowRect(hwnd,ctypes.byref(r)):return None
        box=(r.left,r.top,r.right,r.bottom)
        return box if valid_rect(box) else None

    def list(self):
        items=[]
        @self.enumproc
        def collect(hwnd,_):
            item=self.identity(hwnd)
            if item is not None:items.append(item)
            return len(items)<150
        self.u.EnumWindows(collect,0)
        return sorted(items,key=lambda i:(i.title.casefold(),i.pid,i.hwnd))

class NativeCapture:
    def __init__(self,identity,capture_factory,encode,clock=time.monotonic,geometry=None):
        self.identity=identity;self.factory=capture_factory;self.encode=encode;self.clock=clock;self.geometry=geometry
        self.lock=threading.RLock()
        self.target=None;self.control=None;self.capture=None;self.active=False;self.generation=0
        self.frame=None;self.sequence=0;self.arrival=0;self.error="";self.stopping=False

    def start(self,target):
        if type(target) is not WindowIdentity or target.hwnd<=0 or self.identity(target.hwnd)!=target:
            raise CaptureError("Selected window has changed or is unavailable.")
        with self.lock:
            if self.active or self.control is not None:raise CaptureError("Stop and finish the previous capture first.")
            self.target=target;self.active=True;self.generation+=1;gen=self.generation
            self.frame=None;self.sequence=0;self.arrival=0;self.error=""
        try:
            # Always a unique HWND. Never monitor/name matching or hidden border.
            cap=self.factory(cursor_capture=False,draw_border=True,secondary_window=False,minimum_update_interval=100,
                             dirty_region=False,monitor_index=None,window_name=None,window_hwnd=target.hwnd)
            @cap.event
            def on_frame_arrived(frame,internal):
                with self.lock:
                    if not self.active or self.generation!=gen:
                        internal.stop();return
                    # Age starts at callback arrival, not after potentially slow
                    # encoding. Concurrent callbacks may complete out of order.
                    self.arrival+=1;arrival=self.arrival;stamp=self.clock()
                if self.identity(target.hwnd)!=target:
                    self.invalidate(gen,"Selected window changed; capture stopped. Select it again.");internal.stop();return
                try:
                    # Optional geometry metadata for the visual diagnostic only.
                    # Never give a moved/resized window a later unrelated rectangle.
                    box=self.geometry(target.hwnd) if self.geometry is not None else None
                    png,jpeg,w,h=self.encode(frame)
                    if self.geometry is not None and (not valid_rect(box) or self.geometry(target.hwnd)!=box):box=None
                    if not isinstance(png,bytes) or not isinstance(jpeg,bytes) or not 0<len(png)<=MAX_PNG or not 0<len(jpeg)<=MAX_JPEG:
                        raise CaptureError("Frame size invalid")
                    if self.identity(target.hwnd)!=target:
                        self.invalidate(gen,"Selected window changed during encoding; capture stopped.");internal.stop();return
                except Exception:
                    self.invalidate(gen,"Capture frame could not be encoded; stopped.");internal.stop();return
                with self.lock:
                    if not self.active or self.generation!=gen:
                        internal.stop();return
                    # A delayed older callback cannot replace a newer frame.
                    if arrival!=self.arrival or arrival<=self.sequence:return
                    self.sequence=arrival
                    self.frame=PreviewFrame(png,jpeg,arrival,stamp,w,h,box)
            @cap.event
            def on_closed():
                self.invalidate(gen,"Capture ended.")
            control=cap.start_free_threaded()
            with self.lock:self.capture=cap;self.control=control;still=self.active and self.generation==gen
            if not still:self.stop()
        except Exception as exc:
            self.invalidate(gen,"Windows capture could not start.")
            raise CaptureError("Windows capture could not start. Check the selected window and installed runtime.") from None

    def invalidate(self,gen,message):
        with self.lock:
            if self.generation==gen:
                self.active=False;self.frame=None;self.error=message;self.generation+=1

    def stop(self,*,defer=False):
        with self.lock:
            self.active=False;self.frame=None;self.generation+=1;control=self.control
            if control is None or self.stopping:return
            self.stopping=True
        def terminate():
            try:control.stop()
            except Exception:
                with self.lock:self.error="Stop requested; capture thread termination unconfirmed."
            finally:
                with self.lock:self.stopping=False
        # Revoke the visible frame synchronously; the native stop call can wait
        # for a capture worker and must not block the GUI.
        if defer:threading.Thread(target=terminate,daemon=True).start()
        else:terminate()


    def reap(self):
        with self.lock:
            if self.stopping:return False
            control=self.control
        if control is not None:
            try:finished=control.is_finished()
            except Exception:return False
            if finished:
                with self.lock:
                    if self.control is control:self.control=None;self.capture=None;self.target=None;self.frame=None;self.active=False
                return True
        return control is None

    def latest(self):
        with self.lock:
            g=self.generation;target=self.target;frame=self.frame;active=self.active
        if not active:return None
        if target is None or self.identity(target.hwnd)!=target:
            self.invalidate(g,"Window scope changed; capture ended.");self.stop(defer=True);return None
        if frame is None or not 0<=self.clock()-frame.timestamp<=MAX_AGE:return None
        with self.lock:
            return (g,frame) if self.active and self.generation==g and self.frame is frame else None

    def visual_sample(self,*,roi=None,decoder=None,expected_generation=None,expected_target=None):
        """Reduce an already-shared preview to temporary gray fingerprints.

        Never starts capture, selects/focuses a window or executes anything.
        Geometry recorded around encoding must match before and after decode.
        """
        if self.geometry is None:raise ObservationError("Geometry unavailable")
        with self.lock:
            target=self.target;gen=self.generation
        if ((expected_generation is not None and gen!=expected_generation) or
            (expected_target is not None and target!=expected_target)):
            raise ObservationError("Visual scope changed before observation")
        current=self.latest()
        if current is None:return None
        g,frame=current
        if target is None or g!=gen or not valid_rect(frame.window_rect):
            raise ObservationError("No geometry-bound preview")
        if self.identity(target.hwnd)!=target or self.geometry(target.hwnd)!=frame.window_rect:
            raise ObservationError("Selected-window scope changed")
        if not valid_roi(roi,frame.width,frame.height):raise ObservationError("Invalid visual region")
        if not 0<=self.clock()-frame.timestamp<=1.0:raise ObservationError("Stale visual preview")
        with self.lock:
            if not self.active or self.generation!=g or self.target!=target:
                raise ObservationError("Visual scope stopped before observation")
        whole,region=(decoder or visual_thumbnail)(frame.png,frame.width,frame.height,roi)
        if (type(whole) is not bytes or len(whole)!=64*40 or
            (roi is None and region is not None) or
            (roi is not None and (type(region) is not bytes or len(region)!=160*100))):
            raise ObservationError("Visual thumbnail invalid")
        after=self.latest()
        if (after is None or after[0]!=g or self.identity(target.hwnd)!=target or
            self.geometry(target.hwnd)!=frame.window_rect or after[1].window_rect!=frame.window_rect or
            not 0<=self.clock()-frame.timestamp<=1.0 or
            (after[1].width,after[1].height)!=(frame.width,frame.height)):
            raise ObservationError("Visual scope changed or stopped during observation")
        with self.lock:
            if not self.active or self.generation!=g or self.target!=target:
                raise ObservationError("Visual scope stopped during observation")
            return VisualFrame(target,g,frame.sequence,frame.timestamp,frame.window_rect,
                               frame.width,frame.height,whole,roi,region)

    def wait_visual_change(self,baseline,*,roi=None,decoder=None,cancelled=lambda:False,sleep=time.sleep,timeout=1.5):
        """Compare existing previews, never an action result. Consent unchanged."""
        if type(baseline) is not VisualFrame:raise ObservationError("Invalid baseline")
        if roi!=baseline.roi_rect:raise ObservationError("Visual region changed")
        def stopped():
            if cancelled():return True
            with self.lock:
                return (not self.active or self.target!=baseline.target or
                        self.generation!=baseline.generation)
        return observe_change(baseline,lambda:self.visual_sample(roi=roi,decoder=decoder,
                              expected_generation=baseline.generation,expected_target=baseline.target),
                              cancelled=stopped,clock=self.clock,sleep=sleep,timeout=timeout)

def visual_thumbnail(png,width,height,roi=None):
    """Decode only an in-memory preview using the existing reviewed CV dependency."""
    import cv2
    import numpy as np
    if (type(png) is not bytes or not 0<len(png)<=MAX_PNG or type(width) is not int or
        type(height) is not int or not 1<=width<=PREVIEW_W or not 1<=height<=PREVIEW_H or
        not valid_roi(roi,width,height)):
        raise ObservationError("Invalid visual preview")
    # Verify IHDR dimensions before decode, so invalid input cannot allocate
    # an unexpectedly large image.
    if (len(png)<33 or png[:8]!=bytes((137,80,78,71,13,10,26,10)) or
        png[8:16]!=bytes((0,0,0,13))+b"IHDR" or
        int.from_bytes(png[16:20],"big")!=width or int.from_bytes(png[20:24],"big")!=height):
        raise ObservationError("Invalid encoded preview dimensions")
    gray=cv2.imdecode(np.frombuffer(png,dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
    if gray is None or gray.shape!=(height,width):raise ObservationError("Preview decode failed")
    whole=cv2.resize(gray,(64,40),interpolation=cv2.INTER_AREA).tobytes()
    if roi is None:return whole,None
    a,b,c,d=roi
    return whole,cv2.resize(gray[b:d,a:c],(160,100),interpolation=cv2.INTER_AREA).tobytes()

def encode_frame(frame):
    """Resize while callback owns the native mapped buffer; retain bytes only."""
    import cv2
    import numpy as np
    w,h=frame.width,frame.height
    if type(w) is not int or type(h) is not int or not 1<=w<=MAX_DIM or not 1<=h<=MAX_DIM or w*h>20_000_000:
        raise CaptureError("Invalid native frame dimensions")
    a=frame.frame_buffer
    if not isinstance(a,np.ndarray) or a.dtype!=np.uint8 or a.shape!=(h,w,4):
        raise CaptureError("Unexpected native frame format")
    ratio=min(1,PREVIEW_W/w,PREVIEW_H/h);width,height=max(1,round(w*ratio)),max(1,round(h*ratio))
    bgr=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR)
    if (width,height)!=(w,h):bgr=cv2.resize(bgr,(width,height),interpolation=cv2.INTER_AREA)
    ok,png=cv2.imencode(".png",bgr,[cv2.IMWRITE_PNG_COMPRESSION,1])
    yes,jpeg=cv2.imencode(".jpg",bgr,[cv2.IMWRITE_JPEG_QUALITY,75])
    if not ok or not yes:raise CaptureError("Frame encoding failed")
    return png.tobytes(),jpeg.tobytes(),width,height

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise CaptureError("Unexpected local redirect")

def ask_local(jpeg,prompt,*,require_ok=False,should_continue=lambda:True):
    """One explicitly selected frame, only the existing local native vision route."""
    if not isinstance(jpeg,bytes) or not 0<len(jpeg)<=MAX_JPEG or not isinstance(prompt,str) or not 1<=len(prompt.strip())<=500:
        raise CaptureError("Invalid frame or question.")
    opener=build_opener(ProxyHandler({}),NoRedirect())
    try:
        with opener.open(APP+"/",timeout=3) as r:html=r.read(500_001)
        if len(html)>500_000:raise CaptureError("Local page too large.")
        m=re.search(rb'<meta[^>]+name="localfirst-token"[^>]+content="([A-Za-z0-9_-]{20,100})"',html)
        if not m:raise CaptureError("Local Hover session unavailable.")
        body=json.dumps({"frame":base64.b64encode(jpeg).decode(),"prompt":prompt.strip(),"allow_local":True}).encode()
        req=Request(APP+"/api/vision",data=body,headers={"X-LocalFirst-Token":m[1].decode(),"Origin":APP,"Content-Type":"application/json"})
        if not should_continue():raise CaptureError("Local analysis was stopped before submission.")
        with opener.open(req,timeout=40) as r:raw=r.read(130_001)
        if len(raw)>130_000:raise CaptureError("Local response too large.")
        result=json.loads(raw)
        text=result.get("text") if isinstance(result,dict) else None
        if not isinstance(text,str) or len(text)>8000:raise CaptureError("Invalid local result.")
        if not result.get("ok"):
            if require_ok:raise CaptureError("Local vision unavailable: "+text)
            return "Local vision unavailable: "+text
        if result.get("route")!="local vision only":raise CaptureError("Unexpected vision route.")
        return text
    except CaptureError:raise
    except Exception:raise CaptureError("Could not reach local Hover vision. Start the approved local app.") from None

class LiveAnalysis:
    """Explicit opt-in, one in-flight local call, latest changed frame only.

    Capture and inference run independently. This is sampled semantic analysis,
    not a video-native model or a claim of real-time model throughput.
    """
    def __init__(self,clock=time.monotonic,minimum_interval=3.0):
        self.clock=clock;self.interval=minimum_interval;self.epoch=0
        self.generation=None;self.prompt=None;self.last_hash=None;self.last_start=None
        self.pending=None

    @property
    def enabled(self):return self.generation is not None

    def start(self,generation,prompt):
        if self.pending is not None:raise CaptureError("Wait for the previous local request to finish.")
        if not isinstance(prompt,str) or not 1<=len(prompt.strip())<=500:
            raise CaptureError("Enter a question or instruction for local screen analysis.")
        self.epoch+=1;self.generation=generation;self.prompt=prompt.strip()
        self.last_hash=None;self.last_start=None

    def stop(self):
        self.epoch+=1;self.generation=None;self.prompt=None;self.last_hash=None
        # A local model may finish its already accepted request. Keep the
        # in-flight marker until it returns; never start another in parallel.

    def next(self,snap):
        if not self.enabled or self.pending is not None or snap is None:return None
        g,frame=snap;now=self.clock()
        if g!=self.generation:self.stop();return None
        if not 0<=now-frame.timestamp<=MAX_AGE:return None
        if self.last_start is not None and now-self.last_start<self.interval:return None
        digest=hashlib.sha256(frame.jpeg).digest()
        if digest==self.last_hash:return None
        ticket=(self.epoch,g,frame.sequence)
        self.pending=ticket;self.last_hash=digest;self.last_start=now
        return ticket,frame,self.prompt

    def finish(self,ticket,current_generation):
        if ticket!=self.pending:return False
        self.pending=None
        return self.enabled and ticket[:2]==(self.epoch,self.generation) and current_generation==self.generation

def main(argv=None):
    if sys.platform!="win32":
        print("Windows only. No capture or app launch performed.",file=sys.stderr);return 2
    # Set and verify PMv2 before loading capture/UIA/Tk or creating any HWND.
    try:initialize_physical_dpi()
    except CaptureError:
        print("Physical PMv2 coordinates unavailable; no native capture or control.",file=sys.stderr);return 2
    global APP
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bridge-view-only",action="store_true");p.add_argument("--bridge-port",type=int);p.add_argument("--bridge-task");p.add_argument("--bridge-token");p.add_argument("--bridge-site")
    args=p.parse_args(argv);bridge=None;view_only=args.bridge_view_only
    if view_only and args.bridge_port is None:return 2
    if any(v is not None for v in (args.bridge_port,args.bridge_task,args.bridge_token,args.bridge_site)):
        try:
            from pathlib import Path
            from hover_calculator_bridge_client import BridgeClient
            if not all(v is not None for v in (args.bridge_port,args.bridge_task,args.bridge_token,args.bridge_site)):raise ValueError()
            site=Path(args.bridge_site)
            if not site.is_absolute() or site.resolve(strict=True)!=site or not site.is_dir():raise ValueError()
            # Keep -S isolation (no .pth/sitecustomize execution), but use only
            # known pywin32 subdirectories beneath the verified interpreter site.
            sys.path.append(str(site))
            for relative in ('win32','win32/lib','Pythonwin'):
                extra=site/relative
                if extra.exists():
                    if extra.resolve(strict=True)!=extra or not extra.is_dir():raise ValueError()
                    sys.path.append(str(extra))
            dll_dir=site/'pywin32_system32';dll_handle=None
            if dll_dir.exists():
                if dll_dir.resolve(strict=True)!=dll_dir or not dll_dir.is_dir():raise ValueError()
                dll_handle=os.add_dll_directory(str(dll_dir))
            bridge=BridgeClient(args.bridge_port,args.bridge_task,args.bridge_token,view_only=view_only)
            APP=bridge.origin
            if not bridge._send('alive'):raise ValueError()
            bridge.monitor()
        except Exception:
            print("Native bridge invalid or expired; no capture started.",file=sys.stderr);return 2
    try:
        if version("windows-capture")!=CAPTURE_VERSION:raise CaptureError("Requires approved windows-capture 2.0.1.")
        from windows_capture import WindowsCapture
        import tkinter as tk
        from tkinter import ttk
        import queue
    except (ImportError,PackageNotFoundError,CaptureError):
        print("Native capture dependency not available. Install only the reviewed pinned Windows package with user approval.",file=sys.stderr);return 2
    vision_ready=bridge.vision_ready() if view_only else True
    if bridge and bridge.cancelled.is_set():return 2
    windows=WinWindows();session=NativeCapture(windows.identity,WindowsCapture,encode_frame,geometry=windows.geometry)
    from hover_uia_calculator import candidate
    def selected_fresh_lease(target,generation):
        with session.lock:
            return (not view_only and candidate(target) and session.active and session.control is not None and
                    session.target==target and session.generation==generation and
                    (bridge is None or not bridge.cancelled.is_set()))
    fresh_capture=FreshSelectedCapture(WindowsCapture,encode_frame,windows.identity,windows.geometry,selected_fresh_lease)
    def current_fresh():return fresh_capture.latest(session.target,session.generation)
    def fresh_observer(target,generation,rect):
        return lambda deadline,guard:fresh_capture.capture(target,generation,rect,guard,deadline)
    root=tk.Tk();root.title("Hover — native selected-window capture")
    root.geometry("760x690");root.minsize(550,460)
    items=[];displayed=None;last_seq=0;results=queue.Queue(maxsize=1);asking=False;closing=False
    live=LiveAnalysis()
    inspecting=False;uia_results=queue.Queue(maxsize=1)
    step_epoch=0;step_preview=None;step_results=queue.Queue(maxsize=1)
    from hover_calculator_action import OneShotCalculator,APPROVAL_AGE,WindowsCalculatorInvoke,native_uia_thread
    action_gate=OneShotCalculator();action_candidate=None;action_busy=False;action_epoch=0
    action_results=queue.Queue(maxsize=1)
    diagnostic_busy=False;diagnostic_epoch=0;diagnostic_results=queue.Queue(maxsize=1)
    observing=False;visual_results=queue.Queue(maxsize=1)
    top=ttk.Frame(root,padding=10);top.pack(fill="x")
    ttk.Label(top,text="Chat task: choose Calculator. Start, preview and approve manually. No model or screenshot sent." if bridge and not view_only else "Choose one non-sensitive window. Capture starts only when you press Start.").pack(anchor="w")
    select=ttk.Combobox(top,state="readonly");select.pack(fill="x",pady=4)
    controls=ttk.Frame(top);controls.pack(fill="x")
    status=tk.StringVar(value="Not sharing. No recording or desktop control.")
    preview=ttk.Label(root,text="No preview");preview.pack(expand=True,fill="both",padx=10,pady=5)
    ttk.Label(root,textvariable=status,wraplength=720).pack(fill="x",padx=10)
    lower=ttk.Frame(root,padding=10);lower.pack(fill="x")
    ttk.Label(lower,text=("Ask a selected-window question · local model ready" if vision_ready else "Local vision unavailable or unconfirmed · live preview only") if view_only else "Ask about the selected view, or type exactly: press 7 (Calculator preview).").pack(anchor="w")
    question=ttk.Entry(lower);question.pack(fill="x")
    response=tk.Text(lower,height=4,wrap="word",state="disabled");response.pack(fill="x",pady=4)
    step_status=tk.StringVar(value="Calculator step preview unavailable until selected capture and exact read-only grounding.")
    action_status=tk.StringVar(value="Experimental: only one selected Calculator 0 → 7 action, explicit approval and fresh recheck.")
    def set_response(value):
        response.configure(state="normal");response.delete("1.0","end");response.insert("1.0",value);response.configure(state="disabled")
    def refresh():
        if action_busy or diagnostic_busy or session.active or not session.reap() or not fresh_capture.ready():return
        from hover_uia_calculator import candidate
        items[:]=[x for x in windows.list() if not bridge or view_only or candidate(x)];select["values"]=[f"{i.title}  ·  PID {i.pid}" for i in items];select.set("")
    def start():
        nonlocal last_seq
        i=select.current()
        if not 0<=i<len(items):status.set("Choose an exact window first.");return
        if bridge:
            from hover_uia_calculator import candidate
            if bridge.cancelled.is_set() or (not view_only and not candidate(items[i])):status.set("Bridge requires exact selected Calculator; no capture.");return
        if action_busy or diagnostic_busy or session.active or not session.reap() or not fresh_capture.ready():return
        try:
            session.start(items[i]);last_seq=0
            status.set("Live capture starting — selected window only, OS border requested.")
            select.configure(state="disabled");start_button.configure(state="disabled");refresh_button.configure(state="disabled")
        except CaptureError as e:status.set(str(e))
    def stop():
        nonlocal displayed,diagnostic_epoch,step_epoch,step_preview,action_candidate,action_epoch
        if bridge:bridge.stop()
        action_epoch+=1;action_candidate=None;action_gate.cancel()
        action_status.set("Action stop requested. An Invoke already dispatched cannot be undone; do not retry." if action_busy else "Calculator action stopped.")
        diagnostic_epoch+=1;step_epoch+=1;step_preview=None;step_status.set("Calculator step preview stopped.")
        live.stop();session.stop(defer=True);fresh_capture.revoke();displayed=None;preview.configure(image="",text="No preview");set_response("")
        status.set("Capture stop requested; waiting for native thread.")
        select.configure(state="disabled");start_button.configure(state="disabled");refresh_button.configure(state="disabled")
    def do_ask():
        nonlocal asking
        snap=session.latest();prompt=question.get().strip()
        if view_only and not vision_ready:return
        if bridge and not view_only and prompt.lower() not in ("press 7","calculator press 7"):return
        # Exact typed native-tool request is local and does NOT authorize
        # execution or call any model. A separate manual approval is required.
        if not view_only and prompt.lower() in ("press 7","calculator press 7"):
            set_response("Calculator step preview requested. Separate manual approval is required; no action yet.")
            preview_step();return
        if asking or inspecting or observing or live.enabled or snap is None or not prompt:
            status.set("Choose a live window and enter a question first.");return
        g,frame=snap;asking=True;ask_button.configure(state="disabled");set_response("Analyzing the selected window snapshot locally…")
        def run():
            try:
                snap_now=session.latest()
                if snap_now is None or snap_now[0]!=g or time.monotonic()-frame.timestamp>MAX_AGE:
                    raise CaptureError("Selected snapshot expired or capture was stopped.")
                value=ask_local(frame.jpeg,prompt,should_continue=lambda:session.active and session.generation==g and time.monotonic()-frame.timestamp<=MAX_AGE)
            except CaptureError as e:value=str(e)
            try:results.put_nowait((None,g,frame.sequence,value,True))
            except queue.Full:pass
        threading.Thread(target=run,daemon=True).start()
    def preflight_uia():
        nonlocal diagnostic_busy,diagnostic_epoch
        if view_only:return
        from hover_uia_calculator import candidate,preflight_calculator,WindowsReadOnlyUIA,Preflight
        i=select.current()
        if diagnostic_busy or session.active or not session.reap() or asking or inspecting or observing or not 0<=i<len(items) or not candidate(items[i]):
            set_response("Select the supported Calculator while not sharing; no capture needed.");return
        selected=items[i];diagnostic_busy=True;diagnostic_epoch+=1;ticket=diagnostic_epoch
        set_response("Within 3 seconds, manually focus the selected Calculator. Read-only metadata; no capture or input.")
        def begin():
            nonlocal diagnostic_busy
            if ticket!=diagnostic_epoch:
                diagnostic_busy=False;return
            def worker():
                try:
                    # Exact selection and foreground are checked before any UIA construction.
                    reader=None
                    def read(target,box,guard):
                        nonlocal reader
                        if not guard():return Preflight("scope changed or deadline")
                        reader=WindowsReadOnlyUIA()
                        return reader.preflight(target,box,guard)
                    with native_uia_thread():
                        result=preflight_calculator(selected,windows.identity,windows.foreground,windows.geometry,read,
                            cancelled=lambda:ticket!=diagnostic_epoch)
                    text=result.summary()
                except Exception:text=Preflight("adapter unavailable").summary()
                try:diagnostic_results.put_nowait((ticket,text))
                except queue.Full:pass
            threading.Thread(target=worker,daemon=True).start()
        root.after(3000,begin)
    def preview_step():
        nonlocal inspecting,step_epoch,step_preview,action_candidate
        if view_only:return
        from hover_uia_calculator import candidate,preview_calculator_fresh,WindowsReadOnlyUIA
        target=session.target;generation=session.generation
        if inspecting or asking or observing or live.enabled or not selected_fresh_lease(target,generation) or not fresh_capture.ready():
            step_status.set("Not ready: share the exact Calculator yourself, pause other analysis.");return
        inspecting=True;step_epoch+=1;ticket=step_epoch;step_preview=None;action_candidate=None
        step_status.set("Within 3 seconds focus the selected Calculator yourself. Fresh selected-HWND snapshots and UIA preview only; no action.")
        def begin():
            nonlocal inspecting
            if ticket!=step_epoch or not session.active or session.generation!=generation:
                inspecting=False;return
            def worker():
                try:
                    reader=None
                    def get_reader():
                        nonlocal reader
                        if reader is None:reader=WindowsReadOnlyUIA()
                        return reader
                    with native_uia_thread():
                        rect=windows.geometry(target.hwnd)
                        def scope():
                            return (ticket==step_epoch and selected_fresh_lease(target,generation) and
                                windows.identity(target.hwnd)==target and windows.foreground()==target.hwnd and
                                rect is not None and windows.geometry(target.hwnd)==rect)
                        if not scope():raise CaptureError("Fresh Calculator scope unavailable.")
                        phase=FreshPhase(generation,rect,fresh_observer(target,generation,rect),current_fresh,scope,time.monotonic()+6.0)
                        value=preview_calculator_fresh(target,phase,windows.identity,windows.foreground,windows.geometry,
                            lambda *args:get_reader().preflight(*args),lambda h:get_reader().read(h),lambda p:get_reader().process(p))
                    result=(ticket,generation,value,None)
                except CaptureError as e:result=(ticket,generation,None,str(e))
                except Exception:result=(ticket,generation,None,"Calculator preview unavailable; no action.")
                try:step_results.put_nowait(result)
                except queue.Full:pass
            threading.Thread(target=worker,daemon=True).start()
        root.after(3000,begin)
    def authorize_calculator_action():
        nonlocal action_busy,action_epoch,action_candidate,inspecting
        if view_only:return
        if (action_busy or asking or inspecting or observing or live.enabled or action_candidate is None
            or not session.active or not fresh_capture.ready()):
            action_status.set("No eligible selected Calculator proposal. Preview first.");return
        try:
            ticket=action_gate.authorize(action_candidate,confirmed=True,target=session.target,generation=session.generation)
            if bridge and not bridge.claim():
                action_gate.cancel();raise CaptureError("Bridge action permit unavailable or already consumed.")
        except CaptureError as exc:action_status.set(str(exc));return
        action_busy=True;inspecting=True;action_epoch+=1;epoch=action_epoch;action_candidate=None
        action_status.set("Authorized ONLY one press of 7 if the selected Calculator still shows 0. Within 3 seconds manually focus it, then do not move mouse or type. Two fresh stable frames and a final scope recheck required. Stop or takeover cancels.")
        def begin():
            nonlocal action_busy,inspecting
            if epoch!=action_epoch or not session.active or session.generation!=ticket.preview.snapshot.generation:
                action_gate.cancel();action_busy=False;inspecting=False;return
            def worker():
                from hover_calculator_action import ActionResult
                try:
                    # No construction or UIA access before exact focus/scope.
                    if (epoch!=action_epoch or not session.active or windows.foreground()!=ticket.preview.snapshot.target.hwnd
                        or windows.identity(ticket.preview.snapshot.target.hwnd)!=ticket.preview.snapshot.target):
                        action_gate.cancel();result=ActionResult('refused')
                    else:
                        with native_uia_thread():
                            adapter=WindowsCalculatorInvoke()
                            result=action_gate.run(ticket,latest=current_fresh,identity=windows.identity,
                                foreground=windows.foreground,geometry=windows.geometry,adapter=adapter,
                                input_stamp=adapter.input_stamp,cancelled=lambda:epoch!=action_epoch or not session.active or session.generation!=ticket.preview.snapshot.generation or (bridge is not None and not bridge.permit()),
                                fresh_observe=fresh_observer(ticket.preview.snapshot.target,ticket.preview.snapshot.generation,ticket.preview.snapshot.window_rect))
                except Exception:
                    action_gate.cancel();result=ActionResult('refused')
                try:action_results.put_nowait((epoch,result))
                except queue.Full:pass
            threading.Thread(target=worker,daemon=True).start()
        root.after(3000,begin)
    def inspect_uia():
        nonlocal inspecting
        if view_only:return
        from hover_uia_calculator import candidate,inspect_calculator,WindowsReadOnlyUIA
        target=session.target;snap=session.latest()
        if inspecting or asking or observing or live.enabled or snap is None or not candidate(target):
            status.set("Select and share the supported Calculator window first; pause other analysis.");return
        inspecting=True;g=snap[0];set_response("Checking two local Calculator controls, read-only…")
        def worker():
            try:
                with native_uia_thread():
                    reader=WindowsReadOnlyUIA()
                    value=inspect_calculator(target,session.latest,windows.identity,reader.read,reader.process,reader.geometry)
                result=(g,value,None)
            except CaptureError as exc:result=(g,None,str(exc))
            except Exception:result=(g,None,"UI Automation inspection unavailable; no action performed.")
            try:uia_results.put_nowait(result)
            except queue.Full:pass
        threading.Thread(target=worker,daemon=True).start()
    def inspect_visual():
        nonlocal observing
        if view_only:return
        snap=session.latest()
        if observing or inspecting or asking or live.enabled or snap is None:
            status.set("Select and share a window first; pause other analysis.");return
        observing=True;g=snap[0];target=session.target
        set_response("Checking selected view for visual change then stillness for 1.5s. No action or additional capture.")
        def worker():
            try:
                baseline=session.visual_sample(expected_generation=g,expected_target=target)
                if baseline is None or baseline.generation!=g:
                    raise ObservationError("No fresh geometry-bound preview")
                result=session.wait_visual_change(baseline)
                text={"changed-then-stable":"Visual change then stillness observed across distinct fresh frames.",
                      "changed-timeout":"Visual change observed, stillness not confirmed before deadline.",
                      "unchanged-timeout":"Visual change was not confirmed before deadline."}.get(result.state,
                      "Visual observation stopped or unavailable.")
                text+=f" {result.distinct_frames} later distinct frames. No semantic result or action verified."
            except Exception:
                text="Fresh visual observation unavailable. No action performed."
            try:visual_results.put_nowait((g,text))
            except queue.Full:pass
        threading.Thread(target=worker,daemon=True).start()
    def start_analysis():
        if (bridge and not view_only) or not vision_ready:return
        snap=session.latest()
        if asking or inspecting or observing or snap is None:
            status.set("Select a live window and wait for any previous analysis.");return
        try:
            live.start(snap[0],question.get());question.configure(state="disabled")
            set_response("Watch enabled. Changed frames will be analyzed locally; no audio or input control.")
        except CaptureError as e:status.set(str(e))
    def stop_analysis():
        live.stop();question.configure(state="normal");set_response("Live analysis stopped. Any outstanding local response will be discarded.")
    def submit_live(snap):
        nonlocal asking
        if asking or inspecting or observing:return
        job=live.next(snap)
        if job is None:return
        ticket,frame,prompt=job;asking=True
        def run():
            ok=False
            try:
                current=session.latest()
                if not live.enabled or live.epoch!=ticket[0] or current is None or current[0]!=ticket[1] or time.monotonic()-frame.timestamp>MAX_AGE:
                    raise CaptureError("Screen snapshot expired or live analysis stopped.")
                text=ask_local(frame.jpeg,prompt,require_ok=True,should_continue=lambda:live.enabled and live.epoch==ticket[0] and session.active and session.generation==ticket[1] and time.monotonic()-frame.timestamp<=MAX_AGE);ok=True
            except CaptureError as e:text=str(e)
            try:results.put_nowait((ticket,ticket[1],frame.sequence,text,ok))
            except queue.Full:pass
        threading.Thread(target=run,daemon=True).start()
    refresh_button=ttk.Button(controls,text="Refresh windows",command=refresh);refresh_button.pack(side="left")
    start_button=ttk.Button(controls,text="Start selected window",command=start);start_button.pack(side="left",padx=5)
    ttk.Button(controls,text="Stop capture",command=stop).pack(side="left")
    ask_button=ttk.Button(lower,text="Ask local vision" if view_only else "Ask / request Calculator preview (local)",command=do_ask);ask_button.pack(anchor="e")
    watch_controls=ttk.Frame(lower);watch_controls.pack(fill="x")
    watch_button=ttk.Button(watch_controls,text="Start local watch",command=start_analysis);watch_button.pack(side="left")
    unwatch_button=ttk.Button(watch_controls,text="Stop analysis",command=stop_analysis);unwatch_button.pack(side="left",padx=5)
    preflight_button=ttk.Button(controls,text="Calculator preflight (no capture)",command=preflight_uia);preflight_button.pack(side="left",padx=5)
    uia_button=ttk.Button(watch_controls,text="Inspect Calculator (read-only)",command=inspect_uia);uia_button.pack(side="left",padx=5)
    step_button=ttk.Button(lower,text="Preview Calculator step (read-only)",command=preview_step);step_button.pack(anchor="w",pady=4)
    if not view_only:ttk.Label(lower,textvariable=step_status,wraplength=700).pack(fill="x")
    action_button=ttk.Button(lower,text="Authorize one Calculator press 7",command=authorize_calculator_action,state="disabled")
    action_button.pack(anchor="w",pady=4)
    if not view_only:ttk.Label(lower,textvariable=action_status,wraplength=700).pack(fill="x")
    visual_button=ttk.Button(lower,text="Observe view change (read-only)",command=inspect_visual);visual_button.pack(anchor="w",pady=4)
    if view_only:
        for widget in (preflight_button,uia_button,step_button,action_button,visual_button):widget.pack_forget()
        # Remove read-only/action diagnostics labels from this viewing surface.
        # The callbacks below also reject view-only invocation.
    def close():
        nonlocal closing
        closing=True;stop()
    def tick():
        nonlocal displayed,last_seq,asking,inspecting,observing,diagnostic_busy,step_preview,action_candidate,action_busy,closing
        if bridge and bridge.cancelled.is_set() and not closing:
            closing=True;stop()
        snap=session.latest()
        if view_only and bridge:bridge.report_screen("live" if snap is not None else "waiting" if session.active else "off")
        shown=snap if snap is not None else current_fresh()
        if shown is not None:
            gen,frame=shown
            marker=(frame.source,frame.sequence)
            if marker!=last_seq or displayed is None:
                displayed=tk.PhotoImage(data=base64.b64encode(frame.png))
                preview.configure(image=displayed,text="");last_seq=marker
            if frame.source=="fresh-session":
                status.set(f"Fresh selected-window snapshot · observation {frame.session_id} · {frame.width}×{frame.height} · not a continuous stream")
            else:
                status.set(f"Live · selected window · {frame.sequence} received frames · {frame.width}×{frame.height} preview" + (" · local analysis enabled" if live.enabled else ""))
        elif session.active:
            displayed=None;preview.configure(image="",text="Waiting for a fresh frame")
        else:
            displayed=None;preview.configure(image="",text="No preview")
            if live.enabled:live.stop();set_response("");question.configure(state="normal")
            if session.reap():
                if closing and not action_busy:root.destroy();return
                select.configure(state="disabled" if diagnostic_busy or action_busy else "readonly");start_button.configure(state="disabled" if diagnostic_busy or action_busy or not fresh_capture.ready() else "normal");refresh_button.configure(state="disabled" if diagnostic_busy or action_busy or not fresh_capture.ready() else "normal")
                status.set(("Fresh capture termination unconfirmed; close this companion before another capture." if not fresh_capture.ready() else session.error or "Not sharing. No recording."))
        try:
            ticket,g,seq,text,ok=results.get_nowait();asking=False
            if ticket is None:
                if session.active and session.generation==g:
                    set_response(f"Snapshot {seq} (historical, not live):\n{text}")
            elif live.finish(ticket,session.generation if session.active else None):
                if ok:
                    set_response(f"Latest completed local analysis · snapshot {seq} (may lag live preview):\n{text}")
                else:
                    live.stop();question.configure(state="normal")
                    set_response(f"Local watch paused: {text}")
        except queue.Empty:pass
        try:
            g,value,error=uia_results.get_nowait();inspecting=False
            if session.active and session.generation==g:
                if error:set_response(error)
                else:
                    # Never label an old snapshot current. This is a historical,
                    # verified read, not a cursor action or live model inference.
                    set_response(f"Calculator snapshot {value.frame_sequence} (read-only): display {value.display}; one matching 7 button located. No action performed.")
        except queue.Empty:pass
        try:
            g,text=visual_results.get_nowait();observing=False
            if session.active and session.generation==g:set_response(text)
        except queue.Empty:pass
        try:
            ticket,text=diagnostic_results.get_nowait();diagnostic_busy=False
            if ticket==diagnostic_epoch and not session.active:set_response(text)
        except queue.Empty:pass
        from hover_uia_calculator import candidate,calculator_preview_current
        try:
            ticket,g,value,error=step_results.get_nowait();inspecting=False
            if ticket==step_epoch and session.active and session.generation==g:
                if value is not None and calculator_preview_current(value,current_fresh,windows.identity,windows.foreground,windows.geometry):
                    step_preview=value;action_candidate=value;step_status.set(value.summary());set_response(value.summary())
                    action_status.set("Observed 0. Review historical proposal and authorize ONE press 7 within 12 seconds. Fresh focused re-observation required.")
                else:step_preview=None;step_status.set(error or "Calculator preview expired or changed; no action.")
        except queue.Empty:pass
        if step_preview is not None and not calculator_preview_current(step_preview,current_fresh,windows.identity,windows.foreground,windows.geometry):
            step_preview=None;step_status.set("Calculator preview expired or changed; no action. Request a fresh preview.")
        try:
            epoch,result=action_results.get_nowait();action_busy=False;inspecting=False
            if epoch==action_epoch:
                action_status.set(result.summary());set_response(result.summary())
                if bridge:
                    reported=bridge.receipt(result.receipt());action_status.set(result.summary()+(" Native report sent to Hover." if reported else " Bridge result not accepted."));closing=True;stop()
            elif result.dispatch_started:
                action_status.set("Stopped after possible Calculator dispatch; outcome unverified. Do not retry.")
        except queue.Empty:pass
        if action_candidate is not None:
            candidate_snap=action_candidate.snapshot
            if (not session.active or session.target!=candidate_snap.target or session.generation!=candidate_snap.generation
                or not 0<=time.monotonic()-candidate_snap.captured_at<=APPROVAL_AGE):
                action_candidate=None
        action_button.configure(state="normal" if action_candidate is not None and fresh_capture.ready() and not action_busy and not inspecting and not asking and not observing and not live.enabled else "disabled")
        index=select.current()
        preflight_button.configure(state="normal" if not action_busy and not diagnostic_busy and not session.active and session.control is None and 0<=index<len(items) and candidate(items[index]) else "disabled")
        ready=snap is not None and not asking and not inspecting and not observing and not live.enabled
        uia_button.configure(state="normal" if ready and candidate(session.target) else "disabled")
        step_button.configure(state="normal" if selected_fresh_lease(session.target,session.generation) and fresh_capture.ready() and not asking and not inspecting and not observing and not live.enabled else "disabled")
        visual_button.configure(state="normal" if ready and snap[1].window_rect is not None else "disabled")
        submit_live(snap)
        ask_button.configure(state="normal" if ready and vision_ready and (not bridge or view_only) else "disabled")
        watch_button.configure(state="normal" if ready and vision_ready and (not bridge or view_only) else "disabled")
        unwatch_button.configure(state="normal" if live.enabled else "disabled")
        if not live.enabled:question.configure(state="disabled" if bridge and (not view_only or not vision_ready) else "normal")
        root.after(75,tick)
    root.protocol("WM_DELETE_WINDOW",close);root.bind("<Escape>",lambda _:stop());refresh();root.after(75,tick);root.mainloop()
    return 0

if __name__=="__main__":raise SystemExit(main())
