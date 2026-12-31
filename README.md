# LocalFirst Windows AI Assistant

> **Latest development snapshot — Hover Stage 211 (31 December 2026):** [source, manifest and reproducible instructions](preview/stage211/PUBLIC-STATUS.md). The complete reviewed 355-file source candidate includes engineering tools, account fixtures, partial-response and scoped native-control safeguards. Independent Linux replay: 1,259 Python tests and 308 simulated UI checks passed. The prior research alpha described below remains available. Stage 211 is not yet a validated production Windows release.

**A reproducible, local-first personal AI research prototype for Windows.** Minimal dark interface, continuous opt-in video, task-aware reasoning, project-scoped retrieval, voice controls, evidence and explicit action approvals.

The long-term goal is a fast, accessible desktop assistant with rich reasoning and computer assistance, especially for students and engineers who cannot afford multiple subscriptions. The project is independent of commercial AI assistants. We compare implementations and measure outcomes rather than claim parity with proprietary frontier models.

## Try the research preview

Requirements: Python 3.10 or later, a current browser, Windows for the allowlisted app-launch feature. The core uses the Python standard library. No AI account or API key is needed for the offline tools.

1. Download or clone this repository.
2. Run `python -X utf8 -B localfirst_server.py --open-browser` from its directory. On Windows, double-click `Start-LocalFirst.cmd`.
3. Open <http://127.0.0.1:8765/> if the browser does not open automatically. Keep the server running. A public synthetic demo project is created once.
4. Start with `/calc 19*23`, `/find GridGuard`, or `/help`.
5. Click **Demo stream** to see an animated synthetic video without sharing your screen; **Share live** uses the browser's display picker. AI vision requires an installed local model. **Ask screen** and **Analyze live stream** are explicitly local-only.
6. Speech input requires a browser with on-device speech recognition and a supported downloaded language pack. Voice output uses only browser-reported local voices. Microphone and screen permissions remain under your control.

For optional models, setup and reproducible benchmarks, see [REPLICATION.md](REPLICATION.md). For the components and data boundaries, see [ARCHITECTURE.md](ARCHITECTURE.md) and [SECURITY.md](SECURITY.md).

## What has been implemented and measured

| Capability | Evidence in this alpha |
|---|---|
| Offline calculator | 100/100 synthetic answers, p50 0.89 ms |
| Project retrieval | 60/60 correct top citations across 60 synthetic files, p50 51.18 ms |
| Explicit approvals | 30/30 mocked approvals; no real app launch benchmark |
| Free gateway reasoning | Three synthetic questions, 3/3 exact; median 928.90 ms on an existing scoped gateway, which may use remote services |
| End-to-end local UI API | HTTP 200, calculator 437, citation found, disallowed app rejected, permitted proposal can be denied, one gateway completion 437 in 1301.26 ms |
| Continuous browser video | Synthetic red-to-blue changing video verified in Chrome on Windows, without capturing the desktop |
| Local vision inference | 3/3 synthetic color questions correct, median 2149.93 ms; live demo recognized changing red/blue frames and answered a screen question (6.91-7.49 s larger-frame latency). |
| Voice | Local Microsoft David English voice detected; en-IN and en-US recognition pack downloads did not install; local input remains pending; no actual microphone/audio recording performed |
| Automated regression checks | 49 executed, 48 passed, 1 symlink test skipped on Windows because privilege unavailable; JavaScript syntax check passed |

Local Ollama 0.40.25 was installed with cloud features disabled, and the 1.6 GB model minicpm-v4.6:1b completed its checksum-verified download. Initial general-frame descriptions exhausted their response budget; requesting the documented no-thinking mode fixed this in the verified demo. Actual desktop sharing still requires operator selection. See [ROADMAP.md](ROADMAP.md) for the next gates. No actual arbitrary desktop control, reliable Tamil speech, wake word, continuous semantic inference, or trained foundation model is claimed. Video preview genuinely streams frames continuously; model inference samples selected frames separately and is limited by the local device.

Raw evidence: [test results](test_results.txt), [offline benchmark](benchmark_local_result.json), [gateway benchmark](gateway_benchmark_result.json), [UI smoke checks](smoke_local_ui_result.json), [post-install UI checks](ui_after_vision_result.json), [vision benchmark](vision_benchmark_result.json), [live stream evidence](live_stream_evidence.json). These are narrow synthetic workloads on one machine, not a comparative ranking or proof of deployment readiness.

## Project structure

- `localfirst_server.py`, `index.html`, `app.js`, `style.css`: loopback UI and API.
- `localfirst_core.py`: typed tool orchestration, consent-aware routing, activity and emergency stop.
- `localfirst_policy.py`, `localfirst_workspace.py`: bounded workspace reads, cache, citation and approval gates.
- `localfirst_models.py`: local inference and a specifically scoped optional free gateway.
- `localfirst_web.py`: explicit public documentation reads and safe browser search links.
- `test_*.py`, `benchmark_*.py`: independent, repeatable test cases and measured evidence.

## Research, contributions and licensing

The [45 upstream source references](REFERENCES.md) are pinned separately; their source or model weights are not redistributed here. [Research directions](RESEARCH_REFERENCES.md) explain which ideas inform each module. Original implementation and documentation are MIT-licensed. Individual upstream components and models retain their own terms.

We welcome reproducibility reports, accessibility testing, safety regressions, performance measurements, and implementation reviews. Read [CONTRIBUTING.md](CONTRIBUTING.md) before sharing screenshots or logs. This is an early research preview, not a secure enterprise sandbox; do not use sensitive inputs until you evaluate the threat model.