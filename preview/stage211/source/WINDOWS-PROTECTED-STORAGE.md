# Stage102 – protected native storage candidate, not live account sign-in

Added direct Windows current-user DPAPI plus owner-only protected snapshot store.
No dependency install, model, credentials, browser or real provider transport.
The existing DPAPI module clears writable native input/output buffers and frees
OS-allocated buffers; Python immutable strings/bytes are not guaranteed erased.
The existing open_windows_vault() and real sign-in entry point remain disabled.

localfirst_windows_vault._open_candidate(folder) is a trusted internal backend
candidate (not a route). It creates a dedicated directory on a local fixed NTFS
volume, verifies the current process user SID, protected DACL and sole access
ACE (exact full access, no inheritance) for the directory and every file. Checks
owner, local disk, ordinary file/dir kind, volume/index identity, one link for
files, reparse attributes; holds directory ancestor handles without DELETE
sharing. Uses an exclusive lock file, bound opaque bytes, fresh exact CAS,
separate unique encrypted temp, flushed write, same-volume MoveFileEx replace
and independently reopened identity and bytes. No blind retry, plaintext
backup or migration. Uncertain commit refuses further reads until recovery.
A failed operation may leave an encrypted temp file; no automatic unsafe
cleanup. All cooperating processes must use this store/lock.

Separate protected installation record contains stable random host UUID plus
unbound client IDs for user-selected slots (not connected status). Profile
records retain the signed identity/client/slot and revision checks of SIWC.
The selected-profile fixture optionally persists the validated callback ID
before exchange and reads it across restart; only a verified account record
may be selected. A cleanup failure after successful record save is reported
separately. No record/token/client ID goes into the renderer. This is not a
generic provider API key store. Provider-specific identity, secure backend
dispatch/revocation, refresh lease serialization and cross-process enrollment
coordination remain gates.

## Next native test, separately authorized only

Run the fixed synthetic data-only function synthetic_storage_self_test with
a NEW unique hover-dpapi-synthetic-... folder below an existing explicitly
approved test root. No real credentials, sign-in, network, app changes or
dependency downloads. Verify native DPAPI round trip and wrong entropy/tamper,
installation UUID, enrollment and profile restart, stale revision refusal,
sign-out, real owner-only DACL, deliberate synthetic hardlink/reparse/ACL
rejection, and cross-process CAS contention. Document any platform failure;
do not relax safety controls or run automatically in the normal suite. Native
function currently uses fixed dummy data and no network; native adversarial
tests are still to be performed.

Windows security boundary is local current user, not same-user malware/admin
or disk rollback defense. Exact API call/permission behavior and filesystem
durability are unverified on target Windows; open/live sign-in remain blocked.
There is no claim of crash-proof transactions, secure deletion or cross-account
quota routing. Explicit protected store configuration/consent, reviewed pinned
JWT dependencies, signed issuer JWKS handling, fresh identity, and official
provider eligibility are independently required.

Primary Microsoft references (checked 2026-12-28):
- https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata
- https://learn.microsoft.com/windows/desktop/api/dpapi/nf-dpapi-cryptunprotectdata
- https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getsecurityinfo
- https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew
- https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw
