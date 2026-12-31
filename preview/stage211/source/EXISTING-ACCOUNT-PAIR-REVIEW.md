# Hover Stage145: inspect both existing protected accounts without login

A separate **read-only review** candidate joins the existing selected ChatGPT installation records and existing dedicated Gemini protected project-key store. It is not the Stage144 synthetic login hub, not an account recovery or provider connection. No new store, registration, usage reset, token refresh, model catalog, inference, remote sign-out, credential import or website opens.

## Operator path (native candidate not yet run)

Use a separately verified source-only release on Windows. Rename/extract the entire release into a fresh review folder named `hover-siwc-isolated-review-<your-label>`, with exact `source/` and `source-manifest.json`. Keep your actual existing protected stores separate and unchanged. The approved operator must provide both **exact existing** paths, not a parent discovery directory, not a fresh empty root, and not a renderer/chat argument:

- an existing `protected-account-store` in its exact previously authorized ChatGPT isolated installation;
- an existing `protected-gemini-store` in its exact previously authorized Gemini isolated installation.

With separately approved native verification only, use existing Python from the extracted source:

```
python -I -B hover_siwc_operator.py --review-existing-pair --root "<fresh verified release root>" --manifest-sha256 "<exact independently verified manifest SHA256>" --existing-gpt-store "<approved existing ChatGPT store path>" --existing-gemini-store "<approved existing Gemini store path>"
```

The CLI verifies exact source inventory and asks for the precise phrase `REVIEW EXISTING CHATGPT AND GEMINI RECORDS`. It preflights the named existing owner-only stores and starts a loopback read-only review in an isolated temporary workspace, not in either vault. No browser automatically launches. Open the printed local URL yourself, choose **Settings > Agent logins > Inspect both existing protected records**. That separate explicit button reads a redacted stored snapshot. Ctrl+C stops. If a store/lock/record is missing, unavailable, corrupt, ambiguous, busy or changes while read, the entire pair is unavailable; never treat it as five empty accounts or a ready usage state. Use the existing isolated selected status route if only a ChatGPT store exists; do not create a Gemini root to make this review pass.

The native operator path and Windows ACL/DPAPI behavior of this new pair are **unverified** until an authorized native test. No real store or credential was read in development.

## Binding and status

- Strict named, absolute raw Windows paths with existing local NTFS owner-only directory/file handles, no junction/reparse or linked files, and distinct verified native directory identities. Existing storage and lease locks only. No create/write/replace/credential or usage recovery API. Root identity pinned and rechecked. Dedicated Gemini store refuses other provider records/tombstones.
- Native snapshot reads all required encrypted files from those exact roots (installation, profiles, usage, Gemini API profiles), never creates missing files. Existing provider-wide usage lease precedes registered-slot refresh leases in deterministic order. A bounded frozen in-memory snapshot is decoded through existing protected record validators; installation host binds GPT profile and provider-wide usage context. Exact ciphertext rechecks before returning, including between acquiring leases and after expiration evaluation. Any failed lock, mismatch, Stop or read refuses whole pair. No raw identifiers, secrets, revision, host ID, credential, paths or ciphertext returned or logged.
- One stored ChatGPT provider-wide usage state for all five slots, including `pending` / `limit` / `unavailable` / `uncertain`; no slot override. A local `ready` record is not a verified live provider Usage or access entitlement. Stored access can be expired or quarantined. Gemini only shows presence/absence of a stored local project key in each slot; billing, identity, model/usage eligibility remain unverified. No active model/account or live inference.
- Existing Stage144 synthetic multi-provider review remains separate. Default app, single-provider review, other native or account routes are not activated. This read-only review app blocks all other ordinary mutations, account authorization, native launch, chat and provider routes. Stop prevents new read; Resume does not authorize anything else.

## Validation

From source: `python -B -m unittest -v test_hover_account_record_review`, `node ui_state_check.js`, and existing `python -B run_offline_tests.py`. Actual authenticated local HTTP checks use only signed synthetic ChatGPT and encrypted dummy Gemini fixtures, including a pending usage state, another installation's ready record substitution refusal, absent/corrupt/wrong-provider roots, busy leases, snapshot race, no writes and default route disabled. Mock native handle tests verify existing-only and root-pin design; CLI consent tested without a native invocation. Synthetic UI tests are not real browser rendering.

No account or usage reset, live provider/network request, install, actual Windows access, or edits to Antigravity/Codex/installed Hover. Separate actual owner approval is needed before inspecting real protected roots; this candidate cannot enable live accounts or inference.
