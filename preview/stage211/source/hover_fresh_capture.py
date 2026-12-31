"""Bounded one-frame WGC observations of the already consented selected HWND.

A WGC stream is damage-driven; a static window may emit only an initial frame.
This never copies/re-stamps a previous preview. Each observation owns a new
exact-HWND native session, requires its first fresh native callback, and
confirms session termination before returning any frame. It is a candidate for
native validation, not proof of hardware freshness, latency or control.
"""
import ctypes
import math
import sys
import threading
import time
from dataclasses import dataclass
from hover_capture_types import CaptureError, PreviewFrame, WindowIdentity
from hover_screen_settle import valid_rect

MAX_FRAME_AGE=1.0
MAX_CAPTURE_WAIT=0.85
MIN_GAP=.04

def qpc_100ns():
    """Windows QPC counter converted to integer 100-nanosecond ticks."""
    if sys.platform!="win32":raise CaptureError("Native capture timestamp unavailable.")
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.QueryPerformanceCounter.argtypes=[ctypes.POINTER(ctypes.c_longlong)];k.QueryPerformanceCounter.restype=ctypes.c_int
    k.QueryPerformanceFrequency.argtypes=[ctypes.POINTER(ctypes.c_longlong)];k.QueryPerformanceFrequency.restype=ctypes.c_int
    count=ctypes.c_longlong();freq=ctypes.c_longlong()
    if not k.QueryPerformanceFrequency(ctypes.byref(freq)) or not k.QueryPerformanceCounter(ctypes.byref(count)) or freq.value<=0 or count.value<=0:
        raise CaptureError("Native capture timestamp unavailable.")
    return count.value*10000000//freq.value

class FreshCaptureReview:
    """Optional, redacted per-request evidence. No pixels, IDs, absolute times."""
    _BOOL_KEYS=frozenset(("scope_ready","session_requested","session_control_returned","callback_received",
        "native_stamp_integer","native_after_start","native_not_future","native_advanced","native_age_within_1s",
        "encoding_valid","cleanup_confirmed","published"))
    def __init__(self):
        self._lock=threading.Lock()
        self._values={key:None for key in sorted(self._BOOL_KEYS)}
        self._values["native_age_ms"]=None
    def mark(self,**updates):
        # Fixed schema prevents an accidentally retained title, handle, image
        # or absolute native timestamp; diagnostics never alter action gates.
        with self._lock:
            for field,value in updates.items():
                if field in self._BOOL_KEYS and (value is None or type(value) is bool):
                    self._values[field]=value
                elif field=="native_age_ms" and type(value) in (int,float) and math.isfinite(value) and 0<=value<=60000:
                    self._values[field]=round(float(value),3)
    def snapshot(self):
        with self._lock:return dict(self._values)

@dataclass
class _Attempt:
    session_id:int
    epoch:int
    done:threading.Event
    revoked:threading.Event
    result:PreviewFrame|None=None
    unconfirmed:bool=False

