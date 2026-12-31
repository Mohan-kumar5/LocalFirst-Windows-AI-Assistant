"""Offline authorization attempt preparation for Sign in with ChatGPT.

Original implementation against the public SIWC OSS protocol. No listener,
network, token validation, persistence, account login, or inference is provided.
These secret-bearing objects are for a future trusted backend only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit

AUTHORIZE = "https://auth.openai.com/api/accounts/authorize"
TOKEN_ENDPOINT = "https://auth.openai.com/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
APP_NAME = "Hover"
_CALLBACK_PATH = "/auth/callback"
_CLIENT = re.compile(r"oaiapp_[A-Za-z0-9_-]{1,240}\Z")
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
_ALLOWED_CALLBACK_KEYS = {"state", "code", "client_id", "scope", "error", "error_description", "error_uri", "iss"}


class AuthorizationError(ValueError):
    """A fixed, non-secret error; never include callback values."""


@dataclass(frozen=True)
class AuthorizationStart:
    slot: int
    redirect_uri: str
    authorization_url: str = field(repr=False)


@dataclass(frozen=True)
class ExchangeCandidate:
    """Not proof of identity or permission. No exchange is performed here."""
    slot: int
    client_id: str
    redirect_uri: str
    code: str = field(repr=False)
    verifier: str = field(repr=False)
    nonce: str = field(repr=False)
    returning: bool = False
    exchange_deadline: float | None = field(default=None, repr=False, compare=False)
    _clock: object = field(default=time.monotonic, repr=False, compare=False)
    _exchange_lock: object = field(default_factory=threading.Lock, init=False, repr=False, compare=False)
    _consumed: bool = field(default=False, init=False, repr=False, compare=False)

    def discard_exchange(self) -> None:
        """Stop a not-yet-dispatched candidate; cannot undo a sent request."""
        with self._exchange_lock:
            object.__setattr__(self, "_consumed", True)

    def exchange_form(self) -> dict[str, str]:
        """Consume the exchange form once before any transport attempt."""
        with self._exchange_lock:
            if self._consumed:
                raise AuthorizationError("authorization exchange already consumed")
            object.__setattr__(self, "_consumed", True)
            if self.exchange_deadline is not None and self._clock() >= self.exchange_deadline:
                raise AuthorizationError("authorization exchange expired")
        return {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "code": self.code,
            "code_verifier": self.verifier,
            "redirect_uri": self.redirect_uri,
            "resource": RESOURCE,
        }


@dataclass(frozen=True)
class _Attempt:
    slot: int
    redirect_uri: str
    client_id: str | None
    expires: float
    returning: bool
    state: str = field(repr=False)
    nonce: str = field(repr=False)
    verifier: str = field(repr=False)


def _host_id(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("urn:uuid:"):
        raise AuthorizationError("invalid installation host ID")
    try:
        parsed = uuid.UUID(value[9:])
    except (ValueError, AttributeError):
        raise AuthorizationError("invalid installation host ID") from None
    if parsed.version != 4 or value != "urn:uuid:" + str(parsed):
        raise AuthorizationError("invalid installation host ID")
    return value


def _client_id(value: str) -> bool:
    return isinstance(value, str) and _CLIENT.fullmatch(value) is not None


def _secret() -> str:
    return secrets.token_urlsafe(32)


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")


class AuthorizationAttempts:
    """One pending manual slot at a time. Inject a clock only for tests."""

    def __init__(self, installation_host_id: str, *, ttl_seconds: int = 300, clock=time.monotonic):
        self._host_id = _host_id(installation_host_id)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 600:
            raise AuthorizationError("invalid authorization lifetime")
        self._ttl = ttl_seconds
        self._clock = clock
        self._pending: _Attempt | None = None
        self._lock = threading.Lock()

    def _current(self) -> _Attempt | None:
        if self._pending is not None and self._clock() >= self._pending.expires:
            self._pending = None
        return self._pending

    def start(self, slot: int, port: int, *, saved_client_id: str | None = None, _issued_unbound_client_id: str | None = None) -> AuthorizationStart:
        if type(slot) is not int or not 1 <= slot <= 5:
            raise AuthorizationError("choose a manual slot 1–5")
        if type(port) is not int or not 1024 <= port <= 65535:
            raise AuthorizationError("invalid loopback port")
        if (saved_client_id is not None and not _client_id(saved_client_id) or
            _issued_unbound_client_id is not None and not _client_id(_issued_unbound_client_id) or
            saved_client_id is not None and _issued_unbound_client_id is not None):
            raise AuthorizationError("invalid saved client ID")
        issued=saved_client_id or _issued_unbound_client_id
        with self._lock:
            if self._current() is not None:
                raise AuthorizationError("authorization already pending")
            redirect = f"http://127.0.0.1:{port}{_CALLBACK_PATH}"
            attempt = _Attempt(slot, redirect, issued, self._clock() + self._ttl, saved_client_id is not None,
                               _secret(), _secret(), _secret())
            params = {
                "client_id": issued or "dynamic_agent_client",
                "ext_agent_host_id": self._host_id,
                "response_type": "code",
                "redirect_uri": redirect,
                "scope": SCOPES,
                "resource": RESOURCE,
                "state": attempt.state,
                "nonce": attempt.nonce,
                "code_challenge_method": "S256",
                "code_challenge": _challenge(attempt.verifier),
            }
            if issued is None:
                params["agent_name_hint"] = APP_NAME
            self._pending = attempt
            return AuthorizationStart(slot, redirect, AUTHORIZE + "?" + urlencode(params))

    def is_pending(self, slot: int) -> bool:
        """Safe callback-lifecycle check; never exposes state or verifier."""
        with self._lock:
            attempt=self._current()
            return bool(attempt is not None and type(slot) is int and attempt.slot==slot)

    def cancel(self, slot: int) -> bool:
        with self._lock:
            attempt = self._current()
            if attempt is None or type(slot) is not int or slot != attempt.slot:
                return False
            self._pending = None
            return True

    def accept_callback(self, callback_url: str) -> ExchangeCandidate:
        """Require exact local URL and single-valued, strictly decoded parameters."""
        with self._lock:
            attempt = self._current()
            if attempt is None:
                raise AuthorizationError("no active authorization attempt")
            if not isinstance(callback_url, str) or len(callback_url) > 16384 or any(
                ord(c) < 33 or ord(c) > 126 for c in callback_url
            ):
                raise AuthorizationError("invalid callback URL")
            # Prefix check is exact (no userinfo, alternate host, port, path,
            # scheme normalization, or encoded path accepted).
            prefix = attempt.redirect_uri + "?"
            if not callback_url.startswith(prefix) or "#" in callback_url:
                raise AuthorizationError("unexpected callback address")
            raw_query = callback_url[len(prefix):]
            if _BAD_ESCAPE.search(raw_query):
                raise AuthorizationError("malformed callback parameters")
            try:
                parsed = urlsplit(callback_url)
                pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True,
                                  encoding="utf-8", errors="strict", max_num_fields=12)
            except (ValueError, UnicodeError):
                raise AuthorizationError("malformed callback parameters") from None
            keys = [key for key, _ in pairs]
            if len(keys) != len(set(keys)):
                raise AuthorizationError("duplicate callback parameters")
            values = dict(pairs)
            state = values.get("state", "")
            if not state.isascii() or not hmac.compare_digest(state, attempt.state):
                raise AuthorizationError("authorization state mismatch")
            # Once the expected state is presented, terminate even if the
            # remaining response is invalid or revoked. Never reuse a code.
            self._pending = None
            if set(values) - _ALLOWED_CALLBACK_KEYS:
                raise AuthorizationError("unexpected callback parameters")
            if "iss" in values and values["iss"]!="https://auth.openai.com":
                raise AuthorizationError("callback issuer mismatch")
            if "error" in values:
                if values["error"] == "access_denied":
                    raise AuthorizationError("authorization denied")
                raise AuthorizationError("authorization failed")
            if "error_description" in values or "error_uri" in values:
                raise AuthorizationError("malformed callback parameters")
            code = values.get("code", "")
            if not code or len(code) > 8192 or not code.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in code):
                raise AuthorizationError("invalid authorization code")
            issued = values.get("client_id")
            if attempt.client_id is None:
                if not _client_id(issued):
                    raise AuthorizationError("missing or invalid issued client ID")
                client_id = issued
            else:
                if issued is not None and issued != attempt.client_id:
                    raise AuthorizationError("registration client mismatch")
                client_id = attempt.client_id
            # Callback scope is untrusted; token grants must be checked later.
            return ExchangeCandidate(attempt.slot, client_id, attempt.redirect_uri,
                                     code, attempt.verifier, attempt.nonce, attempt.returning,
                                     self._clock() + 60, self._clock)
