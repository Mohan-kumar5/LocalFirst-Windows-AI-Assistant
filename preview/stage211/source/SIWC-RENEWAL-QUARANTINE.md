# Stage111 – durable renewal quarantine before provider dispatch

Stage110 held a process-local blocked-revision set, but after a crash or
restart the encrypted previous credentials could still be loaded. Stage111
atomically writes a version-3 host/slot/client/subject-bound protected
quarantine record before dispatching any refresh. The existing encrypted
token set is retained inside protected storage, with a new revision and
quarantine time. The previous token set is NOT returned by load_selected,
not reported saved/plan ready, and cannot initiate a second refresh, even
through a new store instance. Other records are unchanged. The candidate
holds the selected per-slot lease from before marker publication through
reply and verified CAS. No request is issued if the marker commit fails.
There is no automatic resume, retry, fallback, or rollback of a marker.

A valid signed replacement may atomically replace only that exact marker
revision. A stale callback, canceled/switch selection, invalid signature,
uncertain transport, transient or configuration failure, or failed final
commit leaves it quarantined (or a newer explicitly reauthorized revision
untouched). Confirmed terminal refresh errors clear selected encrypted
tokens and retain the account/client mapping. Explicit fresh authorization
after the quarantine time, same selected issued client and signed subject,
is the only sign-in recovery path; explicit sign-out can clear the marker
without a network claim. Uncertain credentials are never passed to the
renderer or returned by public status; only a boolean quarantine indicator
is added. No failure text contains tokens. Old software does not understand
version 3 and must fail closed, not be downgraded over the store.

This does not revoke old in-memory copies already held before marker write.
Actual dispatch lease and remote revocation are still required; all live
account and inference gates remain disabled. Native DPAPI/NTFS transaction,
cross-process lease and crash durability for the new marker are unverified.
Synthetic tests use encrypted fixtures and independent reopened record
instances, actual signed dummy access tokens, injected HTTPS, and mocked
per-slot lease contention. No actual provider request, token, account,
MILES or installed application change.
