# Stage117 selected ChatGPT sign-in app bridge (synthetic only)
The actual Hover Settings → Agent logins now has a separate injected-only
fixture panel for testing the selected ChatGPT slot. Default real Connect,
Activate, Sign out and authorization remain disabled, and the new endpoint
returns 404 without a trusted backend fixture. No CLI flag enables it.
A separately constructed test server must supply the exact reviewed
coordinator with both injected transport factories, plus trusted fixture
handoff callback. No real browser opens; the authorization URL, nonce,
callback state, token and protected registration never enter app JSON.
Prepare checks local protected storage and selected registration snapshot;
one-use 60-second ticket and explicit slot/plan consent required to begin.
The reviewed coordinator starts one loopback callback listener, then finishes
only on explicit request. It verifies signed dummy ID/access and commits the
protected record under prior revision checks. Cancel, global Stop, server
close and UI selection changes invalidate the operation. Strict local token,
Host/Origin, exact JSON, duplicate-key/header refusal and 8 KiB limit;
no credential fields accepted. Output always labels fixture-only, real
active account/model remains none. Tests run actual authenticated app HTTP
with injected HTTPS and real callback/parsing/signatures/synthetic protection,
plus simulated UI. No live account/registration/provider calls, real
credentials, MILES or deployment. A real trusted native browser handoff and
explicit authorized live sign-in remain to be implemented/reviewed.
