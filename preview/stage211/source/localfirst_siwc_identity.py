"""Offline, original SIWC identity verifier; not an authentication endpoint.

Only trusted backend code may supply the issuer's JWKS and the token endpoint's
granted scope. This module does not download keys, exchange a code, persist
credentials, grant inference access, or approve additional spend.

The public entry point refuses the old JOSE dependency in the development
environment. The private verifier is exercised only with synthetic test keys.
"""
from __future__ import annotations

import base64
import hmac
import json
import re
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version

from localfirst_siwc import ExchangeCandidate

ISSUER = "https://auth.openai.com"
JWKS_URI = ISSUER + "/.well-known/jwks.json"
_ALGORITHM = "RS256"
# Latest documented stable release at research time. Re-review before enabling
# any live transport; a documented version is not a guarantee against vulnerabilities.
_REVIEWED_JWT = "2.15.1"
_REVIEWED_CRYPTO = "51.0.1"
_B64 = re.compile(r"[A-Za-z0-9_-]+\Z")
_CLIENT = re.compile(r"oaiapp_[A-Za-z0-9_-]{1,240}\Z")
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+\Z")


class IdentityError(ValueError):
    """Fixed, non-sensitive error. Never include a raw response or token."""


@dataclass(frozen=True)
class VerifiedIdentity:
    slot: int
    client_id: str
    issuer: str
    subject: str = field(repr=False)
    expires_at: int
    email: str | None = field(default=None, repr=False)
    plan_scope_granted: bool = False


def _dependencies():
    """Public verification is disabled until reviewed dependencies are present."""
    try:
        installed = version("PyJWT")
        crypto_version = version("cryptography")
    except PackageNotFoundError:
        raise IdentityError("reviewed identity verification dependencies missing") from None
    if installed != _REVIEWED_JWT:
        raise IdentityError("identity verification dependency requires security update")
    if crypto_version != _REVIEWED_CRYPTO:
        raise IdentityError("unreviewed cryptography dependency")


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise IdentityError("duplicate JSON field")
        result[key] = value
    return result


def _constant(_):
    raise IdentityError("invalid JSON number")


def _json_object(data: bytes, limit: int):
    if not isinstance(data, bytes) or not 0 < len(data) <= limit:
        raise IdentityError("invalid JSON size")
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise IdentityError("invalid JSON object") from None
    if not isinstance(result, dict):
        raise IdentityError("expected JSON object")
    return result


def _segment(value: str, limit: int) -> bytes:
    if not isinstance(value, str) or not 0 < len(value) <= limit or not _B64.fullmatch(value):
        raise IdentityError("invalid encoded value")
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, UnicodeError):
        raise IdentityError("invalid encoded value") from None
    if base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=") != value:
        raise IdentityError("noncanonical encoded value")
    return decoded


def _text(value, maximum=1024):
    return (isinstance(value, str) and 0 < len(value) <= maximum
            and bool(value.strip()) and not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value))


def _scopes(value: str) -> frozenset[str]:
    if not isinstance(value, str) or len(value) > 4096:
        raise IdentityError("invalid granted scope")
    if not value:
        return frozenset()
    scopes = value.split(" ")
    if len(scopes) > 64 or any(not _SCOPE.fullmatch(s) for s in scopes):
        raise IdentityError("invalid granted scope")
    return frozenset(scopes)


def verify_identity(candidate: ExchangeCandidate, id_token: str, *, issuer_jwks_json: bytes,
                    granted_scope: str, expected_subject: str | None = None) -> VerifiedIdentity:
    """Requires current reviewed dependency; caller must establish JWKS provenance.

    Returning attempts require the previously verified subject for that selected
    registration. This result only proves signed identity and scope evidence,
    not token usability, subscription eligibility, or a no-extra-charge setting.
    """
    _dependencies()
    return _verify_offline(candidate, id_token, issuer_jwks_json, granted_scope, expected_subject)


def _verify_offline(candidate, id_token, issuer_jwks_json, granted_scope, expected_subject=None):
    # Isolated synthetic tests on older installed libraries use this private
    # implementation. Never call it directly in a runtime sign-in flow.
    import jwt
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

    if (not isinstance(candidate, ExchangeCandidate) or type(candidate.slot) is not int
            or not 1 <= candidate.slot <= 5 or not isinstance(candidate.client_id, str)
            or not _CLIENT.fullmatch(candidate.client_id) or not _text(candidate.nonce, 256)
            or type(candidate.returning) is not bool):
        raise IdentityError("invalid pending registration")
    if candidate.returning:
        if not _text(expected_subject):
            raise IdentityError("returning identity required")
    elif expected_subject is not None:
        raise IdentityError("unexpected returning identity")
    scopes = _scopes(granted_scope)
    claims = _signed_claims(id_token,issuer_jwks_json,candidate.client_id,["iss","aud","sub","exp","iat","nonce"])
    nonce = claims.get("nonce")
    sub = claims.get("sub")
    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else aud
    if (not _text(nonce, 256) or not hmac.compare_digest(nonce.encode(), candidate.nonce.encode())
            or not _text(sub) or not isinstance(audiences, list)
            or not all(_text(a, 256) for a in audiences)
            or len(set(audiences)) != len(audiences) or candidate.client_id not in audiences
            or ((len(audiences) > 1 or "azp" in claims) and claims.get("azp") != candidate.client_id)
            or ("sid" in claims and not _text(claims["sid"]))):
        raise IdentityError("identity claims mismatch")
    if candidate.returning and not hmac.compare_digest(sub.encode(), expected_subject.encode()):
        raise IdentityError("returning identity mismatch")
    email = claims.get("email")
    if claims.get("email_verified") is not True or not _text(email, 254):
        email = None
    return VerifiedIdentity(candidate.slot, candidate.client_id, ISSUER, sub, claims["exp"], email,
                            {"resource.invoke", "chatgpt.tokens.use.direct"}.issubset(scopes))


