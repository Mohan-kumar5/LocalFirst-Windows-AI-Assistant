# Hover Stage144: unified selected-account review

Scope: a separately configured synthetic review server, not installed Hover, real sign-in or provider account activation. Earlier individual GPT and Gemini review handlers existed but the LocalServer accepted just one, and the page refused simultaneous capability flags. This stage composes both in one authenticated local review app with ten manually selectable slot buttons (five ChatGPT, five Gemini). Other provider cards remain unchanged; Claude/Copilot/etc. are not combined here.

## Workflow

The exact fixture-only server exposes both reviewed bridges using `LocalServer(..., account_ui_hub=AccountReviewHub({"gpt": gpt_fixture, "gemini": gemini_fixture}))`. No default launch enables this hub. Its constructor rejects non-fixture or substituted bridges. Its page explicitly shows synthetic review, no real account/model entitlement/charges or website. Select the desired provider and numbered account, then explicitly prepare and confirm its existing review. Gemini requires explicitly choosing the candidate model; it does not inherit the previous slot's selection. A response shows the latest dummy result for that slot in the current tab, labeled historical and not a current verified account. Selection does not initiate authorization or change paid usage, and no actual provider credential is accepted in the browser.

One operation at a time. Each HTTP request must explicitly name provider, slot and, after Prepare, the exact opaque ticket. An old or wrong provider/slot/ticket cannot change another review. The hub checks browser/API authorization, child fixture-only capabilities, active operation and bounded lifetime; cancellation or expiry must invalidate the former operation, and the next user-chosen operation refuses until the owned worker exits. No automatic fallback, retries, rotation, account transfer or credential sharing. Global Stop cancels both dummy bridges; Resume alone does not select or authorize any account. Model, native control, general chat and other mutation routes are blocked in the isolated review server.

The default and previously separate single-provider review routes are unchanged. The synthetic hub receives no real identity or provider tokens. No real account login, external provider, credential or quota action is enabled by the new hub.

## Evidence and next real gate

Run existing Python with installed synthetic crypto dependencies: `python -B -m unittest -v test_hover_account_hub`. This uses genuine authenticated loopback HTTP, a signed synthetic GPT callback, injected fixture transports, independent encrypted dummy stores, manually selected GPT slot 3, then distinct dummy Gemini slots 2 and 4, and selected local removal of only Gemini 2. GPT3/Gemini4 are preserved after removal. The user-facing actual JavaScript handlers are tested by `node ui_state_check.js` with synthetic DOM/transport. Real browser sign-in, Windows native account/status/usage recovery and production integration were not run here.

Do not treat a protected record save or account slot selection as API entitlement, verified live model catalog, or unlimited free use. The real native hub requires owner-approved binding to the already existing protected provider roots, usage/eligibility checks, same-provider durable pause and cross-process lease verification; not a fresh root that could bypass a pending/expired ChatGPT record. Keep existing holds in place. Actual owner shall review provider Usage and approve the exact recovery or sign-in separately. For Gemini supply a user-owned eligible project key via the official website and native protected dialog only (no consumer-subscription API claim, no password/verification code/key in chat); no paid-tier or billing changes. For ChatGPT use official Sign in with ChatGPT where eligible and explicit plan permission. Other providers continue separately until their official login and account isolation are verified.

Primary references for existing individual authorization flows:
- https://developers.openai.com/siwc/quickstart
- https://ai.google.dev/gemini-api/docs/api-key

No external provider calls or new dependency downloads. No MILES, installed app, Antigravity or Codex changes.