class FreshSelectedCapture:
    def __init__(self,factory,encode,identity,geometry,lease,*,clock=time.monotonic,wait_clock=time.monotonic,native_clock=qpc_100ns):
        self.factory=factory;self.encode=encode;self.identity=identity;self.geometry=geometry;self.lease=lease
        self.clock=clock;self.wait_clock=wait_clock;self.native_clock=native_clock;self.lock=threading.RLock()
        self.counter=0;self.rev_epoch=0;self.active=None;self.blocked=False;self.latest_frame=None;self.last_native=None

    def ready(self):
        with self.lock:return not self.blocked and self.active is None

    def revoke(self):
        with self.lock:
            self.rev_epoch+=1;self.latest_frame=None
            if self.active is not None:self.active.revoked.set()

    def _scope(self,target,generation,rect,guard):
        return (type(target) is WindowIdentity and self.lease(target,generation) and guard() and
                self.identity(target.hwnd)==target and self.geometry(target.hwnd)==rect and valid_rect(rect))

    def latest(self,target,generation):
        with self.lock:current=self.latest_frame
        if current is None or current[0]!=target or current[1]!=generation or not self.lease(target,generation):return None
        frame=current[2]
        if (not 0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE or self.identity(target.hwnd)!=target or
            self.geometry(target.hwnd)!=frame.window_rect):return None
        # Identity/geometry are external observations and can outlive the
        # capture lease. Recheck it after those reads; explicit revoke also
        # invalidates the published object under the capture lock.
        if not self.lease(target,generation):return None
        with self.lock:
            return (generation,frame) if (self.latest_frame is current and not self.blocked and 0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE) else None

    def capture(self,target,generation,rect,guard,deadline,*,review=None):
        """Return new frame only after scope, timestamp and native cleanup checks.
        Deadline applies to caller; a hung native call latches no new capture
        until its owned session has actually finished. OS cancellation is not
        claimed atomic, and no subsequent frame is accepted after revocation.
        """
        def mark(**values):
            if type(review) is FreshCaptureReview:review.mark(**values)
        mark(published=False)
        # A Stop/revoke that arrives while the external identity/geometry
        # preflight is running must not be converted into a new capture lease.
        with self.lock:
            request_epoch=self.rev_epoch
            if self.blocked or self.active is not None:return None
        scope_ready=self._scope(target,generation,rect,guard)
        mark(scope_ready=bool(scope_ready))
        if not scope_ready:return None
        remaining=min(MAX_CAPTURE_WAIT,deadline-self.clock())
        if remaining<=0:return None
        end=self.wait_clock()+remaining
        with self.lock:
            if self.blocked or self.active is not None or request_epoch!=self.rev_epoch:return None
            self.counter+=1;attempt=_Attempt(self.counter,self.rev_epoch,threading.Event(),threading.Event())
            self.active=attempt;self.latest_frame=None
        mark(session_requested=True,cleanup_confirmed=False)
        def live():
            try:
                with self.lock:epoch_ok=attempt.epoch==self.rev_epoch
                return (epoch_ok and not attempt.revoked.is_set() and self.wait_clock()<end and self.clock()<deadline
                        and self._scope(target,generation,rect,guard) and not attempt.revoked.is_set()
                        and self.wait_clock()<end and self.clock()<deadline)
            except Exception:return False
        def worker():
            control=None;started=False;started_native=None;ended=False;frame_event=threading.Event();callback_lock=threading.Lock();candidate=None
            callback_state=threading.Lock()
            callbacks_open=False
            def close_callbacks():
                nonlocal callbacks_open
                with callback_state:callbacks_open=False
            def invalidate():
                attempt.revoked.set();frame_event.set()
            try:
                if not live():return
                cap=self.factory(cursor_capture=False,draw_border=True,secondary_window=False,minimum_update_interval=100,
                                 dirty_region=False,monitor_index=None,window_name=None,window_hwnd=target.hwnd)
                @cap.event
                def on_frame_arrived(frame,internal):
                    nonlocal candidate
                    try:
                        with callback_lock:
                            with callback_state:
                                if not callbacks_open:return
                            mark(callback_received=True)
                            if candidate is not None or not live():
                                internal.stop();return
                            # Real first callback of this freshly opened session;
                            # no earlier stream frame can be supplied as fallback.
                            arrived=self.clock();native_now=self.native_clock()
                            native=getattr(frame,"timespan",None)
                            # windows-capture 2.0.1 exposes the Windows capture
                            # timestamp in 100-ns units. Require it when native
                            # and never accept a repeated/regressed timestamp.
                            stamps_valid=(type(native) is int and type(native_now) is int and type(started_native) is int)
                            mark(native_stamp_integer=stamps_valid)
                            if stamps_valid:
                                after_start=native>=started_native;not_future=native<=native_now
                                within_age=0<=native_now-native<=10000000
                                mark(native_after_start=after_start,native_not_future=not_future,native_age_within_1s=within_age)
                                if 0<=native_now-native<=600000000:mark(native_age_ms=(native_now-native)/10000)
                            if (not stamps_valid or not after_start or not not_future or not within_age):
                                invalidate();internal.stop();return
                            # Conservatively translate documented QPC age to
                            # local monotonic time. No re-stamping old frames.
                            stamp=arrived-(native_now-native)/10000000
                            with self.lock:
                                previous=self.last_native
                                mark(native_advanced=None if previous is None else native>previous)
                                if previous is not None and native<=previous:
                                    invalidate();internal.stop();return
                            with callback_state:
                                if not callbacks_open:return
                            png,jpeg,w,h=self.encode(frame)
                            if (not live() or type(png) is not bytes or type(jpeg) is not bytes or not 0<len(png)<=2500000 or
                                not 0<len(jpeg)<=400000 or type(w) is not int or type(h) is not int or not 0<w<=960 or not 0<h<=540 or
                                not math.isfinite(stamp) or not 0<=self.clock()-stamp<=MAX_FRAME_AGE):
                                invalidate();internal.stop();return
                            with callback_state:
                                if not callbacks_open:return
                                candidate=PreviewFrame(png,jpeg,attempt.session_id,stamp,w,h,rect,"fresh-session",attempt.session_id,native)
                            mark(encoding_valid=True)
                            internal.stop()
                            frame_event.set()
                    except Exception:invalidate()
                @cap.event
                def on_closed():
                    close_callbacks()
                    frame_event.set()
                if not live():return
                started_native=self.native_clock()
                if type(started_native) is not int or started_native<=0 or not live():return
                started=True
                with callback_state:callbacks_open=True
                control=cap.start_free_threaded()
                mark(session_control_returned=control is not None)
                if control is None:raise CaptureError("Native session control unavailable.")
                while live() and not frame_event.wait(min(.025,max(0,end-self.wait_clock()))):pass
            except Exception:
                attempt.revoked.set()
            finally:
                # Close callback admission before native cleanup. A delayed
                # callback cannot read/encode pixels or replace the candidate
                # after its session is closed or the worker is settling.
                close_callbacks()
                # stop() may be blocking. The caller never waits beyond its
                # deadline, and an unresolved worker refuses subsequent requests.
                if control is not None:
                    try:
                        if not control.is_finished():control.stop()
                        while self.wait_clock()<end and not control.is_finished():time.sleep(.01)
                        ended=bool(control.is_finished())
                    except Exception:ended=False
                elif not started:ended=True
                # Native is_finished is not evidence that an admitted Python
                # callback has returned. A callback can still hold frame
                # buffers or be encoding when on_closed fires. Keep the
                # capture lease occupied until that callback drains. The
                # caller is still bounded; failure to drain by the deadline
                # quarantines this capture service rather than reopening it.
                drained=callback_lock.acquire(timeout=max(0,end-self.wait_clock()))
                if drained:callback_lock.release()
                ended=ended and drained
                mark(cleanup_confirmed=ended)
                eligible=ended and candidate is not None and live()
                with self.lock:
                    if not ended:self.blocked=True;attempt.unconfirmed=True
                    if eligible and attempt.epoch==self.rev_epoch and not attempt.revoked.is_set():
                        # Strict monotonic native timestamp across observations.
                        if self.last_native is None or candidate.native_stamp>self.last_native:
                            self.last_native=candidate.native_stamp
                            attempt.result=candidate
                    if self.active is attempt:self.active=None
                attempt.done.set()
        threading.Thread(target=worker,daemon=True).start()
        while not attempt.done.is_set():
            # No potentially blocking native/bridge guard on the wait loop.
            # The worker checks it before, during, after capture; explicit
            # revoke/lease/deadline prevents a late result from publication.
            if attempt.revoked.is_set() or self.wait_clock()>=end or self.clock()>=deadline or not self.lease(target,generation):
                attempt.revoked.set()
                return None
            attempt.done.wait(min(.025,max(0,end-self.wait_clock())))
        if not live() or attempt.result is None or attempt.unconfirmed:return None
        frame=attempt.result
        if not 0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE:return None
        if not live():return None
        with self.lock:
            if (self.blocked or self.active is not None or attempt.epoch!=self.rev_epoch or attempt.revoked.is_set()
                or self.counter!=attempt.session_id or self.wait_clock()>=end or self.clock()>=deadline):return None
            self.latest_frame=(target,generation,frame)
        mark(published=True)
        return generation,frame

