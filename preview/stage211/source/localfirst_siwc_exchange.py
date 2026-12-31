"""Offline, one-shot token exchange contract. No HTTP transport is enabled.

A future reviewed trusted transport must enforce the request's endpoint, method,
TLS verification, no redirects, total timeout and response byte cap *before*
sending/reading. The returned response is checked again, not trusted as identity.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlencode

from localfirst_siwc import (
    AuthorizationError, ExchangeCandidate, RESOURCE, SCOPES, TOKEN_ENDPOINT,
)
from localfirst_siwc_vault import TokenBundle

_MAX_BODY = 262144
_CLIENT = re.compile(r"oaiapp_[A-Za-z0-9_-]{1,240}\Z")
_REDIRECT = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{3,4})/auth/callback\Z")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}\Z")


class ExchangeError(ValueError):
    """Fixed non-secret errors."""


@dataclass(frozen=True)
class ExchangeRequest:
    url: str
    method: str
    content_type: str
    body: bytes = field(repr=False)
    total_timeout_seconds: int = 10
    max_response_bytes: int = _MAX_BODY
    verify_tls: bool = True
    allow_redirects: bool = False


@dataclass(frozen=True)
class ExchangeResponse:
    status: int
    final_url: str
    redirects: int
    content_type: str
    body: bytes = field(repr=False)


class ExchangeTransport(Protocol):
    def send(self, request: ExchangeRequest) -> ExchangeResponse: ...


@dataclass(frozen=True)
class UnverifiedGrant:
    """Not signed identity, account connection, or spend permission."""
    slot: int
    client_id: str
    token_bundle: TokenBundle = field(repr=False)
    earliest_refresh_at: int | str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ExchangeOutcome:
    status: str
    http_status: int | None = None
    grant: UnverifiedGrant | None = field(default=None, repr=False)
    # If invalid_grant, caller can retain candidate.client_id for fresh user-
    # initiated authorization, NOT a retry of the consumed authorization code.


def exchange_live(*args, **kwargs):
    """Refuse live exchange until native storage, deps and transport tested."""
    raise ExchangeError("live ChatGPT authorization exchange not enabled")


def _pairs(items):
    d={}
    for key,value in items:
        if key in d:
            raise ExchangeError("duplicate token response field")
        d[key]=value
    return d


def _constant(_):
    raise ExchangeError("invalid token response number")


def _json(raw):
    if not isinstance(raw,bytes) or not 0 < len(raw) <= _MAX_BODY:
        raise ExchangeError("invalid token response size")
    try:
        d=json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs,parse_constant=_constant)
    except (ValueError,UnicodeError,RecursionError):
        raise ExchangeError("invalid token response format") from None
    if not isinstance(d,dict):
        raise ExchangeError("invalid token response format")
    return d


def _token(value, limit=65536):
    return (isinstance(value,str) and 0<len(value)<=limit and value.isascii()
            and all(33<=ord(char)<=126 for char in value))


def _valid_candidate(c):
    if not isinstance(c,ExchangeCandidate) or type(c.slot) is not int or not 1<=c.slot<=5:
        return False
    m=_REDIRECT.fullmatch(c.redirect_uri) if isinstance(c.redirect_uri,str) else None
    return (isinstance(c.client_id,str) and _CLIENT.fullmatch(c.client_id) is not None
            and m is not None and 1024<=int(m.group(1))<=65535
            and _token(c.code,8192) and isinstance(c.verifier,str)
            and _VERIFIER.fullmatch(c.verifier) is not None
            and _token(c.nonce,256) and c.exchange_deadline is not None)


def _grant(candidate, d, saved_at):
    if "error" in d or d.get("token_type") != "Bearer":
        raise ExchangeError("invalid successful token response")
    if not _token(d.get("id_token")) or not _token(d.get("access_token")):
        raise ExchangeError("missing valid token fields")
    scope=d.get("scope")
    if not isinstance(scope,str) or not 0<len(scope)<=4096:
        raise ExchangeError("missing valid granted scope")
    scopes=scope.split(" ")
    if (len(scopes)!=len(set(scopes)) or not set(scopes).issubset(set(SCOPES.split()))
            or "openid" not in scopes):
        raise ExchangeError("unexpected granted scopes")
    refresh=d.get("refresh_token")
    if ("offline_access" in scopes and not _token(refresh)) or (
            "offline_access" not in scopes and refresh is not None):
        raise ExchangeError("refresh token and grant mismatch")
    duration=d.get("expires_in")
    if type(duration) is not int or not 1<=duration<=3600:
        raise ExchangeError("invalid access token lifetime")
    if type(saved_at) is not int or not 0<saved_at<2**53-3600:
        raise ExchangeError("invalid receipt time")
    earliest=d.get("earliest_refresh_at")
    # Official docs enumerate the field but do not define its representation.
    # Retain bounded scalar as unverified metadata only; no refresh scheduling.
    if earliest is not None and not ((type(earliest)is int and 0<earliest<2**53)
                                      or _token(earliest,128)):
        raise ExchangeError("invalid refresh metadata")
    return UnverifiedGrant(candidate.slot,candidate.client_id,
                           TokenBundle(d["id_token"],d["access_token"],refresh,
                                       saved_at+duration,saved_at,scope),earliest)


def _exchange_fixture(candidate: ExchangeCandidate, transport: ExchangeTransport, *, wall_clock=time.time) -> ExchangeOutcome:
    """Internal fixture-only operation. No provider credentials or real HTTP.

    A single candidate is consumed before dispatch even if the transport fails.
    A result with grant still requires independent verified identity and scope,
    protected storage, explicit user consent, plan eligibility and spend gate.
    """
    if not _valid_candidate(candidate):
        return ExchangeOutcome("invalid_candidate")
    try:
        form=candidate.exchange_form()
    except AuthorizationError:
        return ExchangeOutcome("consumed_or_expired")
    request=ExchangeRequest(TOKEN_ENDPOINT,"POST","application/x-www-form-urlencoded",
                            urlencode(form).encode("ascii"))
    try:
        response=transport.send(request)
    except Exception:
        return ExchangeOutcome("transport_uncertain")
    if (not isinstance(response,ExchangeResponse) or type(response.status)is not int
            or not 100<=response.status<=599):
        return ExchangeOutcome("invalid_response")
    status=response.status
    if (response.final_url!=TOKEN_ENDPOINT or type(response.redirects)is not int
            or response.redirects!=0 or 300<=status<400):
        return ExchangeOutcome("redirect_refused",status)
    if status==429:
        return ExchangeOutcome("paused_limit",status)
    if status in (401,403):
        return ExchangeOutcome("authorization_blocked",status)
    if 500<=status<=599:
        return ExchangeOutcome("provider_unavailable",status)
    if (not isinstance(response.content_type,str) or
            response.content_type.split(";",1)[0].strip().lower()!="application/json"):
        return ExchangeOutcome("invalid_response",status)
    try:
        d=_json(response.body)
        if status==400 and d.get("error")=="invalid_grant":
            return ExchangeOutcome("fresh_authorization_required",status)
        if status==400 and d.get("error")=="invalid_client":
            return ExchangeOutcome("client_configuration_error",status)
        if status!=200:
            return ExchangeOutcome("exchange_rejected",status)
        return ExchangeOutcome("unverified_grant",status,_grant(candidate,d,int(wall_clock())))
    except (ExchangeError,ValueError,OverflowError,TypeError):
        return ExchangeOutcome("invalid_response",status)
