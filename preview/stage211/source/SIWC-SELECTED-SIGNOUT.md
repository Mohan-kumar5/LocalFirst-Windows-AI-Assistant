# Stage112 – selected renewable-session revocation candidate
Official OpenAI reference (reviewed 2026-12-28):
https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
https://auth.openai.com/.well-known/openid-configuration

Trusted backend explicitly selects exact slot and revision, confirms sign-out,
and acquires the same protected per-slot lease as renewal. A durable version-4
revocation marker is written and read back before attempting network; tokens
are unavailable via ordinary loads/status, and no renewal may replace this
marker. Existing renewal quarantine can explicitly be cleared by this path.
No marker CAS success means no token request. All prior credentials remain
encrypted until exact marker cleanup; fresh reauthorization must match
client/subject/revision and post-marker time.

The existing strict HTTPS client accepts only the documented exact HTTPS
auth.openai.com/api/accounts/oauth/revoke form: refresh token, token type
hint refresh_token, issued client ID. Never sends access/ID token, scope,
secret, URL parameter, redirect, proxy, or alternate account. It verifies
TLS, timeout/size/framing, and exact path. Only an empty HTTP 200 from that
endpoint with no redirects confirms remote renewable-session revocation.
It does not claim global ChatGPT account logout or deletion of registered
client. HTTP 204, nonempty 200, redirect, malformed or transport/5xx failure
is not confirmed. Local tokens are cleared on the exact same marker revision
even when remote revocation unconfirmed, and returned status explicitly
distinguishes it; no automatic retry. User may disconnect app in ChatGPT
Settings. If no renewable token, only local sign-out is reported. A failed
cleanup leaves a protected unavailable marker or an uncertain store latch;
explicit recovery can retry using retained encrypted token and exact
marker revision. A late result cannot erase a newer reauthorization.

Tests exercise concrete HTTPS request construction via injected connection,
synthetic encrypted storage, separate selected slot, consent, wrong form,
token scope, exact empty 200 vs false success, failure, competing lease,
new revision during in-flight and reopen after failed local CAS. Actual
native marker/lease durability and real provider revocation remain untested.
Already-held token copies still require a production dispatch lease. No
runtime/UI login or inference route is enabled, no real token/account,
provider network, MILES or installed changes.
