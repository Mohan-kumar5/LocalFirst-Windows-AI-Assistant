"""Mock-only account isolation state machine for synthetic, in-memory tests.

Not a provider adapter, sign-in mechanism, UI, or credentials store. All model,
destination and cost labels are deliberately fictional. No transport, network,
filesystem, browser, provider API, automatic fallback, or persistent history.
Use synthetic text only. Never configure this fixture with genuine account data.
"""
from dataclasses import dataclass
from threading import RLock
import re
from localfirst_policy import sensitive

from localfirst_agents import PROVIDERS

MAX_TEXT = 2048
MAX_HISTORY = 48
CATALOG = {key: (label, count) for key, label, count in PROVIDERS}
MODES = ("chat", "fast")
FAILURES = frozenset(("unavailable", "unauthorized", "rate-limited"))


class MockSessionError(ValueError):
    """A rejected synthetic operation; no provider action was made."""


@dataclass(frozen=True)
class Scope:
    provider: str
    slot: int


@dataclass(frozen=True)
class Route:
    scope: Scope
    model: str
    destination: str
    cost: str = "Mock only; no actual request or charge"


@dataclass(frozen=True)
class Message:
    role: str
    text: str


@dataclass(frozen=True)
class Ticket:
    generation: int
    route: Route
    context: tuple
    prompt: str


@dataclass(frozen=True)
class Handoff:
    generation: int
    source: Scope
    destination: Route
    context: tuple


def _scope(provider, slot):
    if (type(provider) is not str or provider not in CATALOG or
            type(slot) is not int or not 1 <= slot <= CATALOG[provider][1]):
        raise MockSessionError("Unknown mock provider or account slot")
    return Scope(provider, slot)


def _route(scope, mode):
    if type(mode) is not str or mode not in MODES:
        raise MockSessionError("Unknown synthetic model")
    return Route(scope, f"mock-{scope.provider}-{mode}",
                 f"mock://{scope.provider}/slot/{scope.slot}")


def _text(text):
    if type(text) is not str or not 1 <= len(text) <= MAX_TEXT or not text.strip():
        raise MockSessionError("Expected bounded synthetic text")
    return text


# Conservative text-only fixture detection. This is not a universal secret
# classifier; any detected risky source message is omitted in full.
_PATH_OR_TOOL=re.compile(r"(?i)(?:[A-Z]:[\\/]|\\\\|file://|(?:^|\s)(?:\.\./|~/|/[A-Za-z])|(?:^|\s)(?:attachment|file_path|tool_output|approval_id|pending_action)\s*[:=])")
_EXTRA_SECRET=re.compile(r"(?i)(?:\b(?:bearer|password|api[_ -]?key|token|secret|credential)\s*[:= ]\s*\S+)")
def transfer_excluded(text):
    return bool(sensitive(text) or _EXTRA_SECRET.search(text) or _PATH_OR_TOOL.search(text))

