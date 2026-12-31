# Stage109 – selected registration end-to-end candidate

The existing local one-shot callback, PKCE/nonce state, exact TLS token
exchange, official issuer metadata verifier and protected storage are now
composed in an internal selected-registration candidate. A future trusted
native backend supplies the verified vault and protected enrollment store.
No actual user-facing login route or browser opener is enabled here.
Separate explicit sign-in and plan-permission request consent is required
before creating a listener; current request scopes include plan use.
No consent means no listener or token request. A valid identity-only grant
is recorded with plan_scope_granted=False; it cannot enable inference.
Grant scope comes from the token response, never from callback claims.

The callback accepts an optional issuer parameter only if it exactly matches
the official issuer; mismatched issuer consumes the valid-state attempt and
refuses it. Duplicate issued client IDs across slots or pending enrollment
records are rejected before exchange. Same subject on separate issued
clients is not assumed to be the same workspace; subject/email are not
workspace identifiers. Returning slot/client/subject and revision must match.
A cancelled or stale exchange result is refused before metadata access and
again before persistence; no retry or fallback. Protected-store uncertainty
invalidates active/pending state, closes the listener, returns redacted
unavailable status. No token, subject, callback state, code or client ID is
returned to UI or logs.

Tests use real local HTTP callback, injected concrete HTTPS connection
responses for token/discovery/JWKS, signed synthetic RSA identity, protected
synthetic encrypted vault and enrollment store. Cloud version lookup only
is mocked; pinned dependency and native DPAPI dummy tests were verified
separately on MILES in Stage107. No real account, OAuth network or native
dialog. Actual issuer GET transport, serialized refresh/revocation and
dispatch leases, provider entitlement and explicit user approval to use
real credentials remain required. Sign-in entry point remains disabled.

Official reference:
https://developers.openai.com/siwc/token-sharing-open-source/sign-in
https://auth.openai.com/.well-known/openid-configuration