def _signed_claims(id_token,issuer_jwks_json,audience,required):
    import jwt
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
    if not isinstance(id_token, str) or not 0 < len(id_token) <= 65536:
        raise IdentityError("invalid identity token size")
    pieces = id_token.split(".")
    if len(pieces) != 3:
        raise IdentityError("invalid identity token")
    header = _json_object(_segment(pieces[0], 8192), 8192)
    # Validate structure/duplicate claims before passing untrusted content to
    # the library, but NEVER use unverified payload as identity.
    untrusted = _json_object(_segment(pieces[1], 60000), 60000)
    _segment(pieces[2], 2048)
    if (header.get("alg") != _ALGORITHM or not _text(header.get("kid"), 256)
            or any(k in header for k in ("jku", "jwk", "x5u", "x5c", "crit", "b64"))):
        raise IdentityError("invalid signing header")
    for date in ("iat", "exp"):
        if type(untrusted.get(date)) is not int or not 0 < untrusted[date] < 2**53:
            raise IdentityError("invalid token time claim")
    if "nbf" in untrusted and (type(untrusted["nbf"]) is not int or not 0 < untrusted["nbf"] < 2**53):
        raise IdentityError("invalid token time claim")
    if untrusted["exp"] <= untrusted["iat"]:
        raise IdentityError("invalid token lifetime")
    keys = _json_object(issuer_jwks_json, 262144).get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= 64 or any(not isinstance(k, dict) for k in keys):
        raise IdentityError("invalid issuer signing keys")
    matches = [k for k in keys if k.get("kid") == header["kid"]]
    if len(matches) != 1:
        raise IdentityError("unknown or ambiguous signing key")
    jwk = matches[0]
    if (jwk.get("kty") != "RSA" or jwk.get("alg", _ALGORITHM) != _ALGORITHM
            or jwk.get("use", "sig") != "sig"
            or ("key_ops" in jwk and jwk["key_ops"] != ["verify"])
            or any(k in jwk for k in ("d", "p", "q", "dp", "dq", "qi", "oth", "k"))):
        raise IdentityError("invalid issuer signing key")
    n = int.from_bytes(_segment(jwk.get("n"), 1400), "big")
    e = int.from_bytes(_segment(jwk.get("e"), 8), "big")
    if not 2048 <= n.bit_length() <= 8192 or not 3 <= e <= 2147483647 or e % 2 != 1:
        raise IdentityError("invalid RSA key size or exponent")
    try:
        # Supply only the validated public RSA fields; no attacker-supplied
        # algorithms, PEM strings, private key fields or URLs.
        key = jwt.PyJWK.from_dict({"kty":"RSA", "n":jwk["n"], "e":jwk["e"]},
                                  algorithm=_ALGORITHM).key
        if not isinstance(key, RSAPublicKey):
            raise IdentityError("invalid RSA public key")
        claims = jwt.decode(id_token, key=key, algorithms=[_ALGORITHM], issuer=ISSUER,
                            audience=audience,
                            options={"require":required}, leeway=5)
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError, RecursionError):
        raise IdentityError("identity signature or claims invalid") from None

    return claims

def verify_access_binding(access_token,issuer_jwks_json,*,client_id,subject,granted_scope,saved_at,expires_at,now):
    """Verify the signed access token, not the token response's assertions.
    Returns conservative expiry; opaque provider metadata is never interpreted.
    This is not evidence of subscription eligibility or actual remaining usage.
    """
    from localfirst_siwc import RESOURCE,SCOPES
    if (not _text(client_id,256) or not _CLIENT.fullmatch(client_id) or not _text(subject)
            or any(type(t) is not int or not 0<t<2**53 for t in (saved_at,expires_at,now))
            or not saved_at<=now<expires_at<=saved_at+3600):
        raise IdentityError('Access binding receipt expired or invalid')
    scopes=_scopes(granted_scope)
    if len(granted_scope.split())!=len(scopes) or not scopes.issubset(set(SCOPES.split())):
        raise IdentityError('Access grant scope refused')
    claims=_signed_claims(access_token,issuer_jwks_json,RESOURCE,
        ['iss','aud','sub','iat','exp','nbf','jti','client_id','scope','https://api.openai.com/auth'])
    meta=claims.get('https://api.openai.com/auth')
    if (claims.get('aud')!=RESOURCE or claims.get('client_id')!=client_id or claims.get('sub')!=subject
            or _scopes(claims.get('scope'))!=scopes or len(claims['scope'].split())!=len(scopes)
            or not saved_at-120<=claims['iat']<=saved_at+5
            or not now<claims['exp']<=claims['iat']+3605 or not claims['nbf']<=now
            or not _text(claims['jti'],256) or type(meta) is not dict
            or any(not isinstance(meta.get(k),str) or not meta[k] for k in ('per_user_salt','encrypted_auth_metadata'))):
        raise IdentityError('Signed access token binding refused')
    return min(expires_at,claims['exp'])
