# Stage180 — honest cancellation during an authorized local credential commit

Reproduced on C179 through authenticated local Claude fixture: native dialog held after its protected-slot save committed, state committing, explicit cancel returned only cancelled/null slot and global Stop returned only stopped despite the saved record. The previous worker exclusivity was correct; the missing terminal outcome was the problem.

Claude/Gemini share a local bridge; Stop/cancel now returns an exact selected provider/slot and operation receipt with one of four conservative outcomes:
- cancelled_before_commit: no reviewed credential mutation began;
- saved_commit_confirmed: authorized local save completed; cancellation did not undo it;
- removed_commit_confirmed: authorized local removal completed; cancellation did not undo it or revoke a remote key;
- commit_outcome_unconfirmed: mutation was attempted but its durable result is unknown, including a failed final receipt after a write. Inspect protected status before any retry.

The redacted receipt contains no ticket, secret, model, identity, billing or entitlement proof, and never activates inference. It survives repeated cancellation until new explicit prepare, so a UI cancel racing global Stop cannot erase the outcome. The original ticket is revoked. Worker ownership and cancellation generation prevent replay or new selected work while the dialog remains held. Stop sets global interruption immediately, then waits for the already-entered local mutation's lock before acknowledging cancellation. A previously authorized atomic write may finish before the Stop acknowledgment; it cannot be undone retroactively. No automatic rollback, retry, sign-in, provider request or account switch. UI shows the honest receipt at cancellation and in chat after global Stop, with no inference.

Actual authenticated localhost tests use made-up keys, test-only HMAC envelope plus XOR (not production encryption), and temporary file atomic CAS. Controlled barriers cover pre-submit cancel, Stop during entered CAS, Stop/cancel after save, Stop after removal preserving another slot, and simulated lost final receipt after durable write. Old ticket and late submit refuse. Windows/DPAPI native cancellation timing and real providers remain unverified.
