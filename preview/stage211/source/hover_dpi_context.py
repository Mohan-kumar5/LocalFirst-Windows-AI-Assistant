"""Explicit Windows PMv2 context. No monitor, capture or input operations."""
import ctypes
import sys
from hover_capture_types import CaptureError

PMV2 = ctypes.c_void_p(-4)

def _user32():
    if sys.platform != "win32":
        raise CaptureError("Windows DPI awareness is unavailable.")
    return ctypes.WinDLL("user32", use_last_error=True)

def require_physical_dpi(user=None):
    """Verify this thread is in PMv2; never guess a scaling multiplier."""
    try:
        u=user or _user32()
        u.GetThreadDpiAwarenessContext.argtypes=[]
        u.GetThreadDpiAwarenessContext.restype=ctypes.c_void_p
        u.AreDpiAwarenessContextsEqual.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
        u.AreDpiAwarenessContextsEqual.restype=ctypes.c_int
        context=u.GetThreadDpiAwarenessContext()
        if not context or not u.AreDpiAwarenessContextsEqual(context,PMV2):
            raise CaptureError("Physical PMv2 coordinates cannot be verified.")
        return True
    except CaptureError:raise
    except Exception:raise CaptureError("Physical PMv2 coordinates cannot be verified.") from None

def initialize_physical_dpi(user=None):
    """Call before WindowsCapture, UIA or any Tk HWND is created.

    Access denied (already set) is not accepted unless the actual thread
    context is verified. A mismatching context always fails closed.
    """
    try:
        u=user or _user32()
        u.SetProcessDpiAwarenessContext.argtypes=[ctypes.c_void_p]
        u.SetProcessDpiAwarenessContext.restype=ctypes.c_int
        result=u.SetProcessDpiAwarenessContext(PMV2)
        # Existing manifest or process setting may deny a second call. An
        # actual PMv2 readback is authoritative for this thread; check every
        # geometry/worker boundary too, not only startup return value.
        if result not in (0,1):raise CaptureError("Windows DPI initialization unavailable.")
        return require_physical_dpi(u)
    except CaptureError:raise
    except Exception:raise CaptureError("Windows PMv2 initialization unavailable.") from None
