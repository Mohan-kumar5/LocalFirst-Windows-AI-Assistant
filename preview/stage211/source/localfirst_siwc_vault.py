"""Protected record contract for manual ChatGPT registrations.

This is internal, offline code. A future native Windows adapter must implement
the protector and atomic store contracts. No native vault is enabled here.
Never expose records, secret-bearing objects or a vault interface to browser JS.
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from localfirst_siwc_identity import ISSUER, VerifiedIdentity

_MAX_RECORD = 196608
_MAX_SNAPSHOT = 2_000_000
_MAX_SEALED_SNAPSHOT = 3_000_000
_CLIENT = re.compile(r"oaiapp_[A-Za-z0-9_-]{1,240}\Z")
_REVISION = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+\Z")


class VaultError(ValueError):
    """Non-secret fixed errors."""


class Protector(Protocol):
    """Native current-user authenticated protection; context binds host/slot."""
    def protect(self, clear: bytes, context: bytes) -> bytes: ...
    def unprotect(self, sealed: bytes, context: bytes) -> bytes: ...


class AtomicSnapshotStore(Protocol):
    """Opaque bytes only. Production must provide cross-process atomic CAS."""
    def read(self) -> bytes | None: ...
    def compare_exchange(self, expected: bytes | None, replacement: bytes) -> bool: ...


@dataclass(frozen=True)
class TokenBundle:
    id_token: str = field(repr=False)
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    access_expires_at: int
    saved_at: int
    granted_scope: str = field(repr=False)


@dataclass(frozen=True)
class _Record:
    slot: int
    client_id: str = field(repr=False)
    subject: str = field(repr=False)
    revision: str = field(repr=False)
    email: str | None = field(repr=False)
    id_expires_at: int
    plan_scope_granted: bool
    tokens: TokenBundle = field(repr=False)


@dataclass(frozen=True)
class _QuarantinedRecord(_Record):
    """Encrypted retained tokens, unavailable to dispatch or another renewal."""
    quarantined_at: int


@dataclass(frozen=True)
class _RevocationPendingRecord(_QuarantinedRecord):
    """Durable sign-out marker, never accepted by renewal completion."""


@dataclass(frozen=True)
class _RevocationCandidate:
    slot:int
    client_id:str=field(repr=False)
    revision:str=field(repr=False)
    refresh_token:str|None=field(repr=False)


@dataclass(frozen=True)
class _SignedOutRegistration:
    """Token-free retained installation/slot registration, backend only."""
    slot: int
    client_id: str = field(repr=False)
    subject: str = field(repr=False)
    revision: str = field(repr=False)
    signed_out_at: int


@dataclass(frozen=True)
class _RegistrationBinding:
    slot: int
    client_id: str = field(repr=False)
    subject: str = field(repr=False)
    revision: str = field(repr=False)
    signed_in: bool
    signed_out_at: int | None
    renewal_quarantined: bool = False
    revocation_pending: bool = False


@dataclass(frozen=True)
class SlotStatus:
    slot: int
    saved: bool
    plan_scope_granted: bool
    access_expired: bool
    registered: bool
    renewal_quarantined: bool = False
    revocation_pending: bool = False
    # No token, account ID, email, revision or connection/spend assertion.


def open_windows_vault():
    """Fail closed until the native current-user adapter passes Windows tests."""
    raise VaultError("native Windows protected credential storage not enabled")


def _text(value, limit=1024):
    return (isinstance(value, str) and 0 < len(value) <= limit and bool(value.strip())
            and not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value))


def _token(value):
    return _text(value, 65536) and value.isascii() and not any(c.isspace() for c in value)


def _date(value):
    return type(value) is int and 0 < value < 2**53


def _slot(value):
    if type(value) is not int or not 1 <= value <= 5:
        raise VaultError("invalid manual account slot")


def _host(value):
    try:
        if not isinstance(value, str) or not value.startswith("urn:uuid:"):
            raise ValueError
        u = uuid.UUID(value[9:])
        if u.version != 4 or "urn:uuid:" + str(u) != value:
            raise ValueError
    except (ValueError, AttributeError):
        raise VaultError("invalid installation host") from None
    return value


def _pairs(items):
    result = {}
    for k, v in items:
        if k in result:
            raise VaultError("duplicate record field")
        result[k] = v
    return result


def _json(raw, limit):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= limit:
        raise VaultError("invalid protected record size")
    try:
        d = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (UnicodeError, ValueError, RecursionError):
        raise VaultError("invalid protected record format") from None
    if not isinstance(d, dict):
        raise VaultError("invalid protected record format")
    return d


def _encode(d):
    return json.dumps(d, sort_keys=True, separators=(",",":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _validate_binding(record):
    _slot(record.slot)
    if (not isinstance(record.client_id, str) or not _CLIENT.fullmatch(record.client_id)
            or not _text(record.subject) or not isinstance(record.revision, str)
            or not _REVISION.fullmatch(record.revision)):
        raise VaultError("invalid registration binding")


def _validate_record(record):
    _validate_binding(record)
    t = record.tokens
    if ((record.email is not None and not _text(record.email, 254))
            or not _date(record.id_expires_at) or type(record.plan_scope_granted) is not bool
            or not isinstance(t, TokenBundle) or not _token(t.id_token)
            or not _token(t.access_token)
            or (t.refresh_token is not None and not _token(t.refresh_token))
            or not _date(t.saved_at) or not _date(t.access_expires_at)
            or t.access_expires_at <= t.saved_at
            or not isinstance(t.granted_scope, str) or len(t.granted_scope) > 4096):
        raise VaultError("invalid credential record")
    if isinstance(record,_QuarantinedRecord) and (not _date(record.quarantined_at) or record.quarantined_at<t.saved_at):
        raise VaultError("invalid renewal quarantine time")
    scopes = t.granted_scope.split(" ") if t.granted_scope else []
    if len(scopes) > 64 or any(not _SCOPE.fullmatch(s) for s in scopes):
        raise VaultError("invalid granted scope")
    if record.plan_scope_granted != {"resource.invoke", "chatgpt.tokens.use.direct"}.issubset(scopes):
        raise VaultError("identity and scope evidence mismatch")


def _record_bytes(host, r):
    if isinstance(r, _SignedOutRegistration):
        _validate_binding(r)
        if not _date(r.signed_out_at):raise VaultError("invalid sign-out time")
        return _encode(dict(version=2, host=host, issuer=ISSUER, slot=r.slot,
                            client_id=r.client_id, subject=r.subject, revision=r.revision, signed_out_at=r.signed_out_at))
    _validate_record(r)
    t = r.tokens
    fields=dict(version=1, host=host, issuer=ISSUER, slot=r.slot, client_id=r.client_id,
                       subject=r.subject, revision=r.revision, email=r.email,
                       id_expires_at=r.id_expires_at, plan_scope_granted=r.plan_scope_granted,
                       id_token=t.id_token, access_token=t.access_token, refresh_token=t.refresh_token,
                       access_expires_at=t.access_expires_at, saved_at=t.saved_at,
                       granted_scope=t.granted_scope)
    if isinstance(r,_QuarantinedRecord):fields.update(version=4 if isinstance(r,_RevocationPendingRecord) else 3,quarantined_at=r.quarantined_at)
    raw=_encode(fields)
    if len(raw) > _MAX_RECORD:
        raise VaultError("credential record exceeds size limit")
    return raw


def _deserialize(host, slot, raw):
    d = _json(raw, _MAX_RECORD)
    if type(d.get("version")) is int and d["version"] == 2:
        if (set(d) != {"version","host","issuer","slot","client_id","subject","revision","signed_out_at"}
                or d["host"] != host or d["issuer"] != ISSUER or d["slot"] != slot):
            raise VaultError("protected registration binding mismatch")
        r = _SignedOutRegistration(d["slot"], d["client_id"], d["subject"], d["revision"], d["signed_out_at"])
        _validate_binding(r)
        if not _date(r.signed_out_at):raise VaultError("invalid sign-out time")
        return r
    expected = {"version","host","issuer","slot","client_id","subject","revision","email",
                "id_expires_at","plan_scope_granted","id_token","access_token","refresh_token",
                "access_expires_at","saved_at","granted_scope"}
    version=d.get("version")
    if version in (3,4):expected.add("quarantined_at")
    if (set(d) != expected or type(version) is not int or version not in (1,3,4)
            or d["host"] != host or d["issuer"] != ISSUER or d["slot"] != slot):
        raise VaultError("protected registration binding mismatch")
    args = (d["slot"],d["client_id"],d["subject"],d["revision"],d["email"],
                d["id_expires_at"],d["plan_scope_granted"],
                TokenBundle(d["id_token"],d["access_token"],d["refresh_token"],
                            d["access_expires_at"],d["saved_at"],d["granted_scope"]))
    r=(_RevocationPendingRecord if version==4 else _QuarantinedRecord)(*args,d["quarantined_at"]) if version in (3,4) else _Record(*args)
    _validate_record(r)
    return r


class _ProtectedSlotRecords:
    """Trusted backend record logic; use only a tested native adapter in production.

    Protected per-slot records are committed in one opaque, atomic snapshot so
    duplicate registrations cannot win a competing update on two slots. No
    durable plaintext, no plain-text backup, no automatic retry or slot cycling.
    """
    def __init__(self, installation_host_id: str, protector: Protector, store: AtomicSnapshotStore):
        self._host = _host(installation_host_id)
        self._protector = protector
        self._store = store
        self._lock = threading.RLock()
        self._uncertain = False

    def _context(self, slot):
        return f"LocalFirst|SIWC|v1|{self._host}|{slot}".encode("ascii")

    def _snapshot_context(self):
        return f"LocalFirst|SIWC|v1|{self._host}|snapshot".encode("ascii")

    def _unprotect(self, slot, sealed):
        try:
            return _deserialize(self._host,slot,self._protector.unprotect(sealed,self._context(slot)))
        except Exception:
            raise VaultError("protected registration unreadable") from None

    def _read(self):
        if self._uncertain:
            raise VaultError("credential storage state uncertain; recovery required")
        try:
            raw = self._store.read()
        except Exception:
            raise VaultError("credential storage unavailable") from None
        if raw is None:
            return None, {}, {}
        # Authenticate the complete index as well as each individual slot;
        # untrusted outer metadata cannot drop/move a protected registration.
        try:
            if not isinstance(raw, bytes) or not 0 < len(raw) <= _MAX_SEALED_SNAPSHOT:
                raise VaultError("invalid snapshot size")
            d = _json(self._protector.unprotect(raw,self._snapshot_context()), _MAX_SNAPSHOT)
        except Exception:
            raise VaultError("protected snapshot unreadable") from None
        if set(d) != {"version","slots"} or type(d["version"]) is not int or d["version"] != 1 or not isinstance(d["slots"],dict):
            raise VaultError("invalid protected snapshot")
        sealed, records = {}, {}
        for k,v in d["slots"].items():
            if k not in {"1","2","3","4","5"} or not isinstance(v,str) or len(v)>400000:
                raise VaultError("invalid protected slot")
            try:
                ciphertext=base64.b64decode(v.encode("ascii"),validate=True)
            except (ValueError,UnicodeError):
                raise VaultError("invalid protected slot encoding") from None
            if not ciphertext or base64.b64encode(ciphertext).decode("ascii") != v:
                raise VaultError("invalid protected slot encoding")
            slot=int(k)
            sealed[slot]=ciphertext
            records[slot]=self._unprotect(slot,ciphertext)
        ids=[r.client_id for r in records.values()]
        if len(set(ids)) != len(ids):
            raise VaultError("duplicate protected registration")
        return raw,sealed,records

    def _seal(self, record):
        clear=_record_bytes(self._host,record)
        try:
            sealed=self._protector.protect(clear,self._context(record.slot))
            if not isinstance(sealed,bytes) or not 0 < len(sealed) <= 300000 or sealed==clear:
                raise VaultError("invalid protected bytes")
            if self._protector.unprotect(sealed,self._context(record.slot))!=clear:
                raise VaultError("protected readback mismatch")
        except Exception:
            raise VaultError("credential protection failed") from None
        return sealed

    def _commit(self, original, sealed):
        clear=_encode({"version":1,"slots":{str(k):base64.b64encode(v).decode("ascii") for k,v in sealed.items()}})
        if len(clear)>_MAX_SNAPSHOT:
            raise VaultError("protected snapshot exceeds size limit")
        try:
            replacement=self._protector.protect(clear,self._snapshot_context())
            if (not isinstance(replacement,bytes) or not 0 < len(replacement) <= _MAX_SEALED_SNAPSHOT
                    or replacement==clear or self._protector.unprotect(replacement,self._snapshot_context())!=clear):
                raise VaultError("protected snapshot readback mismatch")
        except Exception:
            raise VaultError("credential snapshot protection failed") from None
        try:
            committed=self._store.compare_exchange(original,replacement)
        except Exception:
            self._uncertain=True
            raise VaultError("credential storage commit uncertain") from None
        if committed is not True:
            if committed is False:
                raise VaultError("credential storage changed; no update made")
            self._uncertain=True
            raise VaultError("credential storage commit uncertain")
        try:
            observed,_,_=self._read()
            if observed!=replacement:
                raise VaultError("protected readback mismatch")
        except Exception:
            self._uncertain=True
            raise VaultError("credential storage readback uncertain") from None

    def save(self, identity: VerifiedIdentity, tokens: TokenBundle, *, expected_revision: str | None = None):
        """Create/rotate a live fixture record. Not a reauthorization."""
        return self._save(identity,tokens,expected_revision=expected_revision)

    def reauthorize_selected(self, identity: VerifiedIdentity, tokens: TokenBundle, *,
                             expected_revision: str, authorization_started_at: int):
        """Explicit fresh authorization fixture path, not token refresh.

        Caller must supply a trusted timestamp from a new verified attempt;
        this offline storage contract does not prove the actual identity flow.
        """
        if not _date(authorization_started_at):
            raise VaultError("fresh authorization time required")
        return self._save(identity,tokens,expected_revision=expected_revision,
                          authorization_started_at=authorization_started_at)

    def _save(self, identity, tokens, *, expected_revision=None, authorization_started_at=None):
        """Persist solely after live verified identity and trusted token response.

        New slot must be empty. Replacement must match current revision, issuer,
        issued client and subject. Any stale update is rejected.
        """
        if (not isinstance(identity,VerifiedIdentity) or identity.issuer!=ISSUER or not isinstance(tokens,TokenBundle)
                or not _date(tokens.saved_at) or not _date(identity.expires_at) or identity.expires_at<=tokens.saved_at):
            raise VaultError("verified identity required")
        slot=identity.slot
        _slot(slot)
        with self._lock:
            original,sealed,records=self._read()
            current=records.get(slot)
            if current is None:
                if authorization_started_at is not None or expected_revision is not None:
                    raise VaultError("selected registration no longer exists")
            elif (expected_revision!=current.revision or identity.client_id!=current.client_id
                  or identity.subject!=current.subject):
                raise VaultError("selected registration binding or revision mismatch")
            if isinstance(current,(_SignedOutRegistration,_QuarantinedRecord)):
                unavailable_at=current.quarantined_at if isinstance(current,_QuarantinedRecord) else current.signed_out_at
                if (authorization_started_at is None or authorization_started_at<=unavailable_at
                        or not isinstance(tokens,TokenBundle) or not _date(tokens.saved_at)
                        or tokens.saved_at<authorization_started_at):
                    raise VaultError("new explicit authorization after sign-out required")
            elif authorization_started_at is not None:
                raise VaultError("selected registration is not signed out")
            if any(k!=slot and r.client_id==identity.client_id for k,r in records.items()):
                raise VaultError("registration already saved in another slot")
            r=_Record(slot,identity.client_id,identity.subject,secrets.token_urlsafe(32),
                      identity.email,identity.expires_at,identity.plan_scope_granted,tokens)
            sealed[slot]=self._seal(r)
            self._commit(original,sealed)
            return r.revision

    def refresh_lease(self,slot):
        _slot(slot)
        lease=getattr(self._store,'refresh_lease',None)
        if not callable(lease):raise VaultError("protected session renewal lease unavailable")
        return lease(slot)

    def begin_renewal(self,slot,expected_revision,*,now):
        """Durably quarantine before the network can receive a refresh token.

        A crash, lost response or later failed CAS cannot leave the previous
        token set available through the normal read/dispatch path. Caller
        holds per-slot renewal lease. No automatic restoration on restart.
        """
        _slot(slot)
        if not _date(now):raise VaultError("invalid renewal time")
        with self._lock:
            original,sealed,records=self._read()
            r=records.get(slot)
            if (type(r) is not _Record or r.revision!=expected_revision or now<r.tokens.saved_at
                    or not r.tokens.refresh_token or "offline_access" not in r.tokens.granted_scope.split()
                    or r.tokens.access_expires_at>now+120):
                raise VaultError("selected renewal already unavailable")
            q=_QuarantinedRecord(r.slot,r.client_id,r.subject,secrets.token_urlsafe(32),r.email,
                                 r.id_expires_at,r.plan_scope_granted,r.tokens,now)
            sealed[slot]=self._seal(q);self._commit(original,sealed)
            return q.revision

    def rotate_verified(self,renewal,*,expected_revision):
        from localfirst_siwc_refresh import VerifiedAccessRenewal
        if type(renewal) is not VerifiedAccessRenewal:raise VaultError("verified renewal required")
        slot=renewal.slot;_slot(slot)
        with self._lock:
            original,sealed,records=self._read()
            r=records.get(slot);t=renewal.tokens
            if (type(r) is not _QuarantinedRecord or r.revision!=expected_revision or r.client_id!=renewal.client_id
                or r.subject!=renewal.subject or type(t) is not TokenBundle or t.id_token!=r.tokens.id_token
                or not r.tokens.refresh_token or not t.refresh_token or t.refresh_token==r.tokens.refresh_token
                or t.saved_at<r.quarantined_at or not set(t.granted_scope.split()).issubset(r.tokens.granted_scope.split())):
                raise VaultError("selected renewal binding changed")
            next_record=_Record(slot,r.client_id,r.subject,secrets.token_urlsafe(32),r.email,r.id_expires_at,
                {"resource.invoke","chatgpt.tokens.use.direct"}.issubset(t.granted_scope.split()),t)
            sealed[slot]=self._seal(next_record);self._commit(original,sealed)
            return next_record.revision

    def load_selected(self, slot):
        """Only a signed-in record, for trusted backend; never public UI.

        A signed-out registration is deliberately indistinguishable from
        a missing token record here. This cannot revoke previously loaded
        in-memory copies; production dispatch/refresh leases remain a gate.
        """
        _slot(slot)
        with self._lock:
            r = self._read()[2].get(slot)
            return r if type(r) is _Record else None

    def load_registration(self, slot):
        """Token-free protected registration for explicit reauthorization."""
        _slot(slot)
        with self._lock:
            r = self._read()[2].get(slot)
            return (_RegistrationBinding(r.slot, r.client_id, r.subject, r.revision,
                                         type(r) is _Record,
                                         r.quarantined_at if isinstance(r,_QuarantinedRecord) else (r.signed_out_at if isinstance(r,_SignedOutRegistration) else None),
                                         isinstance(r,_QuarantinedRecord),isinstance(r,_RevocationPendingRecord)) if r is not None else None)

    def status(self, now):
        if not _date(now):
            raise VaultError("invalid status time")
        with self._lock:
            records=self._read()[2]
            output=[]
            for s in range(1,6):
                r=records.get(s)
                active=type(r) is _Record
                output.append(SlotStatus(s,active,r.plan_scope_granted if active else False,
                                         r.tokens.access_expires_at<=now if active else False,
                                         r is not None,isinstance(r,_QuarantinedRecord),isinstance(r,_RevocationPendingRecord)))
            return tuple(output)

    def begin_revocation(self,slot,expected_revision,*,now):
        """Persist unavailable sign-out marker before sending renewable token.

        Caller holds the same per-slot lease as renewal. A previous orphaned
        marker can be selected explicitly; issue a unique new revision. Never
        expose this candidate or its token outside trusted backend.
        """
        _slot(slot)
        if not _date(now):raise VaultError("invalid sign-out time")
        with self._lock:
            original,sealed,records=self._read();r=records.get(slot)
            if (not isinstance(r,_Record) or r.revision!=expected_revision or now<r.tokens.saved_at
                    or isinstance(r,_QuarantinedRecord) and now<r.quarantined_at):
                raise VaultError("selected sign-out binding changed")
            if bool(r.tokens.refresh_token)!=("offline_access" in r.tokens.granted_scope.split()):
                raise VaultError("protected renewable scope mismatch")
            q=_RevocationPendingRecord(r.slot,r.client_id,r.subject,secrets.token_urlsafe(32),r.email,
                    r.id_expires_at,r.plan_scope_granted,r.tokens,now)
            sealed[slot]=self._seal(q);self._commit(original,sealed)
            return _RevocationCandidate(slot,q.client_id,q.revision,q.tokens.refresh_token)

    def sign_out_selected(self, slot, expected_revision, *, now):
        """Atomically remove local token fields, retain installation binding.

        No remote revocation, secure erasure, or cancellation of an already
        loaded token claimed. No native adapter or live account enabled.
        Return new revision for explicit fresh authorization or forget.
        """
        _slot(slot)
        if not _date(now):raise VaultError("invalid sign-out time")
        with self._lock:
            original,sealed,records=self._read()
            r=records.get(slot)
            if (not isinstance(r,_Record) or r.revision!=expected_revision or now<r.tokens.saved_at
                    or isinstance(r,_QuarantinedRecord) and now<r.quarantined_at):
                raise VaultError("selected signed-in registration or revision mismatch")
            signed_out=_SignedOutRegistration(r.slot,r.client_id,r.subject,secrets.token_urlsafe(32),now)
            sealed[slot]=self._seal(signed_out)
            self._commit(original,sealed)
            return signed_out.revision

    def forget_registration(self, slot, expected_revision, *, confirmed=False):
        """Separate, explicit local deletion of a signed-out registration only."""
        _slot(slot)
        if confirmed is not True:
            raise VaultError("explicit forget registration confirmation required")
        with self._lock:
            original,sealed,records=self._read()
            r=records.get(slot)
            if not isinstance(r,_SignedOutRegistration) or r.revision!=expected_revision:
                raise VaultError("sign out first or select current registration revision")
            del sealed[slot]
            self._commit(original,sealed)
