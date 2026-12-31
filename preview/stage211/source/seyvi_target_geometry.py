"""Seyvi's isolated, pure frame-to-target contract.

Synthetic metadata only. No capture, external window inspection, annotation,
OS input, policy decision, model routing, or consent is implemented here.
A "fixture-verified" result means only that supplied synthetic evidence agrees.
Never use it as authority to operate a desktop.
"""
from dataclasses import dataclass
import math
import re

MAX_DIM = 32768
MAX_SOURCE = 16384
MAX_AGE = 2.0
MAX_RECHECK_AGE = 0.30
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")


def integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def token(value):
    return type(value) is str and TOKEN.fullmatch(value) is not None


def instant(value):
    return type(value) in (int, float) and 0 <= value <= 10**12 and math.isfinite(value)


def label(value):
    return (type(value) is str and 1 <= len(value) <= 160 and
            value == value.strip() and value.isprintable())


@dataclass(frozen=True)
class PixelRect:
    x: int
    y: int
    width: int
    height: int

    def __post_init__(self):
        if not (integer(self.x, -2**31, 2**31-1) and integer(self.y, -2**31, 2**31-1)
                and integer(self.width, 1, MAX_DIM) and integer(self.height, 1, MAX_DIM)
                and self.x+self.width-1 <= 2**31-1 and self.y+self.height-1 <= 2**31-1):
            raise ValueError("Invalid physical rectangle")

    def inside(self, other):
        return (type(other) is PixelRect and other.x <= self.x and other.y <= self.y
                and self.x+self.width <= other.x+other.width
                and self.y+self.height <= other.y+other.height)

    def contains(self, x, y):
        return (type(x) is int and type(y) is int and self.x <= x < self.x+self.width
                and self.y <= y < self.y+self.height)


@dataclass(frozen=True)
class FrameEvidence:
    source_id: str
    generation: int
    frame_id: str
    sequence: int
    captured_at: float
    content_digest: str
    process_instance: str
    window_id: str
    monitor_id: str
    dpi: int
    monitor: PixelRect
    visible: PixelRect
    capture: PixelRect
    source_width: int
    source_height: int
    scope_visible: bool

    def valid(self):
        if not (all(token(t) for t in (self.source_id,self.frame_id,self.process_instance,
                                      self.window_id,self.monitor_id))
                and integer(self.generation,1,2**53-1) and integer(self.sequence,1,2**53-1)
                and instant(self.captured_at) and type(self.content_digest) is str
                and DIGEST.fullmatch(self.content_digest) is not None
                and integer(self.dpi,48,768) and self.scope_visible is True
                and integer(self.source_width,1,MAX_SOURCE)
                and integer(self.source_height,1,MAX_SOURCE)
                and all(type(r) is PixelRect for r in (self.monitor,self.visible,self.capture))):
            return False
        # Explicitly refuse cross-monitor scopes and cropped/shifted geometry
        # outside the selected visible window; window origin != capture origin.
        return (self.visible.inside(self.monitor) and self.capture.inside(self.visible)
                and self.source_width <= self.capture.width
                and self.source_height <= self.capture.height)

    def binding(self):
        return (self.source_id,self.generation,self.process_instance,self.window_id,self.monitor_id,
                self.dpi,self.monitor,self.visible,self.capture,self.source_width,self.source_height)


@dataclass(frozen=True)
class Candidate:
    frame_id: str
    space: str
    x: int
    y: int


@dataclass(frozen=True)
class ExpectedTarget:
    element_id: str
    role: str
    name: str

    def valid(self):
        return token(self.element_id) and label(self.role) and label(self.name)


@dataclass(frozen=True)
class ElementEvidence:
    frame_id: str
    element_id: str
    role: str
    name: str
    rect: PixelRect
    visible: bool

    def valid_for(self, frame):
        return (type(self.frame_id) is str and self.frame_id == frame.frame_id
                and token(self.element_id) and label(self.role) and label(self.name)
                and type(self.rect) is PixelRect and type(self.visible) is bool
                and self.rect.inside(frame.capture))


@dataclass(frozen=True)
class GeometryResult:
    status: str
    reason: str
    point: tuple[int, int] | None = None
    # Intentionally invariant. This stage is not an executable native gate.
    @property
    def native_allowed(self):
        return False


def map_point(frame, candidate):
    """Map an explicitly addressed captured pixel's center to a physical pixel.

    A normalized-grid index 0..999 first selects a source pixel. Right/bottom
    endpoints are outside by definition. Use integer math; never clamp.
    """
    if (type(frame) is not FrameEvidence or not frame.valid()
            or type(candidate) is not Candidate
            or type(candidate.frame_id) is not str or candidate.frame_id != frame.frame_id
            or type(candidate.space) is not str):
        return None
    w,h = frame.source_width,frame.source_height
    x,y = candidate.x,candidate.y
    if candidate.space == "frame-pixel":
        if not (integer(x,0,w-1) and integer(y,0,h-1)):
            return None
    elif candidate.space == "grid-1000":
        if not (integer(x,0,999) and integer(y,0,999)):
            return None
        x,y = x*w//1000,y*h//1000
    else:
        return None
    c=frame.capture
    point=(c.x + ((2*x+1)*c.width)//(2*w),
           c.y + ((2*y+1)*c.height)//(2*h))
    return point if c.contains(*point) else None


def reconcile(seen, current, candidate, expected, elements, now):
    """Return fixture evidence verdict; no native authorization or action."""
    def preview(reason):
        return GeometryResult("preview-only", reason)
    if (type(seen) is not FrameEvidence or type(current) is not FrameEvidence or
            not seen.valid() or not current.valid() or not instant(now)):
        return preview("invalid frame evidence")
    point=map_point(seen,candidate)
    if point is None:
        return preview("invalid candidate or coordinate space")
    if (seen.binding()!=current.binding() or seen.content_digest!=current.content_digest):
        return preview("scope, geometry or content changed")
    if (current.frame_id==seen.frame_id or current.sequence<=seen.sequence
            or not seen.captured_at<current.captured_at<=now
            or now-seen.captured_at>MAX_AGE or now-current.captured_at>MAX_RECHECK_AGE):
        return preview("stale or missing fresh frame")
    if (type(expected) is not ExpectedTarget or not expected.valid()
            or type(elements) is not tuple or not 1<=len(elements)<=128):
        return preview("independent fixture evidence missing")
    if any(type(e) is not ElementEvidence or not e.valid_for(current) for e in elements):
        return preview("malformed element evidence")
    if len({e.element_id for e in elements})!=len(elements):
        return preview("duplicate element identity")
    # The selected ID/role/name must be supplied by the fixed fixture, never
    # inferred from the model. Name/role ambiguity is deliberately refused.
    matches=[e for e in elements if e.visible and e.role==expected.role and e.name==expected.name]
    if len(matches)!=1 or matches[0].element_id!=expected.element_id:
        return preview("selected element absent or ambiguous")
    hits=[e for e in elements if e.visible and e.rect.contains(*point)]
    if len(hits)!=1 or hits[0]!=matches[0]:
        return preview("candidate misses or overlaps another element")
    return GeometryResult("fixture-verified","fresh synthetic evidence agrees",point)
