# Research roadmap

The first milestone is an actually functioning, light Windows assistant for a single operator. Feature breadth follows verified core capability.

| Phase | Deliverables / acceptance criteria |
|---|---|
| R0: offline alpha | Local UI, deterministic tasks, scoped retrieval, exact proposal/approval, smoke checks, 49 regression tests, published source and reproducible evidence |
| R1: local vision | Install a small offline model; verify exact local alias and server configuration; 3+ synthetic image checks, latency and correctness; verify red-to-blue demo with local inference; test user-authorized screen sharing separately |
| R2: voice | Verify supported local language packs; operator-controlled English/Tamil input/output; benchmark wake latency and transcription accuracy against public text prompts; no remote fallback |
| R3: desktop actions | Add read-only accessibility inspection followed by a small fixed set of mouse/keyboard actions with explicit app/window targeting and approvals; validate against synthetic windows only |
| R4: reasoning | Record task-specific correctness, refusal, latency, cost and privacy across authorized model routes; no comparison claim unless tested against identical tasks, conditions and actual providers |
| R5: research / engineering | Typed source retrieval and citation verification; optional document parsing with provenance; project workspaces for electrical engineering; use public or operator-approved data |
| R6: maintainability | Installer, reproducible lockfiles, CI across Windows and Linux, documented extension SDK, tests for network/permissions, performance budgets, independent review |

Proposed weekly acceptance: working local UI plus live preview; actual small-model vision benchmark; manual verified speech capability if hardware/browser supports it; reproducible public alpha. Report pending items and limitations rather than padding completion figures. Future scope includes multimodal streaming, cross-app control, trustworthy research sources, modular connectors, accessible desktop UI and low-resource inference.

No claim of outperforming any commercial AI model, industry certification, user adoption, paid service entitlement, or guaranteed grant approval.