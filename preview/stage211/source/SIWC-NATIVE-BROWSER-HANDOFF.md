# Stage118 selected native browser handoff candidate
Official reference reviewed 2026-12-28: https://developers.openai.com/siwc/token-sharing-open-source/sign-in .
There is no separate dynamic registration request: initial authorize includes
dynamic_agent_client, host identifier and actual app name, then the callback's
issued client ID is exchanged. Existing Hover authorization builder already
implements those fields. Returning authorization reuses the issued client.
No retained ID/email hints are added here (manual browser account selection).
The new trusted backend handoff checks the entire listener-generated URL,
fixed official origin/path, exact query parameter set, selected host/client,
same loopback callback URI/port and pending registration/attempt identity.
Explicit consent and currently waiting callback required; one call per
attempt. Failure/uncertainty consumes and cancels attempt. Never put this URL
or any code/token/state in renderer or logs. Windows native candidate calls
os.startfile URL-only with open operation, not shell command; no generic
browser fallback. Launch request is not proof that browser opened. Stop
cannot retract a previously submitted OS launch; existing callback cancellation
and revision checks reject stale subsequent results.
The existing authenticated synthetic app route now uses this exact validation
with a trusted injected fixture opener: no real browser is launched. Backend
native composition candidate explicitly requires operator approval, native
protected-store and public transport verification assertions plus reviewed
dependencies before opening native store, and uses the actual default official
HTTPS transports. No CLI/UI/public route calls it; live app gates remain
disabled. Native finish requires a selected handed-off attempt and same
per-slot protected lease as renewal/revocation. Native operator assertions
are not automatic proof. Actual authorized Windows browser handoff, real
account enrollment, native lease/ownership/lifecycle and provider behavior
are still unverified; no live sign-in/inference has been performed.
