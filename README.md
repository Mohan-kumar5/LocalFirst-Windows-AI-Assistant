# Local-first Windows AI Assistant

An independent research project exploring an affordable, user-controlled personal AI assistant for Windows. The goal is a Skydive-inspired desktop experience that can converse naturally, understand approved documents and screen context, and help with research, engineering and everyday tasks. It is not affiliated with an existing commercial assistant.

## Goals

- A Windows-first interface with voice and text, including testing Tamil and English speech.
- Local-first document and screen understanding, with opt-in cloud model use when required.
- Task-aware model selection with transparent free-tier limits and no automatic paid fallback.
- Safe tool execution: scoped permissions, user approval for consequential operations, clear activity/evidence, and an emergency stop.
- Project-oriented memory with separate local workspaces and reproducible engineering workflows.
- Modular components so models and providers can be replaced without rewriting the entire assistant.

## Current status

Research and architecture exploration. A separate local collection contains 43 shallow source checkouts and two selected source-only model snapshots (45 total), with upstream URLs, licenses and pinned revisions. These are upstream projects, not our own code; we do not redistribute them here. A separate existing local AI gateway has been configured and tested with free routing for synthetic, non-sensitive requests. An integrated assistant, multimodal pipeline and end-to-end benchmarks are not yet implemented.

## Planned milestones

1. Define a small local-first MVP and permission model.
2. Compare text and vision clients, local inference runtimes and document parsing.
3. Prototype approved Windows accessibility/browser control with user-visible logs.
4. Add voice input/output, opt-in capture and project-local memory.
5. Add a strictly bounded free-model route and a local fallback where hardware allows.
6. Evaluate real engineering and everyday tasks with repeatable tests, latency, correctness and unintended-action metrics.

See REFERENCES.md for the source catalog. It records research references rather than a bundled installation. Model weights, proprietary credentials, private project documents and upstream code are not included. Any redistribution must follow the applicable upstream license.

## Contributions

Original implementation and tests will be added as milestones are verified. Please open discussions about design, reproducibility and safety before proposing external integrations.

## License

Original documentation and future original code in this repository are MIT-licensed. The external references retain their own licenses; no upstream source code or model weights are distributed here.

## Reproducibility

Run python validate_references.py from this repository using Python 3.
The offline checker validates distinct entries, metadata and pinned revision
format in REFERENCES.md. The saved output is in reference_validation.txt.
It does not claim that every reference was executed or an assistant was built.
