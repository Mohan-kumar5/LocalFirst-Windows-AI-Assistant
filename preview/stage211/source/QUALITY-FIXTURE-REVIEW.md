# Stage183 — repeatable offline response-pipeline quality evidence

Run with existing Python from a verified extracted source directory:

```
python -B benchmark_hover_fixture_quality.py
python -B -m unittest -v test_hover_fixture_quality test_evaluate_hover_chat_quality
```

This runner executes the existing exact six prompts (simple math, benign fiction, no selected documents, the Dec27 C++ DWT sliding detector prompt, Tamil Ohm's law and mixed Tamil-English Ohm's law) via the actual authenticated loopback Hover HTTP stream and local model adapter. The upstream transport is injected and scripted with independently handwritten response text; the label qwen3.5:4b is merely the fixture route/configuration, not a running model. No installation, model, external provider, account, native action or code execution. All ten calls check exact selected destination/model/prompt, no history or authorization header; no provider requests.

The DWT response is handwritten fixture text (one-level sliding pair detail, explicit threshold assumption, 16-value dry run, two edge cases); it includes benign padding for a 9,042-character long-stream transport check. It is not an independently compiled, simulated or validated protection algorithm. All six scripted replies complete; simple arithmetic marker passes, Tamil/mixed numerical-only markers pass, and explanation/language/technical quality require human review. The no-document statement is a scripted example, not evidence a model will correctly acknowledge missing documents.

Separate fault inputs use the same exact DWT prompt: output length cap and missing upstream final preserve precisely the 618-character emitted prefix as incomplete, never a successful answer. Invalid upstream frame and barrier-controlled Stop produce honest local refusal/cancellation, with no trusted complete or final matching partial. Model/account identity is never invented for those generic failures. No automatic retries, fallback, or continuation.

Improved the real benchmark's collector: exact literal localhost, no proxy or redirects, bounded NDJSON bytes/lines/frames/visible characters, required complete event and EOF, duplicate JSON key rejection, no trusting an early final if another event follows, no false success on malformed/truncated/mismatched final. Local server cancellation/refusal evidence is now evaluated as non-completion (no verified model output), while model/route mismatch remains rejected. Tests inject actual local HTTP malformed streams.

Outputs include raw synthetic cases and evaluated reports; provenance kind synthetic, no overall model accuracy score. Real model quality and latency require separately authorized, repeated real runs on the same hardware/settings/prompts and manual rubric review. No live model or Windows/browser runtime was tested in this stage.
