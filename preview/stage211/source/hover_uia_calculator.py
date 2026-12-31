"""Read-only Calculator UI Automation grounding for an expressly selected window.

This module does not launch a program, inject input, invoke controls, send data
to a model, enumerate arbitrary text or retain a screenshot. The only supported
candidate is the English Windows 10/11 packaged Calculator. Unsupported
platforms, dependencies, window identities and ambiguous controls fail closed.
"""
from dataclasses import dataclass
import ctypes
import hashlib
from importlib.metadata import version, PackageNotFoundError
import re
import sys
import time
from pathlib import PureWindowsPath

from hover_capture_types import WindowIdentity, PreviewFrame, CaptureError
from hover_dpi_context import require_physical_dpi

UIA_VERSION = "0.6.9"
MAX_FRAME_AGE=1.0
PACKAGE=re.compile(r"Microsoft\.WindowsCalculator_[0-9.]+_(?:x64|arm64|x86|neutral)__(?:8wekyb3d8bbwe)",re.I)
CALC_FAMILY="Microsoft.WindowsCalculator_8wekyb3d8bbwe"
FRAME_ID="ApplicationFrameWindow"
ALLOWED_RESULTS={"0","Display is 0","7","Display is 7"}

@dataclass(frozen=True)
class Element:
    auto_id:str
    control_type:str
    pid:int
    runtime_id:tuple
    rect:tuple
    name:str
    visible:bool
    enabled:bool

@dataclass(frozen=True)
class Snapshot:
    target:WindowIdentity
    generation:int
    frame_sequence:int
    frame_digest:str
    frame_at:float
    captured_at:float
    calculator_pid:int
    born:int
    display:str
    button_runtime_id:tuple
    result_runtime_id:tuple
    button_rect:tuple
    result_rect:tuple
    window_rect:tuple
    frame_source:str="stream"
    session_id:int=0
    native_stamp:int|None=None

def trusted_calculator(path,program_files):
    """Only an exact system packaged calculator path, never a title alone."""
    try:
        p=PureWindowsPath(path)
        root=PureWindowsPath(program_files)/"WindowsApps"
        rel=p.relative_to(root)
        return (p.is_absolute() and root.is_absolute() and len(rel.parts)==2 and
                PACKAGE.fullmatch(rel.parts[0]) is not None and
                rel.parts[1].casefold()=="calculatorapp.exe")
    except (ValueError,TypeError):return False

def valid_rect(rect):
    return type(rect) is tuple and len(rect)==4 and all(type(x) is int and abs(x)<=100000 for x in rect) and rect[0]<rect[2] and rect[1]<rect[3]

def within(inner,outer):
    return valid_rect(inner) and valid_rect(outer) and outer[0]<=inner[0]<inner[2]<=outer[2] and outer[1]<=inner[1]<inner[3]<=outer[3]

def valid_id(value):
    return isinstance(value,tuple) and 1<=len(value)<=32 and all(type(x) is int for x in value)

def candidate(target):
    return isinstance(target,WindowIdentity) and target.title=="Calculator" and target.hwnd>0 and target.pid>0 and target.born>0 and target.class_name in (FRAME_ID,"Windows.UI.Core.CoreWindow")

def validate_controls(target,box,button,result,process):
    """Shared exact two-control, package, bounds and process proof."""
    if (not isinstance(button,Element) or not isinstance(result,Element) or
        button.auto_id!="num7Button" or button.control_type!="Button" or
        result.auto_id!="CalculatorResults" or result.control_type!="Text" or
        button.name not in ("7","Seven") or result.name not in ALLOWED_RESULTS or
        button.pid!=result.pid or button.pid<=0 or
        not button.visible or not result.visible or not button.enabled or
        not valid_id(button.runtime_id) or not valid_id(result.runtime_id) or
        button.runtime_id==result.runtime_id or
        not within(button.rect,box) or not within(result.rect,box)):
        raise CaptureError("Calculator controls are unavailable, unsupported, or ambiguous.")
    proof=process(button.pid)
    if proof is None:raise CaptureError("Microsoft Calculator package identity unavailable.")
    path,born,family,program_files=proof
    if (not trusted_calculator(path,program_files) or family!=CALC_FAMILY or type(born) is not int or born<=0 or
        (target.pid==button.pid and target.born!=born)):
        raise CaptureError("Microsoft Calculator package identity could not be verified.")
    return proof