class FreshPhase:
    """Strictly advancing, independently opened observations within one lease."""
    def __init__(self,generation,rect,observe,latest,guard,deadline,*,clock=time.monotonic,sleep=time.sleep,
                 prior=None,dimensions=None):
        self.generation=generation;self.rect=rect;self.observe=observe;self.latest=latest;self.guard=guard
        self.deadline=deadline;self.clock=clock;self.sleep=sleep;self.last=prior;self.dimensions=dimensions

    def valid(self,frame):
        return (type(frame) is PreviewFrame and frame.source=="fresh-session" and
                type(frame.session_id) is int and 0<frame.session_id==frame.sequence and
                type(frame.native_stamp) is int and frame.native_stamp>0 and
                type(frame.timestamp) in (int,float) and math.isfinite(frame.timestamp) and
                0<=self.clock()-frame.timestamp<=MAX_FRAME_AGE and frame.window_rect==self.rect and
                type(frame.jpeg) is bytes and 0<len(frame.jpeg)<=400000 and
                type(frame.png) is bytes and 0<len(frame.png)<=2500000 and
                type(frame.width) is int and type(frame.height) is int and 0<frame.width<=960 and 0<frame.height<=540 and
                (self.dimensions is None or (frame.width,frame.height)==self.dimensions))

    def scope(self):
        # A slow scoped identity/focus query can cross the deadline.
        return self.clock()<self.deadline and self.guard() and self.clock()<self.deadline

    def current(self):
        # A latest-frame read can itself observe an external scope change.
        # Never use it as permission to dispatch after Stop or loss of scope.
        last=self.last
        if (not self.scope() or last is None or not self.valid(last) or
            self.latest()!=(self.generation,last) or not self.scope() or
            self.latest()!=(self.generation,last) or not self.scope() or
            self.last is not last or not self.valid(last)):return None
        return last

    def take(self,*,same=False,changed_from=None):
        if not self.scope():raise CaptureError("Fresh capture scope stopped.")
        previous=self.last;row=self.observe(self.deadline,self.scope)
        if (not self.scope() or type(row) is not tuple or len(row)!=2 or row[0]!=self.generation or not self.valid(row[1])
            or self.latest()!=row):raise CaptureError("Fresh independent capture unavailable.")
        frame=row[1]
        if previous is not None and (frame.sequence<=previous.sequence or frame.session_id<=previous.session_id or
              frame.timestamp<=previous.timestamp or frame.native_stamp<=previous.native_stamp):
            raise CaptureError("Fresh capture timestamp or session did not advance.")
        if same and (previous is None or frame.jpeg!=previous.jpeg):
            raise CaptureError("Selected image drifted; no retry.")
        if changed_from is not None and frame.jpeg==changed_from:
            raise CaptureError("Expected selected image change unobserved.")
        if self.dimensions is None:self.dimensions=(frame.width,frame.height)
        self.last=frame
        if self.current() is None:raise CaptureError("Fresh observation scope stopped.")
        return frame

    def pair(self,*,changed_from=None):
        first=self.take(changed_from=changed_from)
        self.sleep(MIN_GAP)
        second=self.take(same=True)
        if second.timestamp-first.timestamp<MIN_GAP or second.native_stamp-first.native_stamp<int(MIN_GAP*10000000):
            raise CaptureError("Independent observations were not sufficiently separated.")
        return second
