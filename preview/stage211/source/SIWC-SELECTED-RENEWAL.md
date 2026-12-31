# Stage110 – selected registration renewal candidate
Original implementation, against the official protocol:
https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery
https://developers.openai.com/siwc/token-sharing-open-source/token-reference

A trusted backend explicitly selects one protected registration and supplies
its exact expected revision. Renewal is permitted only near expiry (<=120s,
including expired) with offline_access and an existing refresh token.
No automatic renewal, retry, fallback, account cycling or provider inference.
The existing fixed TLS token transport accepts exactly the refresh form
(grant_type, selected issued client_id, refresh_token, fixed resource),
omitting scope as documented, never placing the token in a URL or logs.
A per-slot protected native lock candidate is held across read, exchange,
and CAS, separate from the short storage lock. Mock cross-worker contention
verified; actual new native lock must be tested on Windows before live use.

The response must contain a fresh rotating refresh token and signed access
JWT, validated using the official fixed issuer metadata transport and the
shared strict RSA claim verifier against the original verified client,
subject, resource audience, granted scope and expiry. Grant escalation is
refused; access expiration clamped to signed expiry. The previously verified
ID token is retained only as historical account hint, not refreshed proof;
an unexpected changed ID token is refused pending a reviewed refresh ID
validation contract. Grant and expiry are committed atomically under a new
revision; stale result, cancellation, switch or concurrent sign-out cannot
reactivate the old profile. Existing ordinary sign-in still requires fresh
ID expiry. The same host-bound encrypted snapshot is reused.

Documented unusable-refresh errors clear only selected local tokens and
retain issued registration for explicit reauthorization. Invalid client
pauses with prior record retained for configuration repair; transient
failure or uncertain/unverified response retains prior record but blocks
another request using the same revision in this candidate. A lost or stale
response may have rotated the remote token; do not treat prior token as
usable after uncertainty. Persistent quarantine and dispatch lease are
still required before exposing actual inference. Explicit reauthorization
rather than blind retry is the safe recovery. Remote revoke-on-signout,
refresh ID-token variations and earliest_refresh_at policy remain future
review items. No live login/provider use enabled.

Tests use real generated RSA access JWTs and injected concrete HTTPS
connections, encrypted synthetic stores and lease contention; only the
dependency metadata is mocked in cloud. Prior actual pinned Windows crypto
and DPAPI dummy checks are separate evidence. No real account/network,
provider token, native Windows lease test or installed app change.
