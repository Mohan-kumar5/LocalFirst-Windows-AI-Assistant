# Hover Stage 211 — independent research preview (2026-12-31)

This is the current verified **source-only research candidate**, not a production release or the currently installed Windows application. The repository owner is developing Hover as a local-first assistant with an emphasis on students and electrical-engineering tasks, explicit authorization and visible uncertainty. The earlier public alpha remains in the repository root. This directory is an independent snapshot; no claims of commercial frontier-model parity.

## Reproduce
1. Clone the repository and work in a fresh copy of this directory. Verify `python -B verify_source.py` against the exact 355-entry manifest.
2. Run `python -I -B hover_preview_launcher.py` from the source directory with existing Python, or on Windows use the packaged preview launcher. Keep the server running, open only its printed loopback address, and explicitly Send an offline engineering example. The preview does not enable native desktop actions or real accounts by default. See source/RELEASE-HANDOFF.md for instructions and its historical stage context.
3. Run from source: `python -B -m unittest discover -v`, then `node --check app.js` and `node ui_state_check.js`. The optional Python dependencies used in the accepted cloud test run were PyJWT 2.13.0, cryptography 50.0.0, cffi 2.1.1, pycparser 3.0, NumPy 2.3.5 and Pillow 13.0.0; Python 3.12.16. They are not bundled. Review dependency licenses separately; an environment without them can skip optional fixture tests. No API key is needed for offline tests.

## Evidence
On 31 December the exact 355 source hashes were verified on a fresh independent replay of the Stage 210→211 patch; 1,259 Python tests passed, zero failures or skips (210.631 seconds), and 308 synthetic UI checks passed. Source manifest SHA-256: `1a8aa77b8f179d7cc388658ef6e20bf9fa0ba800d6f8fc9b5e97abe8ffd7fd6f`. Historical test counts in individual design documents refer to their named stages, not the current Windows installation.

- Latest changes: bound fixture account responses to the selected provider, slot, ticket, state and redacted fields; quarantine malformed responses; verify cancellation metadata. Authenticated localhost fixtures, **not** real account access or live inference.
- Offline engineering: CSV summaries, RMS/THD, comparisons, harmonic/three-phase sequence and power, voltage events, signed DC energy, Haar transient analysis. Generated and public recorded simulation data, not hardware measurements or fault-detection proof.
- Chat/coding: typed local tools, bounded project retrieval, explicit provider selection, partial answer preservation and source-referenced code proposals. No general model quality claim.
- PC Dive: scoped view-only native bridge, floating composer, explicit approval, stop/quarantine and conditional process cleanup receipts. Existing narrow Calculator/Notepad work was reported on earlier Windows builds; Stage 211 itself is **not** a native Windows/live capture or physical takeover validation.
- Multi-account: preference selectors and protected-storage fixtures; real account authorization, plan entitlement, model catalog and provider inference require separate supported authorization. No automatic switching to evade provider limits.

## Distribution boundaries
The original software remains MIT under the repository license. The source-only snapshot contains original implementation, synthetic tests, project artwork as supplied, and a public MIT-licensed APF simulation CSV with its explicit provenance. It does not bundle third-party source trees, model weights, proprietary applications, real keys, vaults, account records, private conversation history, working-folder metadata, logs, personal datasets, or other users' information. Upstream reference links are attribution and research candidates, not a claim of integration or endorsement. Project artwork is supplied separately from software rights; this project does not assert ownership over any third-party marks.

## Next contribution goals
Reproduce native read-only screen and voice gates on an authorized synthetic target; add independent postconditions and stop/takeover coverage, test real model performance with explicitly selected legal access, keep the offline engineering tools reproducible, and audit dependencies. Reports and contributions are welcome; please use synthetic data and never disclose credentials.