def inspect_calculator(target,latest,identity,read,process,geometry,clock=time.monotonic):
    """Read two fixed elements, bracket with current WGC frames and scope checks.
    No arbitrary user/model selector is accepted. Return only 0/7 or refuse;
    other Calculator text is not returned, including arbitrary history.
    """
    if not candidate(target) or identity(target.hwnd)!=target:
        raise CaptureError("Select the supported English Windows Calculator window.")
    start=clock()
    first=latest()
    if first is None:raise CaptureError("No fresh selected-window frame.")
    gen,frame=first
    if not isinstance(frame,PreviewFrame) or not 0<=start-frame.timestamp<=MAX_FRAME_AGE:
        raise CaptureError("Selected-window frame too old.")
    if not isinstance(frame.jpeg,bytes) or not frame.jpeg or len(frame.jpeg)>400000:
        raise CaptureError("Selected-window frame invalid.")
    box=geometry(target.hwnd)
    if not valid_rect(box):raise CaptureError("Window bounds unavailable.")
    button,result=read(target.hwnd)
    proof=validate_controls(target,box,button,result,process)
    born=proof[1]
    # Recheck the exact same two controls and package after the observation.
    if identity(target.hwnd)!=target or geometry(target.hwnd)!=box or read(target.hwnd)!=(button,result) or process(button.pid)!=proof:
        raise CaptureError("Calculator changed while inspecting; try again.")
    current=latest();now=clock()
    if (current is None or current[0]!=gen or not isinstance(current[1],PreviewFrame) or
        not 0<=now-start<=MAX_FRAME_AGE or not 0<=now-current[1].timestamp<=MAX_FRAME_AGE or
        current[1].sequence<frame.sequence or current[1].width!=frame.width or current[1].height!=frame.height or
        current[1].window_rect!=frame.window_rect or current[1].jpeg!=frame.jpeg or
        (current[1].sequence==frame.sequence and current[1]!=frame) or
        (current[1].sequence>frame.sequence and current[1].timestamp<=frame.timestamp) or
        identity(target.hwnd)!=target or geometry(target.hwnd)!=box):
        raise CaptureError("Selected screen changed or stopped; no current result.")
    return Snapshot(target,gen,current[1].sequence,hashlib.sha256(current[1].jpeg).hexdigest(),
        current[1].timestamp,now,button.pid,born,result.name[-1],button.runtime_id,result.runtime_id,button.rect,result.rect,box,
        current[1].source,current[1].session_id,current[1].native_stamp)

@dataclass(frozen=True)
class Preflight:
    reason:str
    nodes:int=0
    buttons:int=0
    results:int=0
    def summary(self):
        return (f"Calculator preflight (read-only): {self.reason}; "
                f"metadata nodes {self.nodes}, exact 7 buttons {self.buttons}, exact result controls {self.results}. "
                "No capture, text values, or action; native suitability not established.")

def preflight_calculator(target,identity,foreground,geometry,read_metadata,cancelled=lambda:False,clock=time.monotonic):
    """Strict no-capture preflight; report fixed reason/counts, never names or IDs."""
    try:
        if not candidate(target) or identity(target.hwnd)!=target:return Preflight("selected identity unavailable")
        if foreground()!=target.hwnd:return Preflight("selected window not focused")
        box=geometry(target.hwnd)
        if not valid_rect(box):return Preflight("selected geometry unavailable")
        started=clock()
        def guard():
            return (not cancelled() and 0<=clock()-started<=1.0 and
                    foreground()==target.hwnd and identity(target.hwnd)==target and geometry(target.hwnd)==box)
        if not guard():return Preflight("scope changed or deadline")
        result=read_metadata(target,box,guard)
        if not guard():return Preflight("scope changed or deadline")
        if type(result) is not Preflight:return Preflight("adapter unavailable")
        return result
    except Exception:return Preflight("adapter unavailable")

@dataclass(frozen=True)
class CalculatorStepPreview:
    snapshot:Snapshot
    expires_at:float
    dimensions:tuple
    # This is descriptive evidence only, deliberately not an executable action.
    def summary(self):
        return ("Preview only · selected Calculator UIA + fresh selected-window frame. "
                "Observed display 0; proposed next step: press 7 (num7Button); expected display 7, not observed. "
                "No input or execution during preview. One fixed experimental action requires separate consent, fresh re-observation and Windows validation.")

