# Stage121 isolated existing-account catalog / one-text operator pilot
Use exact verified release root/source and the same approved isolated Python
as Stage119/120. After separate explicit user permission (not a background
task) run:
  <isolated-python.exe> -I -B <root>\source\hover_siwc_operator.py --catalog --root <root> --manifest-sha256 <published-source-index-sha> --slot 1
or replace --catalog with --send-one. No command-line prompt/token accepted.
Default production app Connect/model routes remain disabled. Existing signed-in
selected registration and ready protected usage marker required, no enrollment,
refresh, retry, switch, reset or fallback. Actual native selected record reads
use existing-only DPAPI store and per-slot lock; durable provider-wide pause
and same native slot lease are acquired for each request. Before either wire
request the protected access JWT is freshly verified against exact official
issuer metadata and selected resource/client/sub/scope/time binding.
Type LIST CHATGPT SLOT 1 to ask selected official catalog; visible slugs only,
server ordering preserved. --catalog exits after this one request. --send-one
asks for exact listed model and one short test prompt (max 1000 chars; no
sensitive/credential content), and separately requires SEND CHATGPT SLOT 1
with possible plan/usage charges disclosed. One POST /v1/responses with
store=false, stream=true, no implicit history/tools. Existing transport max
30s and response byte cap bound local waiting; not a provider compute/cost
guarantee. Only validated terminal complete text is printed, terminal controls
escaped, accuracy unverified. No partial output or automatic retry. Ctrl+C
cancels local work; a dispatched request may still be charged.
Usage initialization is now part of native first enrollment only: successful
native CREATE_DIRECTORY (new-only) proves a new account store; initialize
protected usage marker before beginning browser flow. Existing/crash-remnant
missing marker is never initialized by enrollment or dispatch; fail closed.
Review any usage pause through ChatGPT Settings > Usage; no automatic reset
or quota evasion. Actual user account and provider calls require separate
authorization and real tests. Cloud tests injected signed dummy access and exact
HTTPS fixture only, not a real catalog or model. Native usage marker/lock
initialization and actual transport remain unverified.
Official sources checked Dec28 2026:
https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery
