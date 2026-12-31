# Stage149 — coherent read-only three-provider account review

A separate optional existing-record review can now expose **five ChatGPT, five Gemini and five Claude stored-record slots** in Settings. This is not account login, identity verification of fifteen distinct humans, model access, entitlement verification or inference. The ordinary preview and existing two-provider review remain separate and unchanged in intent.

## Exact supported roots and limitations

The candidate requires three explicitly supplied *existing* Windows NTFS owner-only protected folders in the supported isolated store format, with exact secure local file/lock handles:

- ChatGPT: an isolated `hover-siwc-isolated-<name>/protected-account-store` with existing `installation.bin`, `profiles.bin`, `siwc-usage.bin`, storage lock, provider-wide usage lock and the registered-slot refresh locks.
- Gemini: an isolated `hover-siwc-isolated-gemini-<name>/protected-gemini-store` with existing `api-profiles.bin` and storage lock.
- Claude: the explicit candidate format `hover-siwc-isolated-claude-<name>/protected-claude-store`, with existing `api-profiles.bin` and storage lock. **No actual Claude enrollment or supported existing native Claude store is established.** If none exists, this mode is unavailable. It does not create a dummy or empty real store, scan for Claude Code/browser credentials, import consumer OAuth tokens, or infer a person's identity from a developer key.

The exact root roles and canonical paths are validated before selection, with distinct nonzero native volume/file identities, no same/nested/aliased directory, owner-only DACL and no reparse or hardlink tricks. The file set and role bindings are checked again on each read under held exact handles. The existing API envelope is user-scoped DPAPI, not cryptographically bound to a root or human identity. The triple mode requires a validated nonempty provider-specific record/tombstone to establish each API envelope's role; absent/empty/mixed/copied-other-role/duplicate key or binding is refused. These checks do not protect against all same-user hostile processes or disk rollback and are not a sandbox.

## Coherent noncreating inspection

1. The developer's explicitly authorized isolated review launcher takes an exact verified release checksum and the three specific existing roots. Only after a separate explicit consent phrase does it open exact existing files/locks for identity/existence preflight; it performs no data read until the owner explicitly clicks Inspect in Settings. No provider website opens.
2. The single loopback POST accepts only `{"inspect":true}` with exact session authentication/origin. No renderer path, slot parameters, credential, model, provider network, usage reset, write, account activation, or dispatch routes.
3. Acquire the existing GPT provider-wide usage exclusion first. Under a short exact GPT storage lock, identify registered slots, release storage, and acquire their existing refresh locks in order. Then acquire GPT's one shared storage lock, Gemini storage lock and Claude storage lock in fixed order, holding all three while reading and rechecking the exact bounded ciphertext. No recursive acquisition of the same GPT storage lock, no creation, no retry.
4. Validate the same GPT installation/profile/usage binding and unchanged initial snapshot, current expiry and provider-wide stored pause, API envelope role and key presence. Any missing, bad, busy, changed, cancelled or ambiguous root gives whole-review unavailability, never a partial table or silent “empty/ready” state.
5. Return only redacted provider, five slot numbers and fixed record-state labels. GPT stored plan permission and durable usage state are separate from live entitlement. Claude/Gemini key presence never establishes identity, billing, usage or model access; these remain explicitly unverified. The public result has no tokens, keys, user identity, paths, revision, registration identifiers or model slug. Read callbacks terminate with their lease. Stop invalidates the request generation even if Resume occurs before a blocked read finishes; closing the UI discards late results. No remote operation or protected mutation.

## Developer-only reproducible entry (not authorization to access actual roots)
After a separately authorized owner-selected native review in a fresh verified source-only isolated release, use the exact externally verified release pin and all three approved existing paths:
```
python -I -B hover_siwc_operator.py --review-existing-triple --root "<fresh verified isolated release root>" --manifest-sha256 "<exact verified SHA256>" --existing-gpt-store "<approved existing GPT root>" --existing-gemini-store "<approved existing Gemini root>" --existing-claude-store "<approved existing Claude root>"
```
The operator must explicitly confirm the three roots, then open the local URL and click **Inspect three existing protected records** in Settings > Agent logins. This is a developer-controlled test entry; no terminal is required for the actual inspection in the UI. Do not initialize a new root to bypass an unavailable review. The existing explicitly authorized pair mode remains available if there is no supported Claude root. Actual provider Usage review and a specific owner authorization are separate prerequisites before any live paid or eligible provider request. Existing holds may not be reset or bypassed by slot switching.

## Offline evidence
```
python -B -m unittest -v test_hover_account_triple_review test_hover_account_record_review
python -B run_offline_tests.py
```
These exercise actual authenticated loopback HTTP, synthetic signed dummy GPT enrollment and protected fixture records, a GPT pending hold, fixed five-slot redacted status per provider, role/content mismatch, missing/corrupt/busy/changed records, wrong host, duplicate binding/key, Stop/Resume and no mutation. A second test injects the native handle/DPAPI adapter only, proving exact existing-only calls and identity/role refusals with dummy bytes; it is not actual Windows DPAPI or filesystem evidence. Synthetic UI exercises the existing Settings path and rejects partial/forged/late results. No actual user vault, provider request, real model, Windows root, CLI login or billing proof was accessed. Actual native preflight requires separate owner approval and a real supported existing Claude developer-key store.