def calculator_preview_current(preview,latest,identity,foreground,geometry,cancelled=lambda:False,clock=time.monotonic):
    try:
        if type(preview) is not CalculatorStepPreview or cancelled():return False
        snap=preview.snapshot;now=clock();current=latest()
        if (current is None or current[0]!=snap.generation or not isinstance(current[1],PreviewFrame) or
            not snap.captured_at<=now<preview.expires_at or not 0<=now-current[1].timestamp<=MAX_FRAME_AGE or
            current[1].source!=snap.frame_source or
            (snap.frame_source=="fresh-session" and (current[1].session_id<snap.session_id or
                type(current[1].native_stamp) is not int or type(snap.native_stamp) is not int or
                (current[1].session_id==snap.session_id and current[1].native_stamp!=snap.native_stamp) or
                (current[1].session_id>snap.session_id and current[1].native_stamp<=snap.native_stamp))) or
            current[1].sequence<snap.frame_sequence or
            (current[1].sequence==snap.frame_sequence and current[1].timestamp!=snap.frame_at) or
            (current[1].sequence>snap.frame_sequence and current[1].timestamp<=snap.frame_at) or
            (current[1].width,current[1].height)!=preview.dimensions or current[1].window_rect!=snap.window_rect or
            hashlib.sha256(current[1].jpeg).hexdigest()!=snap.frame_digest or
            identity(snap.target.hwnd)!=snap.target or foreground()!=snap.target.hwnd or
            geometry(snap.target.hwnd)!=snap.window_rect or cancelled()):return False
        return True
    except Exception:return False

def preview_calculator_step(target,generation,latest,identity,foreground,geometry,metadata,read,process,
                            cancelled=lambda:False,clock=time.monotonic):
    """Only existing selected capture; no input action, no launch, no model."""
    started=clock()
    try:
        if not candidate(target) or identity(target.hwnd)!=target:
            raise CaptureError("Selected Calculator identity unavailable.")
        box=geometry(target.hwnd)
        def guard():
            return (not cancelled() and 0<=clock()-started<=MAX_FRAME_AGE and valid_rect(box) and
                    identity(target.hwnd)==target and foreground()==target.hwnd and geometry(target.hwnd)==box)
        dimensions=None
        def scoped_latest():
            if not guard():return None
            current=latest()
            if (current is None or current[0]!=generation or not isinstance(current[1],PreviewFrame) or
                current[1].window_rect!=box or (dimensions is not None and (current[1].width,current[1].height)!=dimensions) or
                not 0<=clock()-current[1].timestamp<=MAX_FRAME_AGE):return None
            return current
        initial=scoped_latest()
        if initial is None:raise CaptureError("Fresh focused selected Calculator frame and geometry required.")
        dimensions=(initial[1].width,initial[1].height)
        report=metadata(target,box,guard)
        if (type(report) is not Preflight or report.reason!="unique scoped metadata found; values not inspected" or
            report.buttons!=1 or report.results!=1):
            raise CaptureError("Exact Calculator preflight not ready; run the no-capture diagnostic first.")
        def scoped_read(hwnd):
            if hwnd!=target.hwnd or not guard():raise CaptureError("Calculator scope changed or stopped.")
            out=read(hwnd)
            if not guard():raise CaptureError("Calculator scope changed or stopped.")
            return out
        def scoped_process(pid):
            if not guard():raise CaptureError("Calculator scope changed or stopped.")
            out=process(pid)
            if not guard():raise CaptureError("Calculator scope changed or stopped.")
            return out
        snap=inspect_calculator(target,scoped_latest,identity,scoped_read,scoped_process,geometry,clock)
        if snap.display!="0":raise CaptureError("Preview requires observed display 0; no step proposed.")
        if not guard():raise CaptureError("Calculator scope changed or stopped.")
        frame=scoped_latest()
        if frame is None:raise CaptureError("Calculator frame unavailable.")
        preview=CalculatorStepPreview(snap,clock()+2.0,dimensions)
        if not calculator_preview_current(preview,latest,identity,foreground,geometry,cancelled,clock):
            raise CaptureError("Fresh Calculator preview expired or changed.")
        return preview
    except CaptureError:raise
    except Exception:raise CaptureError("Calculator preview unavailable; no input or action.") from None

def inspect_calculator_fresh(target,phase,identity,read,process,geometry):
    """Two independent semantic reads with fresh WGC observations at each boundary.

    Each read must finish within the 1-second image freshness limit; a slower
    multi-phase workflow does not authorize an older image. No silent retry.
    """
    if not candidate(target) or identity(target.hwnd)!=target or not phase.scope():
        raise CaptureError("Fresh Calculator scope unavailable.")
    initial=phase.current();box=geometry(target.hwnd)
    if initial is None or box!=phase.rect or not valid_rect(box):
        raise CaptureError("Fresh focused Calculator observation required.")
    button,result=read(target.hwnd)
    proof=validate_controls(target,box,button,result,process)
    if phase.current() is None or identity(target.hwnd)!=target or geometry(target.hwnd)!=box:
        raise CaptureError("First UIA observation expired or changed.")
    phase.take(same=True)
    if phase.current() is None:raise CaptureError("Second observation unavailable.")
    second=read(target.hwnd);proof2=process(button.pid)
    if (second!=(button,result) or proof2!=proof or phase.current() is None or
        identity(target.hwnd)!=target or geometry(target.hwnd)!=box):
        raise CaptureError("Second UIA observation expired or changed.")
    frame=phase.take(same=True)
    if phase.current()!=frame or not phase.scope():raise CaptureError("Fresh final observation stopped.")
    return Snapshot(target,phase.generation,frame.sequence,hashlib.sha256(frame.jpeg).hexdigest(),
        frame.timestamp,phase.clock(),button.pid,proof[1],result.name[-1],button.runtime_id,result.runtime_id,
        button.rect,result.rect,box,frame.source,frame.session_id,frame.native_stamp)

def preview_calculator_fresh(target,phase,identity,foreground,geometry,metadata,read,process):
    """Exact independent-session preview, read-only, only for approved selection."""
    if (not candidate(target) or not phase.scope() or identity(target.hwnd)!=target or foreground()!=target.hwnd
        or geometry(target.hwnd)!=phase.rect):raise CaptureError("Fresh Calculator selection unavailable.")
    phase.pair()
    report=metadata(target,phase.rect,lambda:phase.current() is not None)
    if (type(report) is not Preflight or report.reason!="unique scoped metadata found; values not inspected" or
        report.buttons!=1 or report.results!=1 or phase.current() is None):
        raise CaptureError("Exact Calculator metadata did not settle.")
    phase.take(same=True)
    snap=inspect_calculator_fresh(target,phase,identity,read,process,geometry)
    if snap.display!="0" or phase.current() is None:raise CaptureError("Preview requires observed display 0.")
    return CalculatorStepPreview(snap,phase.clock()+2.0,phase.dimensions)

