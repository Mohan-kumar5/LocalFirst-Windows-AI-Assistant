# Stage114 protected provider-wide SIWC usage pause
Official recovery documentation checked 2026-12-28:
https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery .
A limit response must stop new plan requests; OpenAI does not establish
a reset time from that code. Usage unavailability requires a temporary
stop, preserving credentials. Never silently change billing or account.

Stage113 had only an in-memory pause. Stage114 requires a separate host-bound
protected usage snapshot and dedicated provider-wide lock for all slots.
No catalog/inference request without initialized ready state. Before any
wire request, durably commit a pending revision; successful catalog or
completed inference clears it through exact CAS. HTTP429/typed usage
limit records limit; HTTP503/typed usage unavailable records unavailable.
Uncertain transport, incomplete or stale results and failed final write
leave pending or uncertain, refusing further dispatch across restart or
account switches. Other provider/profile credentials are untouched.
Native candidate uses one fixed protected siwc-usage.bin in the same
installation root with independent mutex and exclusive siwc-usage.lock;
acquire provider lease before per-slot lease. Cross-process native behavior
not tested, and all live caller paths must use this same state.

No automatic reset time, logout reset, account-switch reset or fallback.
A trusted backend may explicitly reset exact current paused/pending
revision only after legitimate provider Usage review and confirmed recovery.
The synthetic candidate accepts only explicit trusted assertions; actual
live evidence integration is still a gate, no browser/UI reset control
or claimed real recovery. Initialization only for a new trusted installation,
never over an existing record. Missing or tampered state fails closed.
Same-user malicious deletion/rollback is outside current DPAPI threat model.
No default live connection factory or real account route added.

Tests use injected concrete HTTPS, protected synthetic store with shared
lease, new independent store/controller reopening, failed marker and final
commit, quota/availability response, account switching, stale revision
reset refusal, explicit synthetic recovery and native lease shape mock.
No actual credentials, MILES, real provider network, inference or installed
app change. Native crash durability and real quota evidence remain untested.
