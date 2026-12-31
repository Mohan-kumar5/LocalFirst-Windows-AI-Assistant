"""One explicitly authorized fixed Calculator action, no generic input.
Native UIA Invoke is distinct from an independently observed result. No
coordinates, arbitrary selectors, keyboard injection or clipboard allowed.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import ctypes
import hashlib
import math
import secrets
import sys
import threading
import time

from hover_capture_types import PreviewFrame,CaptureError
from hover_uia_calculator import (CalculatorStepPreview,WindowsReadOnlyUIA,Element,
    candidate,valid_rect,within,valid_id,trusted_calculator,CALC_FAMILY,
    calculator_preview_current,preview_calculator_step,inspect_calculator,MAX_FRAME_AGE,
    preview_calculator_fresh,inspect_calculator_fresh)
from hover_fresh_capture import FreshPhase

@contextmanager
def native_uia_thread():
    # Explicit COM apartment for the worker; no UIA objects cross threads.
    if sys.platform!='win32':raise CaptureError('Native UI Automation is Windows-only.')
    dll=ctypes.WinDLL('ole32')
    dll.CoInitializeEx.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
    dll.CoInitializeEx.restype=ctypes.c_long
    dll.CoUninitialize.argtypes=[];dll.CoUninitialize.restype=None
    if dll.CoInitializeEx(None,0) not in (0,1):
        raise CaptureError('Native UIA worker COM apartment unavailable.')
    try:yield
    finally:dll.CoUninitialize()

APPROVAL_AGE=12.0
ARM_TTL=7.0
FRESH_ARM_TTL=13.0  # focus delay + independent bounded phases, never stale-image grace
FRESH_VERIFY_TTL=4.0
VERIFY_TTL=2.0
SETTLE_TTL=.8
SETTLE_POLL=.05
SETTLE_MIN=.04

@dataclass(frozen=True)
class Permission:
    nonce:str
    preview:CalculatorStepPreview
    epoch:int
    expires:float

@dataclass(frozen=True)
class ActionResult:
    state:str
    dispatch_started:bool=False
    before_sequence:int|None=None
    after_sequence:int|None=None
    display:str|None=None
    def summary(self):
        if self.state=='observed':
            return ('Calculator action: one UIA Invoke dispatched. Fresh independent UIA readback after two distinct stable changed frames observed display 7; '
                    'selected window and frame changed. Do not repeat.')
        if self.dispatch_started:
            return 'Calculator action outcome unverified or interrupted. Do not retry or assume the result.'
        return 'Calculator action refused or cancelled before dispatch. No input performed.'
    def receipt(self):
        # For future authenticated chat handoff, not peer-authenticated proof.
        return {'schema':'hover.calculator-action.v1','action':'calculator.press7',
                'state':self.state,'dispatch_started':self.dispatch_started,
                'before_sequence':self.before_sequence,'after_sequence':self.after_sequence,
                'observed_display':self.display,'evidence_source':'native-selected-window-local-report',
                'server_verified':False}

def stable_target(a,b):
    return (a.target,a.generation,a.calculator_pid,a.born,a.button_runtime_id,
            a.result_runtime_id,a.button_rect,a.result_rect,a.window_rect)==(
            b.target,b.generation,b.calculator_pid,b.born,b.button_runtime_id,
            b.result_runtime_id,b.button_rect,b.result_rect,b.window_rect)

class OneShotCalculator:
    """Memory-only consent; no dispatch from preview or a model."""
    def __init__(self,clock=time.monotonic,sleep=time.sleep):
        self.clock=clock;self.sleep=sleep;self.lock=threading.Lock()
        self.epoch=0;self.ticket=None;self.running=False
    def cancel(self):
        with self.lock:self.epoch+=1;self.ticket=None
    def authorize(self,preview,*,confirmed,target,generation):
        # Manual focus changes when clicking our own consent button. A
        # historical preview may authorize only the exact fixed step; actual
        # action MUST use fresh focused re-observation of same target.
        with self.lock:
            if (confirmed is not True or self.running or self.ticket is not None or
                type(preview) is not CalculatorStepPreview or not candidate(target) or
                preview.snapshot.target!=target or preview.snapshot.generation!=generation or
                preview.snapshot.display!='0' or not 0<=self.clock()-preview.snapshot.captured_at<=APPROVAL_AGE):
                raise CaptureError('No current scoped Calculator proposal to authorize.')
            ticket=Permission(secrets.token_hex(16),preview,self.epoch,self.clock()+(FRESH_ARM_TTL if preview.snapshot.frame_source=="fresh-session" else ARM_TTL))
            self.ticket=ticket;return ticket
    def run(self,ticket,*,latest,identity,foreground,geometry,adapter,input_stamp,cancelled=lambda:False,fresh_observe=None):
        with self.lock:
            if self.running or self.ticket is not ticket or type(ticket) is not Permission:
                return ActionResult('refused')
            self.ticket=None;self.running=True
        dispatched=False;before=None;fresh=None
        target=ticket.preview.snapshot.target;generation=ticket.preview.snapshot.generation
        try:
            if ticket.preview.snapshot.frame_source=="fresh-session":
                if fresh_observe is None:return ActionResult("refused")
                return self._run_fresh(ticket,latest,identity,foreground,geometry,adapter,input_stamp,cancelled,fresh_observe)
            if fresh_observe is not None:return ActionResult("refused")
            initial_input=input_stamp()
            if initial_input is None:return ActionResult('refused')
            last=None
            def epoch_ok():
                with self.lock:unchanged=ticket.epoch==self.epoch
                return unchanged and not cancelled() and self.clock()<ticket.expires
            def scoped_frame():
                nonlocal last
                if not epoch_ok():return None
                # Revalidate selected identity, focus and geometry immediately
                # around the newest locally available observation.
                if input_stamp()!=initial_input or foreground()!=target.hwnd or identity(target.hwnd)!=target or geometry(target.hwnd)!=ticket.preview.snapshot.window_rect:return None
                current=latest()
                if current is None or current[0]!=generation or not isinstance(current[1],PreviewFrame):return None
                frame=current[1]
                if (type(frame.sequence) is not int or frame.sequence<=0 or type(frame.timestamp) not in (int,float) or not math.isfinite(frame.timestamp)
                    or frame.window_rect!=ticket.preview.snapshot.window_rect or (frame.width,frame.height)!=ticket.preview.dimensions
                    or type(frame.jpeg) is not bytes or not 0<len(frame.jpeg)<=400000 or not 0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE):return None
                if last is not None:
                    if frame.sequence<last.sequence or (frame.sequence==last.sequence and frame!=last) or (frame.sequence>last.sequence and frame.timestamp<=last.timestamp):return None
                if not epoch_ok() or input_stamp()!=initial_input or foreground()!=target.hwnd or identity(target.hwnd)!=target or geometry(target.hwnd)!=frame.window_rect:return None
                # Neither an intervening publication nor age accrued during
                # potentially slow permit/identity calls may authorize input.
                newest=latest()
                if newest is None or newest!=(generation,frame) or not 0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE:return None
                with self.lock:
                    if ticket.epoch!=self.epoch:return None
                if self.clock()>=ticket.expires:return None
                last=frame
                return current
            def guard():return scoped_frame() is not None
            def digest(frame):return hashlib.sha256(frame.jpeg).hexdigest()
            def settle(*,base_sequence,base_stamp,deadline,changed_from=None):
                first=None
                for _ in range(40):
                    if self.clock()>=deadline:return None
                    current=scoped_frame()
                    if current is None:return None
                    frame=current[1]
                    if frame.sequence>base_sequence and frame.timestamp>base_stamp and (changed_from is None or digest(frame)!=changed_from):
                        if first is None:first=frame
                        elif frame.sequence>first.sequence:
                            # No reset or blind retry on drift during this bounded
                            # experimental action. Wait for two distinct identical
                            # selected-frame observations before semantic read.
                            if digest(frame)!=digest(first):return None
                            if frame.timestamp-first.timestamp>=SETTLE_MIN:
                                again=scoped_frame()
                                if again is None or digest(again[1])!=digest(frame) or self.clock()>=deadline:return None
                                return again[1]
                    elif first is not None:return None
                    left=deadline-self.clock()
                    if left<=0:return None
                    self.sleep(min(SETTLE_POLL,left))
                return None
            approved=ticket.preview.snapshot
            settled=settle(base_sequence=approved.frame_sequence,base_stamp=approved.frame_at,deadline=min(ticket.expires,self.clock()+SETTLE_TTL))
            if settled is None:return ActionResult('refused')
            settled_hash=digest(settled)
            def pre_latest():
                current=scoped_frame()
                return current if current is not None and current[1].sequence>=settled.sequence and digest(current[1])==settled_hash else None
            fresh=preview_calculator_step(target,generation,pre_latest,identity,foreground,geometry,
                adapter.preflight,adapter.read,adapter.process,cancelled=lambda:pre_latest() is None,clock=self.clock)
            before=fresh.snapshot
            if not stable_target(before,approved) or before.display!='0' or before.frame_sequence<settled.sequence or before.frame_digest!=settled_hash:
                return ActionResult('refused')
            def before_guard():
                return (pre_latest() is not None and calculator_preview_current(fresh,pre_latest,identity,foreground,geometry,clock=self.clock)
                    and pre_latest() is not None)
            def commit():
                nonlocal dispatched
                if dispatched or not before_guard():return False
                with self.lock:
                    if dispatched or ticket.epoch!=self.epoch:return False
                    dispatched=True
                return True
            if not before_guard():return ActionResult('refused')
            adapter.invoke7(before,before_guard,commit)
            if not dispatched:return ActionResult('refused')
            deadline=min(ticket.expires,self.clock()+VERIFY_TTL)
            post=settle(base_sequence=before.frame_sequence,base_stamp=before.frame_at,deadline=deadline,changed_from=before.frame_digest)
            if post is not None:
                post_hash=digest(post)
                def post_latest():
                    current=scoped_frame()
                    return current if (current is not None and current[1].sequence>=post.sequence and digest(current[1])==post_hash and self.clock()<deadline) else None
                def post_read(hwnd):
                    if hwnd!=target.hwnd or post_latest() is None:raise CaptureError('Postcondition scope stopped.')
                    value=adapter.read(hwnd)
                    if post_latest() is None:raise CaptureError('Postcondition scope stopped.')
                    return value
                def post_process(pid):
                    if post_latest() is None:raise CaptureError('Postcondition scope stopped.')
                    value=adapter.process(pid)
                    if post_latest() is None:raise CaptureError('Postcondition scope stopped.')
                    return value
                after=inspect_calculator(target,post_latest,identity,post_read,post_process,geometry,clock=self.clock)
                if (post_latest() is not None and stable_target(before,after) and after.display=='7'
                    and after.frame_sequence>=post.sequence and after.frame_at>before.frame_at and after.frame_digest==post_hash
                    and after.frame_digest!=before.frame_digest and epoch_ok()):
                    return ActionResult('observed',True,before.frame_sequence,after.frame_sequence,'7')
            return ActionResult('uncertain',True,before.frame_sequence)
        except Exception:
            return ActionResult('uncertain' if dispatched else 'refused',dispatched,before.frame_sequence if before else None)
        finally:
            with self.lock:self.running=False

    def _run_fresh(self,ticket,latest,identity,foreground,geometry,adapter,input_stamp,cancelled,observe):
        """Independent-session path. Still the same one-use, exact digit-7 permit."""
        approved=ticket.preview.snapshot;target=approved.target;generation=approved.generation
        dispatched=False;before_sequence=None
        try:
            initial_input=input_stamp()
            if initial_input is None:return ActionResult("refused")
            def scope():
                with self.lock:epoch=ticket.epoch==self.epoch
                return (epoch and self.clock()<ticket.expires and not cancelled() and
                    input_stamp()==initial_input and foreground()==target.hwnd and identity(target.hwnd)==target and
                    geometry(target.hwnd)==approved.window_rect)
            if not scope():return ActionResult("refused")
            phase=FreshPhase(generation,approved.window_rect,observe,latest,scope,ticket.expires,
                             clock=self.clock,sleep=self.sleep,dimensions=ticket.preview.dimensions)
            fresh=preview_calculator_fresh(target,phase,identity,foreground,geometry,
                                           adapter.preflight,adapter.read,adapter.process)
            before=fresh.snapshot
            if (not stable_target(before,approved) or before.display!="0" or
                before.session_id<=approved.session_id or type(before.native_stamp) is not int or
                type(approved.native_stamp) is not int or before.native_stamp<=approved.native_stamp or
                before.frame_at<=approved.frame_at or phase.current() is None):
                return ActionResult("refused")
            refreshed=False;before_frame=phase.last
            def refresh_before_invoke():
                nonlocal refreshed,before_frame
                if refreshed or not scope():return False
                # This new capture follows UIA pattern acquisition. The adapter
                # MUST re-read exact controls after it and before commit.
                try:
                    before_frame=phase.take(same=True);refreshed=True
                    return phase.current()==before_frame and scope()
                except CaptureError:return False
            def native_guard():
                # UIA traversal is read-only and may need longer than the
                # prior frame age. Once freshly re-observed, every remaining
                # check and the final Invoke guard require the same <=1s frame.
                return scope() and (not refreshed or phase.current()==before_frame)
            def commit():
                nonlocal dispatched,before_sequence
                if (dispatched or not refreshed or not native_guard() or
                    hashlib.sha256(before_frame.jpeg).hexdigest()!=before.frame_digest):return False
                with self.lock:
                    if (dispatched or ticket.epoch!=self.epoch or self.clock()>=ticket.expires or
                        not 0<=self.clock()-before_frame.timestamp<=MAX_FRAME_AGE):return False
                    dispatched=True;before_sequence=before_frame.sequence
                return True
            if not native_guard():return ActionResult("refused")
            adapter.invoke7(before,native_guard,commit,refresh=refresh_before_invoke)
            if not dispatched:return ActionResult("refused")
            # Independent fresh sessions after the sole dispatch. A static
            # changed display requires two genuine newly rendered observations.
            post=FreshPhase(generation,approved.window_rect,observe,latest,scope,
                            min(ticket.expires,self.clock()+FRESH_VERIFY_TTL),clock=self.clock,
                            sleep=self.sleep,prior=before_frame,dimensions=ticket.preview.dimensions)
            post.pair(changed_from=before_frame.jpeg)
            after=inspect_calculator_fresh(target,post,identity,adapter.read,adapter.process,geometry)
            if (post.current() is not None and stable_target(before,after) and after.display=="7" and
                after.frame_sequence>before_sequence and after.frame_at>before_frame.timestamp and
                after.frame_digest!=before.frame_digest and scope()):
                return ActionResult("observed",True,before_sequence,after.frame_sequence,"7")
            return ActionResult("uncertain",True,before_sequence)
        except Exception:
            return ActionResult("uncertain" if dispatched else "refused",dispatched,before_sequence)


class WindowsCalculatorInvoke(WindowsReadOnlyUIA):
    """The only production action is one pinned UIA InvokePattern method."""
    def input_stamp(self):
        # Session-specific user-input tick, no key content or history read.
        # Escape held globally refuses, but there is no key logger or hook.
        class LASTINPUTINFO(ctypes.Structure):
            _fields_=[('cbSize',self.w.UINT),('dwTime',self.w.DWORD)]
        value=LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO),0)
        self.u.GetLastInputInfo.argtypes=[ctypes.POINTER(LASTINPUTINFO)]
        self.u.GetLastInputInfo.restype=self.w.BOOL
        self.u.GetAsyncKeyState.argtypes=[ctypes.c_int]
        self.u.GetAsyncKeyState.restype=ctypes.c_short
        if not self.u.GetLastInputInfo(ctypes.byref(value)) or self.u.GetAsyncKeyState(0x1b)&0x8000:
            return None
        return int(value.dwTime)

    def invoke7(self,snap,guard,commit,*,refresh=None):
        if sys.platform!='win32' or not guard() or not candidate(snap.target) or snap.display!='0':
            raise CaptureError('Calculator invocation scope refused.')
        # Exact HWND, bounded subtree and two fixed semantic controls only.
        root=self.desktop.window(handle=snap.target.hwnd).wrapper_object().element_info
        if root.handle!=snap.target.hwnd or root.process_id!=snap.target.pid:
            raise CaptureError('Calculator UIA root changed.')
        stack=[(iter(root.iter_children()),1)];hits=[[],[]];nodes=0
        while stack:
            if not guard():raise CaptureError('Calculator scope changed.')
            it,depth=stack[-1]
            try:info=next(it)
            except StopIteration:stack.pop();continue
            nodes+=1
            if nodes>256 or depth>=12:raise CaptureError('Calculator subtree unavailable.')
            kind=info.control_type
            if kind=='Button' and info.automation_id=='num7Button':hits[0].append(info)
            if kind=='Text' and info.automation_id=='CalculatorResults':hits[1].append(info)
            stack.append((iter(info.iter_children()),depth+1))
        if any(len(h)!=1 for h in hits):raise CaptureError('Calculator controls ambiguous.')
        from pywinauto.controls.uiawrapper import UIAWrapper
        def check(info,*,button):
            if not guard():raise CaptureError('Calculator scope changed.')
            pid=info.process_id;proof=self.process(pid);r=info.rectangle
            runtime=tuple(info.runtime_id);rect=(r.left,r.top,r.right,r.bottom)
            expected_id='num7Button' if button else 'CalculatorResults'
            expected_kind='Button' if button else 'Text'
            names=('7','Seven') if button else ('0','Display is 0')
            if (pid!=snap.calculator_pid or proof is None or proof[1]!=snap.born
                or proof[2]!=CALC_FAMILY or not trusted_calculator(proof[0],proof[3])
                or info.automation_id!=expected_id or info.control_type!=expected_kind
                or info.name not in names or not info.visible or (button and not info.enabled)
                or not valid_id(runtime) or runtime!=(snap.button_runtime_id if button else snap.result_runtime_id)
                or rect!=(snap.button_rect if button else snap.result_rect) or not within(rect,snap.window_rect)):
                raise CaptureError('Calculator exact control changed.')
        check(hits[0][0],button=True);check(hits[1][0],button=False)
        # Obtain the exact button's InvokePattern, with no click/keyboard
        # fallback. Recheck both controls after obtaining pattern.
        wrapper=UIAWrapper(hits[0][0]);invoke=wrapper.iface_invoke
        if refresh is not None and (not guard() or not refresh()):
            raise CaptureError("Fresh Calculator frame unavailable before Invoke.")
        check(hits[0][0],button=True);check(hits[1][0],button=False)
        if not guard() or not commit() or not guard():raise CaptureError('Calculator cancelled before Invoke.')
        invoke.Invoke()
