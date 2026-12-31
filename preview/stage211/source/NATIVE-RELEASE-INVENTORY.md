# Stage148 — manifest-bound native source readiness

## Concrete blocker repaired
The exact Stage147 source had 206 top-level Python files, 1,910,138 Python-source bytes, and 272 total source files (4,063,856 bytes). The original native composer and calculator/view bridge both used the same legacy maximum of 180 Python files. That rejected the complete reviewed release before native prerequisites could be assessed. This is not evidence that the other prerequisites or native actions already work.

The old unmanifested maximum of 180 remains unchanged. Larger reviewed releases use a distinct opt-in path: the trusted operator supplies the independently verified lowercase SHA-256 of the exact fixed adjacent `source-manifest.json` in a fresh release layout. No arbitrary path, renderer field, environment variable or self-computed untrusted manifest can enable it by itself. The independently provided digest is an integrity anchor, not an external signature or proof of a trustworthy publisher.

- The exact manifest is a bounded flat map of ordinary unique case-insensitive filenames to SHA-256 hashes; strict duplicate JSON keys, traversal, reserved Windows names, oversized/malformed manifests and unexpected import-shadowing entries are refused.
- At most 512 exact listed files, 256 KiB manifest, 2 MB per source file, and the unchanged 10 MB total source budget. Every concrete listed source file (including assets) must exist and match its reviewed digest. Extra top-level entries are refused except the fixed ordinary `workspaces` and `__pycache__` directories; their contents are neither read nor traversed. No user directories, model caches, protected roots or tokens are discovered.
- Existing nonzero path/handle identity, single-link source, reparse/symlink rejection, before/after same-API timestamps, size and exact content checks remain. Check the manifest again and all exact source path stamps after the bounded inventory; compare with the same recorded inventory immediately before requesting an owned child launch.
- Both existing native composer and selected Calculator/view bridge consume this same explicit pin. Their existing individual pinned native-source hashes, interpreter/Tk/dependency checks, fresh confirmation, selected-window consent and independent stop/verification safeguards remain. No launch at startup, no capture, input, microphone, provider request, model inference or installation is enabled automatically. The ordinary isolated browser preview stays disabled for native actions.
- Separate account-review servers and alternate native/Calculator factories may not use the release-pin mode. No HTTP payload may select or change the manifest.

This is a conservative source integrity check; it is not a signed trust chain, a race-free native sandbox, or proof that files cannot change after the final check and before child imports. Use an isolated source-only reviewed copy, do not edit it while serving, and restart verification after any changes.

## Developer-only test entry path (not an instruction to launch on a user's PC)
For a fresh extracted release, independently verify the archive checksum and then from the release root `python -B verify_source.py` using existing Python. The supplied manifest digest must come from the trusted release evidence, not blindly accept whatever current local file hashes to. For an explicitly authorized native candidate test only, use the existing normal server from its source directory with the exact independently supplied manifest hash:
```
python -B localfirst_server.py --port 18766 --native-source-manifest-sha256 <verified lowercase SHA256> --workspace-root <fresh isolated workspace>
```
Use only a free supported loopback port and existing software; do not replace installed Hover or stop other processes. Developer command is not the end-user product login path. It merely enables the source-readiness check. UI confirmation and any actual native selected-window operation require separate user authorization. The normal `Start-Hover-Preview.cmd` remains the safe isolated preview and still denies native operations. Actual provider accounts/usage holds are not involved.

## Offline evidence
```
python -B -m unittest -v test_hover_native_release_inventory test_hover_native_launch test_hover_calculator_bridge
python -B run_offline_tests.py
```
Synthetic large release inventory rejection/acceptance, exact hashes, malformed and duplicate manifests, wrong digest, file links, source/interpreter drift, over-size limits, unexpected paths and stop/cancel are exercised. A fresh source-only archive extraction with its exact adjacent manifest is required for the full-release test; plain source checkouts may skip that test. The actual authenticated local HTTP entry point uses only injected owned dummy process handles and verifies the composer launch request and view-only bridge request; no native Windows child runs and no screen/voice/input is accessed.

An actual Windows native preflight on a separately authorized fresh release is still required to verify filesystem identity, real Tk/dependency availability and readiness. A process request or self-reported Tk state is not independent visible-window or action proof. No provider login or usage reset is part of this change.
