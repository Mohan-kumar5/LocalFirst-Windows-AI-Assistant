# Stage147: selected Claude developer-key record review

The isolated account review hub can now expose **five manually chosen Claude developer-key record slots alongside the five ChatGPT and five Gemini slots**. This does not mean fifteen users are logged in. Claude records are inspected only, never created or removed through this route. The ordinary preview and installed/live routes do not enable the injected fixture.

In the existing authenticated Settings account-review fixture, choose Claude and an exact numbered slot. Click **Inspect dummy Claude slot**, then **Confirm local dummy inspection**. Preparation does not read the store. Confirmation reads the existing dedicated Claude protected fixture envelope (the existing store validates the bounded whole envelope internally), rechecks unchanged exact ciphertext, and exposes only the selected-slot outcome: either “Dummy key saved · unverified”, “No dummy key”, or a refusal. Results are historical in-tab receipts, not live connection/identity status. Save, use model, sign-out and dispatch remain disabled. No consumer sign-in, key entry, provider page launch, account rotation, automatic retry, key disclosure, model or billing request. No native storage opens are accepted by this fixture.

The existing authenticated loopback route uses exact selected provider, slot and one-use ticket, explicit confirmation, shared operation exclusion, bounded review lifetime and Stop/cancel. Stale, wrong-slot, wrong-provider, mixed-provider store, tampered/absent store, mismatched snapshot or replaced/expired operation fails closed. A review does not read another provider's store or reset a hold; all chat, native and remote routes remain closed in the isolated hub. The existing two-provider fixture still works without the optional third capability.

## Supported connection choices and limitations

- Claude Console developer keys: create one's own permitted key on the official Console. Direct API is separately billed/limited; a Claude consumer subscription is not automatic API entitlement. Some eligible plans have API credits with separate terms, expiration and possible purchased-credit/auto-reload charges. No new purchase or billing authorization is granted by this package. A stored key does not establish a distinct person; multiple keys may belong to the same Console identity. The existing fixed API adapter candidate does not implement arbitrary workspace header selection, so only an explicitly scoped one-workspace key could be considered later; multi-workspace keys and their routing require additional reviewed support.
- Claude Code official CLI account route (separate existing candidate): official documentation permits separate configuration directories for appropriate personal/work profiles, but keyless Console sign-ins reside outside those directories and **are not independently isolated by that method**. Hover must not import or broker consumer OAuth/session tokens, alter the official binary, restrict its built-in auth methods, or intermediate usage. Commercial terms, exact installed unmodified CLI, native isolation, actual distinct profile status and each user's own eligible account are prerequisites before any approved real launch. No such launch is implemented in this review.

Primary official references checked 2026-12-29:
- [Developer key creation](https://platform.claude.com/docs/en/get-api-key)
- [Developer keys and workspace scope](https://platform.claude.com/docs/en/manage-claude/api-keys)
- [API credits for eligible subscriber plans](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)
- [Pricing and billing](https://platform.claude.com/docs/en/about-claude/pricing)
- [Official Claude Code multiple-account configuration](https://code.claude.com/docs/en/authentication#log-in-with-multiple-accounts)
- [Claude Code product/commercial terms](https://code.claude.com/docs/en/legal-and-compliance)

## Reproducible offline verification
From source using existing Python and Node:
```
python -B -m unittest -v test_hover_claude_slot_review test_hover_account_hub
python -B run_offline_tests.py
```
The Python suite uses actual authenticated local HTTP and a separate dummy temporary-file CAS fixture with a synthetic protector (not production DPAPI). The distinct dummy keys in slots 2 and 4 and absent keys in 1, 3 and 5 are inspected; exact protected bytes unchanged. Other dummy providers inaccessible during the selected review; pending synthetic usage record preserved byte-for-byte. No real account identity, billing, model access, physical Windows storage, provider API, or native CLI tested. Synthetic UI checks are not real browser/native proof.

Next step for a real account remains separate owner authorization of a selected eligible provider/slot and supported official auth, verification of native protected storage and distinct identity, and explicit usage/charge eligibility. Existing GPT/Gemini holds remain unchanged; do not reset or switch identity to bypass limits.
