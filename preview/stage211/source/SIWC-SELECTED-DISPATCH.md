# Stage113 – selected inference lease candidate (injected transport only)
Official reference checked 2026-12-28:
https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
The documented selected-account public paths are GET /v1/models and
POST /v1/responses at api.openai.com, with OAuth access-token Bearer
authorization, store=false, stream=true, and completion event required.

The internal candidate has no real connection factory by default and no
server/UI/live credentials path. Explicit selection binds slot, issued client
ID and protected revision; explicit catalog request obtains visible model
slugs for that revision only. A separate, one-use 60s text request ticket
requires exact current catalog model, selected account and per-request
plan-permission consent. No other history/files, tools, account fallback,
or token cache. The payload is bounded single user text, store=false,
stream=true; a token is only loaded under the same native per-slot lease
used for renewal/revocation. Protected state (plan scopes, expiry, exact
selected revision and availability) is re-opened immediately before wire
dispatch and on bounded stream reads; any marker/sign-out or stale result
refuses or discards it. This is a candidate, not a real account integration:
actual production sign-in/reauth and dispatch must all honor the lease;
an already-sent request cannot be retracted or guaranteed unbilled.
No real endpoint call or native lease execution was performed.

Bounded direct TLS request construction through injected HTTPS connection,
fixed host and paths, no redirect/proxy/retry, 30s deadline, 32KB body and
256KB response cap, bounded SSE events. OS DNS may block beyond deadline;
no call after the deadline. Returns text only after terminal response.completed
with completed status; drops partial/failed or stale data. No UI streaming yet.
HTTP 429 or typed streaming usage-limit pauses the whole controller across
slot switches; transport uncertainty stops this controller rather than retry.
Persistent quota recovery and actual provider entitlement/usage approval are
still separate gates, not bypassable fallback. No native model claim.

Test with injected concrete HTTP boundary, encrypted synthetic store and
mock per-slot lease. Initial access-token claim proof, real entitlement,
native lease coordination with all callers, actual model catalog/inference
and remote account authorization remain unverified. No credentials, network
OAuth, MILES, installation or provider inference.
