# Stage108 – trusted issuer metadata transport candidate

OpenAI's public OIDC metadata was read (2026-12-28) at
https://auth.openai.com/.well-known/openid-configuration .
The observed issuer is https://auth.openai.com, with fixed authorization
and token paths already used by Hover, JWKS at /.well-known/jwks.json,
revocation at /api/accounts/oauth/revoke, RS256, S256 PKCE, authorization
code grant and public-client token auth. Source:
https://developers.openai.com/siwc/token-sharing-open-source/sign-in .
No provider OAuth request, real token, account or user data was sent.

Original implementation, no copied DevKit sample. The new trusted backend
ExactIssuerMetadataTransport sends only two fixed public JSON GETs over
verified direct TLS to auth.openai.com:443. No redirect, proxy, dynamic URL,
query, cookies, token, client ID, authentication header or retry. Discovery
must match fixed endpoints and required capabilities; it is not trusted to
choose arbitrary URLs. Strict media/framing/encoding/size checks and duplicate
JSON rejection; total 10s deadline, deadline rechecked around every operation,
connected socket interrupted by timer. OS DNS/connect may block beyond
deadline, but no GET is sent after deadline. No persistent key cache or
unknown-key retry. Any metadata or selected-key mismatch stops verification.

SelectedIssuerVerifier is the next internal candidate, requiring an explicit
selected slot/client ID and consent. It refuses wrong selection and unreviewed
crypto versions before metadata access. It gives only the fetched official
JWKS to the existing strict verify_identity, binding signed issuer, audience,
nonce, subject, expiry and granted scope. Identity-only scopes remain
non-inference evidence; no plan eligibility, billing or token usability proof.
Returning selected identity must match before persistence. Live orchestration
and actual browser sign-in remain disabled, including the existing live
transport and protected-store gates.

Synthetic tests exercise the concrete HTTPS client with injected connections
and generated RSA keys; cloud crypto version lookup alone is simulated for
these tests. Earlier isolated Windows pinned dependencies and dummy native
store tests passed separately; new transport not yet tested against live
issuer HTTP/TLS on MILES. A real read-only public metadata integration test
may be considered under separate approval, without credentials; no OAuth.
Next: integrate validated callback (including checking optional issuer
response parameter if provided), selected-registration lease and protected
store, refresh/revocation and explicit eligible-plan usage consent. No account
connection until the user separately authorizes a real manual browser flow.