class MockProviderSessions:
    """One explicit active route; separate, bounded contexts for every scope.

    Switch, cancel, simulated connect/sign-out and failures invalidate pending
    work and handoff review; results only accepted once from the exact active
    in-flight ticket, under one lock. No auto-failover. A simulated provider
    rate limit blocks all its slots for the lifetime of this fixture, so signing
    out or switching slots is not a means of quota evasion.
    """

    def __init__(self):
        self._lock = RLock()
        self._states = {
            Scope(key, slot): "unconnected"
            for key, (_, count) in CATALOG.items()
            for slot in range(1, count + 1)
        }
        self._histories = {scope: () for scope in self._states}
        self._limited = set()
        self._active = None
        self._generation = 0
        self._pending = None
        self._review = None

    def _invalidate(self):
        self._generation += 1
        self._pending = None
        self._review = None

    def _require_ready(self, scope):
        if scope.provider in self._limited:
            raise MockSessionError("Mock provider rate-limited; no slot fallback")
        if self._states[scope] != "mock-connected":
            raise MockSessionError("Mock account is not ready")

    def _active_route(self):
        if self._active is None:
            raise MockSessionError("Select a mock account first")
        self._require_ready(self._active.scope)
        return self._active

    def connect_mock(self, provider, slot, *, approved):
        """Only a simulated connection, with no account identifiers or secrets."""
        scope = _scope(provider, slot)
        if approved is not True:
            raise MockSessionError("Explicit simulated connection approval required")
        with self._lock:
            if scope.provider in self._limited:
                raise MockSessionError("Mock provider rate-limited; no slot fallback")
            self._invalidate()
            self._states[scope] = "mock-connected"

    def select(self, provider, slot, mode="chat"):
        scope = _scope(provider, slot)
        route = _route(scope, mode)
        with self._lock:
            self._require_ready(scope)
            self._invalidate()
            self._active = route
            return route

    def sign_out_mock(self, provider, slot):
        """Erase just this scope's history; invalidate all outstanding review."""
        scope = _scope(provider, slot)
        with self._lock:
            self._invalidate()
            self._states[scope] = "unconnected"
            self._histories[scope] = ()
            if self._active is not None and self._active.scope == scope:
                self._active = None

    def cancel(self):
        with self._lock:
            self._invalidate()

    def snapshot(self):
        """Return labels and readiness only, not conversation data."""
        with self._lock:
            active = self._active
            slots = tuple((scope.provider, scope.slot,
                           "mock-rate-limited" if scope.provider in self._limited
                           else state)
                          for scope, state in self._states.items())
            return {
                "mock_only": True,
                "provider_requests": 0,
                "active_provider": active.scope.provider if active else None,
                "active_account": active.scope.slot if active else None,
                "active_model": active.model if active else None,
                "destination": active.destination if active else None,
                "cost": active.cost if active else "No route; mock only",
                "active_ready": bool(active and
                    active.scope.provider not in self._limited and
                    self._states[active.scope] == "mock-connected"),
                "pending": self._pending is not None,
                "slots": slots,
            }

    def history(self):
        with self._lock:
            route = self._active_route()
            return self._histories[route.scope]

    def start(self, prompt):
        prompt = _text(prompt)
        with self._lock:
            route = self._active_route()
            if self._pending is not None:
                raise MockSessionError("Only one mock turn may be in flight")
            self._invalidate()
            ticket = Ticket(self._generation, route,
                            self._histories[route.scope], prompt)
            self._pending = ticket
            return ticket

    def _require_pending(self, ticket):
        if (self._pending is None or ticket is not self._pending or
                ticket.generation != self._generation or
                ticket.route != self._active_route()):
            raise MockSessionError("Stale or unknown mock result")

    def complete(self, ticket, answer):
        answer = _text(answer)
        with self._lock:
            self._require_pending(ticket)
            context = self._histories[ticket.route.scope]
            self._histories[ticket.route.scope] = (
                context + (Message("user", ticket.prompt),
                           Message("assistant", answer)))[-MAX_HISTORY:]
            self._invalidate()

    def fail(self, ticket, reason):
        if type(reason) is not str or reason not in FAILURES:
            raise MockSessionError("Unknown mock failure")
        with self._lock:
            self._require_pending(ticket)
            scope = ticket.route.scope
            self._states[scope] = "mock-" + reason
            if reason == "rate-limited":
                self._limited.add(scope.provider)
            self._invalidate()

    def preview_handoff(self, source_provider, source_slot, indices):
        """Review exact chosen messages to the currently active destination.

        Source and destination must be different, mock-connected scopes. This
        does not transfer anything or make a request. No implicit full-history
        handoff; indices must explicitly select the messages to be reviewed.
        """
        source = _scope(source_provider, source_slot)
        with self._lock:
            route = self._active_route()
            self._require_ready(source)
            context = self._histories[source]
            if source == route.scope:
                raise MockSessionError("Source and destination must differ")
            if self._pending is not None:
                raise MockSessionError("Cancel the active mock turn before handoff")
            if (type(indices) not in (list, tuple) or not indices or
                    len(indices) > MAX_HISTORY or
                    any(type(i) is not int or not 0 <= i < len(context)
                        for i in indices) or
                    list(indices) != sorted(set(indices))):
                raise MockSessionError("Choose exact distinct source message indices")
            self._invalidate()
            review = Handoff(self._generation, source, route,
                             tuple(context[i] for i in indices))
            self._review = review
            return review

    def finish_handoff(self, review, *, approved, excerpts=None):
        """Only the exact still-current immutable preview may be approved once."""
        with self._lock:
            if (self._review is None or review is not self._review or
                    review.generation != self._generation or
                    review.destination != self._active_route()):
                raise MockSessionError("Stale or unknown mock handoff")
            self._require_ready(review.source)
            if approved is not True:
                self._invalidate()
                return False
            # Literal snippets only, empty drops a message.
            if (type(excerpts) is not list or len(excerpts)!=len(review.context)
                or any(type(text) is not str or len(text)>MAX_TEXT or
                       (text and (not text.strip() or text not in m.text or transfer_excluded(m.text) or transfer_excluded(text)))
                       for m,text in zip(review.context,excerpts))
                or not any(excerpts)):
                raise MockSessionError("Choose exact literal reviewed excerpts; empty omits a message")
            self._invalidate()
            scope = review.destination.scope
            imported = tuple(Message(m.role if m.role.startswith("reviewed-") else "reviewed-" + m.role, text)
                             for m,text in zip(review.context,excerpts) if text)
            # Do not disguise imported text as a new message from this user.
            # Keep imported messages distinctly tagged; never execute them.
            self._histories[scope] = (
                self._histories[scope] + imported)[-MAX_HISTORY:]
            return True
