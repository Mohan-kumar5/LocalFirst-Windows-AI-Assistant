# Stage193 — protected account dialog cleanup uncertainty

The Stage192 Gemini/Claude shared enrollment bridge could throw from controller.close
after a synthetic local commit, then accept another slot after cancel/Stop/resume.
Two authenticated loopback regression tests reproduced this, with no real credentials.

The bridge now makes cleanup uncertainty sticky for its lifetime, returns
`cleanup_unconfirmed` instead of saved/failed-as-clean, preserves the exact local
commit receipt (or cancellation-before-commit receipt), and refuses new prepares.
The isolated multi-provider review hub refuses switching providers after uncertain
cleanup. The selected Settings card labels uncertainty and disables retry and
activation; model access remains false.

This is failure injection against the real Python entry point and simulated
JavaScript renderer, not a demonstrated native Windows failure or a credential
test. The guard is process/session scoped, not a durable provider-wide recovery
protocol. A fresh controlled review still requires independent protected status
verification and explicit owner authorization. No Usage state, actual API keys,
accounts, live provider access, installation, shared checkout or MILES changed.
