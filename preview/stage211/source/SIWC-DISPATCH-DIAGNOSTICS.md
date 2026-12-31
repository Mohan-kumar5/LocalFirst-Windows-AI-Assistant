# Stage122 selected dispatch diagnostics
Parent-reported authorized Stage121 selected catalog attempt failed (exit1,
no visible model slugs, no known HTTP status), durable usage ready -> pending.
No inference, retry, reset or credential change authorized or performed here.
The actual cause is unknown. The old dispatch collapsed distinct failures
after reservation: connection failure before any request, malformed/invalid
HTTP200 catalog, final durable usage CAS failure after valid catalog. These
produce the same pending/refused result in independent offline fixtures.
The new in-memory diagnostic exposes only fixed operation/phase, validated
numeric HTTP status if parsed, active protected reread state, reservation
attempted/confirmed, whether request boundary reached (not delivery proof),
bounded body complete flag and final usage commit attempted/confirmed.
No raw exception text, credential, account ID, token, URL/header, prompt/model
or response body is included. Operator failure prints only allowlisted phase,
numeric status/absence and fixed flags; no account switching or retry.
Pre-reservation selection/usage lease/credential/dependency/issuer/signature
phases distinguished from reservation, post-reservation protected reread,
TLS/connect/factory, first request boundary, headers/framing/body, parser,
post-response reread and final commit. An attempted but unconfirmed CAS is
uncertain, not proof of a durable pending marker. A confirmed pending marker
with no final confirmed commit remains blocked; never infer billing outcome.
Current pending real usage must not be reset automatically; actual provider
usage review and explicitly authorized recovery policy are required.
No new actual provider/native calls. Real CPython HTTPResponse over offline
socketpair tests distinguish HTTP200 parser/CAS failure and truncated body; no
TLS handshake claim. Existing-only native lock design refusal test uses an
injected mock. No proof of exact real failure cause or actual login/model
quality. Production app live provider routes remain disabled.
