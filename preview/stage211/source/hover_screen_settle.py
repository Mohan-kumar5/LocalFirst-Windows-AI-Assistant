"""Read-only visual change/stillness diagnostic for an already-shared window.

Independent implementation inspired by Nūs Companion v0.1.43, Apache-2.0,
419ea77bec13ad3100567fec5832ff2a0113ff5b, companion/src/guide/settle.js:
https://github.com/potlakai/nus-companion/blob/419ea77bec13ad3100567fec5832ff2a0113ff5b/companion/src/guide/settle.js
No upstream source, branding, transport or input executor copied.
Visual motion is NOT evidence of a successful action or semantic result.
Only bounded in-memory thumbnails; no capture, networking or storage here.
"""
from dataclasses import dataclass
import math
import time

from hover_capture_types import WindowIdentity

WHOLE_SIZE = (64, 40)
REGION_SIZE = (160, 100)
MAX_AGE = 1.0
INTERVAL = 0.15
TIMEOUT = 1.5
MAX_POLLS = 24
MAX_PREVIEW_PIXELS = 960 * 540


class ObservationError(ValueError):
    pass


def valid_rect(rect):
    return (type(rect) is tuple and len(rect) == 4 and
            all(type(x) is int and abs(x) <= 100_000 for x in rect) and
            rect[0] < rect[2] and rect[1] < rect[3])


def valid_roi(roi, width, height):
    return (roi is None or (valid_rect(roi) and
            0 <= roi[0] < roi[2] <= width and
            0 <= roi[1] < roi[3] <= height))


def _finite(value):
    try:return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:return False


@dataclass(frozen=True)
class VisualFrame:
    """Immutable reduced grayscale metadata tied to one selected-window frame.

    No full screenshot, frame RGB/PNG/JPEG bytes or text in this object.
    Geometry is in window physical coordinates, ROI in preview image pixels.
    """
    target: WindowIdentity
    generation: int
    sequence: int
    timestamp: float
    window_rect: tuple
    width: int
    height: int
    whole: bytes
    roi_rect: tuple = None
    region: bytes = None


@dataclass(frozen=True)
class VisualObservation:
    """Only motion evidence for a chosen window. No semantic success signal."""
    state: str
    changed: bool
    settled: bool
    distinct_frames: int
    elapsed_s: float


def mean_delta(a, b):
    if type(a) is not bytes or type(b) is not bytes or not a or len(a) != len(b):
        raise ObservationError("Incompatible fingerprints")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def region_changed(a, b):
    if a is None and b is None:
        return False
    if type(a) is not bytes or type(b) is not bytes or not a or len(a) != len(b):
        raise ObservationError("Incompatible regions")
    return sum(abs(x - y) > 24 for x, y in zip(a, b)) >= 3


def _valid_frame(frame):
    return (type(frame) is VisualFrame and
            type(frame.target) is WindowIdentity and
            all(type(x) is int and x > 0 for x in
                (frame.target.hwnd, frame.target.pid, frame.target.born,
                 frame.sequence, frame.generation, frame.width, frame.height)) and
            frame.width <= 960 and frame.height <= 540 and
            frame.width * frame.height <= MAX_PREVIEW_PIXELS and
            _finite(frame.timestamp) and valid_rect(frame.window_rect) and
            type(frame.whole) is bytes and len(frame.whole) == 64 * 40 and
            valid_roi(frame.roi_rect, frame.width, frame.height) and
            ((frame.roi_rect is None and frame.region is None) or
             (frame.roi_rect is not None and type(frame.region) is bytes and
              len(frame.region) == 160 * 100)))


def _scope(frame):
    return (frame.target, frame.generation, frame.window_rect,
            frame.width, frame.height, frame.roi_rect)


def _fresh(frame, at):
    return 0 <= at - frame.timestamp <= MAX_AGE


def observe_change(baseline, observe, *, cancelled=lambda: False,
                   clock=time.monotonic, sleep=time.sleep, timeout=TIMEOUT):
    """Wait for change then visual stillness in distinct fresh frame IDs.

    The injected observer MUST read only the already-authorized same-window
    latest preview; it must never start capture. The native adapter additionally
    binds geometry at capture time, and verifies the scope around image decode.
    Missing or repeated frames do not advance proof. A changed frame followed by
    one distinct stable frame is merely visual motion evidence; UIA/result
    re-observation is still required to verify an action. Stop checks bracket
    observation and occur before a successful return.
    """
    if not _finite(timeout) or not 0 < timeout <= 3.0:
        raise ObservationError("Invalid observation deadline")
    began = clock()
    deadline = began + timeout
    moved = False
    distinct = 0

    def result(state, settled=False):
        return VisualObservation(state, moved, settled, distinct,
                                 max(0.0, clock() - began))

    if cancelled():
        return result("cancelled")
    if not _valid_frame(baseline):
        return result("invalid-baseline")
    if not _fresh(baseline, began):
        return result("stale-baseline")
    scope = _scope(baseline)
    previous = baseline

    for _ in range(MAX_POLLS):
        if cancelled():
            return result("cancelled")
        if clock() >= deadline:
            break
        try:
            frame = observe()
        except ObservationError:
            return result("invalid-observation")
        except Exception:
            return result("observation-unavailable")
        # Cancel/stop while decoding or reading the frame wins over results.
        if cancelled():
            return result("cancelled")
        at = clock()
        if at >= deadline:
            break
        if frame is not None:
            if not _valid_frame(frame):
                return result("invalid-frame")
            if _scope(frame) != scope:
                return result("scope-changed")
            if not _fresh(frame, at):
                return result("stale-frame")
            if frame.sequence < previous.sequence:
                return result("old-frame")
            if frame.sequence == previous.sequence:
                # Never allow two different observations to claim one frame ID.
                if frame != previous:
                    return result("invalid-frame")
            else:
                if frame.timestamp <= previous.timestamp:
                    return result("old-frame")
                distinct += 1
                delta = mean_delta(baseline.whole, frame.whole)
                region_moved = region_changed(baseline.region, frame.region)
                if not moved:
                    moved = delta >= 4.0 or region_moved
                else:
                    is_still = (mean_delta(previous.whole, frame.whole) <= 1.5
                                and not region_changed(previous.region, frame.region))
                    if is_still:
                        if cancelled():
                            return result("cancelled")
                        if clock() >= deadline:
                            break
                        return result("changed-then-stable", True)
                previous = frame
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(INTERVAL, remaining))
    if cancelled():
        return result("cancelled")
    return result("changed-timeout" if moved else "unchanged-timeout")
