# Stage107 – explicit local continuation with structured context

Historical Windows Stage98 Qwen3.5:4b test (one trial each, not new inference):
initial engineering answer 1024 tokens, finish=length, 3899 visible characters,
82.539 s elapsed/7.161 s first text. One explicit continuation ended at 85
tokens, 8.397 s elapsed/2.238 s first text, but claimed prior answer context
was unavailable and did not solve the task. Exact upstream request was not
logged then. The result was transport success, content failure, and code
was not run. Current pre-change source concatenated original question,
last 1600 characters and directions into a single user message, with no
prior chat roles. This is a concrete limitation, not proof of the failure's
cause (model/template/context-window limits can also matter).

This change preserves the original user prompt and previous assistant draft
as separate chat roles, then adds an explicit new user request to finish the
remaining requirements. It also uses only actual validated prior complete
pairs dispatched with the initial local request, keeping newest whole pairs
if space permits. If the previous draft fits, it is retained exactly;
otherwise the bounded exact head/tail is preserved with an explicit omitted
middle marker. UTF-8 byte budgets include estimated role overhead, not a
tokenizer or proof of model retention. The prior draft is not authority or
an executable command. No document/tool output, hidden reasoning, remote
provider, new history from the continuation request, or account handoff.

For the exact Qwen3.5:4b tag, an explicit continuation gets a candidate
4096-token context setting (5000-byte application payload envelope) and
the existing 1024 predicted-token/130-second cap. Ordinary chat retains
2048 context; other models retain 2048 context and 2400-byte envelope.
Actual Qwen context retention, memory, latency, answer correctness, and
benefit of this setting are unmeasured. A larger context may require more
RAM on the target PC. The UI shows actual retained/omitted byte counts and
prior pair counts before the explicit continuation. No automatic retries,
model calls, downloads or context-window changes for ordinary chat.

Single-use in-memory ticket expires ten minutes after issuance, tied to
same project, generation, local model and fixed loopback destination. The
UI additionally ties to chat and requires explicit click; same-account local
route only, no gateway. Stop discards late results. Previous partial stays
visible in transcript; neither partial nor continuation enters completed
automatic history or latest-reply sharing. A stop reason confirms only
a continuation part ended (not that original requirements were completed).
A length/time/transport interruption remains visibly incomplete. Verify
the whole answer before using; use the existing explicit shorter-draft
control if further parts are needed.

Synthetic authenticated HTTP route exercises exact upstream message array,
context settings, full previous partial, explicit one-shot, stale model
destination, project, stop, genuine partial/length preservation, and
UTF-8 trimming. No genuine model inference or generated code execution.
Next independently authorized MILES test: rerun the earlier exact complex
engineering prompt with the same existing local model and one explicit
continuation, inspect actual context settings, stop reason, memory floor,
timing, retained bytes, required deliverables and code correctness. Stop
on resource pressure, never automatically retry; no universal quality claim.