class WindowsReadOnlyUIA:
    """Pinned UIA adapter; actual native runtime is still to be verified."""
    def __init__(self):
        if sys.platform!="win32":raise CaptureError("UI Automation inspection is Windows-only.")
        require_physical_dpi()
        try:
            if version("pywinauto")!=UIA_VERSION:raise CaptureError("Requires reviewed pywinauto 0.6.9.")
            from pywinauto import Desktop
        except (ImportError,PackageNotFoundError) as e:
            raise CaptureError("Optional reviewed pywinauto 0.6.9 dependency is not installed.") from None
        from ctypes import wintypes as w
        require_physical_dpi()
        self.w=w;self.desktop=Desktop(backend="uia")
        require_physical_dpi();self._dpi_check=require_physical_dpi
        self.k=ctypes.WinDLL("kernel32",use_last_error=True);self.u=ctypes.WinDLL("user32",use_last_error=True)
        self.k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];self.k.OpenProcess.restype=w.HANDLE
        self.k.CloseHandle.argtypes=[w.HANDLE]
        self.k.GetProcessTimes.argtypes=[w.HANDLE,*([ctypes.POINTER(w.FILETIME)]*4)]
        self.k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
        self.k.GetPackageFamilyName.argtypes=[w.HANDLE,ctypes.POINTER(ctypes.c_uint32),w.LPWSTR];self.k.GetPackageFamilyName.restype=ctypes.c_long
        self.u.GetWindowRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)]
    def process(self,pid):
        import os
        k,w=self.k,self.w
        root=os.environ.get("ProgramFiles","")
        h=k.OpenProcess(0x1000,False,pid)
        if not h:return None
        try:
            created,exited,kernel,user=(w.FILETIME() for _ in range(4))
            if not k.GetProcessTimes(h,ctypes.byref(created),ctypes.byref(exited),ctypes.byref(kernel),ctypes.byref(user)):return None
            born=created.dwHighDateTime<<32|created.dwLowDateTime
            path=ctypes.create_unicode_buffer(32768);length=w.DWORD(len(path))
            if not k.QueryFullProcessImageNameW(h,0,path,ctypes.byref(length)):return None
            size=ctypes.c_uint32(256);family=ctypes.create_unicode_buffer(size.value)
            if k.GetPackageFamilyName(h,ctypes.byref(size),family)!=0:return None
            return path.value,born,family.value,root
        finally:k.CloseHandle(h)
    def geometry(self,hwnd):
        if getattr(self,"_dpi_check",None):self._dpi_check()
        r=self.w.RECT()
        if not self.u.GetWindowRect(hwnd,ctypes.byref(r)):raise CaptureError("Window bounds unavailable.")
        return (r.left,r.top,r.right,r.bottom)
    def preflight(self,target,box,guard):
        """Direct-child incremental metadata only, capped at 256 nodes/depth 12.
        Native COM calls individually may block; no hard native deadline claim.
        """
        nodes=0;hits=[[],[]]
        def verdict(reason):return Preflight(reason,nodes,len(hits[0]),len(hits[1]))
        try:
            if getattr(self,"_dpi_check",None):self._dpi_check()
            if not guard():return verdict("scope changed or deadline")
            root=self.desktop.window(handle=target.hwnd).wrapper_object().element_info
            if not guard():return verdict("scope changed or deadline")
            if root.handle!=target.hwnd or root.process_id!=target.pid:return verdict("UIA root identity mismatch")
            stack=[(iter(root.iter_children()),1)]
            while stack:
                if not guard():return verdict("scope changed or deadline")
                it,depth=stack[-1]
                try:info=next(it)
                except StopIteration:stack.pop();continue
                if not guard():return verdict("scope changed or deadline")
                if nodes>=256:return verdict("metadata node limit reached")
                nodes+=1
                kind=info.control_type
                if kind in ("Button","Text"):
                    aid=info.automation_id
                    if aid=="num7Button" and kind=="Button":hits[0].append(info)
                    elif aid=="CalculatorResults" and kind=="Text":hits[1].append(info)
                if depth<12:stack.append((iter(info.iter_children()),depth+1))
                else:return verdict("metadata depth limit reached")
            if len(hits[0])!=1 or len(hits[1])!=1:return verdict("exact control missing or ambiguous")
            verified=[]
            for info in (hits[0][0],hits[1][0]):
                if not guard():return verdict("scope changed or deadline")
                pid=info.process_id
                if type(pid) is not int or pid<=0:return verdict("control process unavailable")
                proof=self.process(pid)
                if (proof is None or not trusted_calculator(proof[0],proof[3]) or proof[2]!=CALC_FAMILY or
                    type(proof[1]) is not int or proof[1]<=0 or (pid==target.pid and proof[1]!=target.born)):
                    return verdict("control package or birth unverified")
                r=info.rectangle
                if not within((r.left,r.top,r.right,r.bottom),box):return verdict("control geometry outside window")
                runtime=tuple(info.runtime_id)
                if not valid_id(runtime) or not info.visible:return verdict("control runtime identity or visibility unverified")
                verified.append((pid,proof,runtime))
            if not hits[0][0].enabled:return verdict("button disabled")
            if verified[0][:2]!=verified[1][:2] or verified[0][2]==verified[1][2]:return verdict("control identity mismatch")
            if any(self.process(pid)!=proof for pid,proof,_ in verified):return verdict("control process changed")
            if not guard():return verdict("scope changed or deadline")
            return verdict("unique scoped metadata found; values not inspected")
        except Exception:return verdict("UIA provider unavailable")

    def read(self,hwnd):
        # Strict exact handle, exact two IDs/types and depth. Do not enumerate
        # names/content of any other controls. No click/invoke method is exposed.
        if getattr(self,"_dpi_check",None):self._dpi_check()
        root=self.desktop.window(handle=hwnd).wrapper_object()
        def one(auto_id,kind):
            # pywinauto 0.6.9 descendants() condition does not accept
            # auto_id. Filter only matching control types by exact ID locally.
            nodes=root.descendants(control_type=kind,depth=12)
            if len(nodes)>256:raise CaptureError("Calculator subtree exceeds inspection limit.")
            hits=[c for c in nodes if c.element_info.automation_id==auto_id]
            if len(hits)!=1:raise CaptureError("Expected one exact Calculator control.")
            c=hits[0];info=c.element_info;r=c.rectangle()
            proof=self.process(info.process_id)
            if proof is None or not trusted_calculator(proof[0],proof[3]) or proof[2]!=CALC_FAMILY:
                raise CaptureError("Calculator control package not verified.")
            if info.automation_id!=auto_id or info.control_type!=kind:
                raise CaptureError("Calculator control identity changed.")
            return Element(info.automation_id,info.control_type,info.process_id,tuple(info.runtime_id),
                (r.left,r.top,r.right,r.bottom),info.name,c.is_visible(),c.is_enabled())
        return one("num7Button","Button"),one("CalculatorResults","Text")
