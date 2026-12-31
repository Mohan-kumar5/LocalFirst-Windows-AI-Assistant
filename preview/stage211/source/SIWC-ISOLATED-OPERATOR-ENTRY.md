# Stage119 isolated interactive operator authorization candidate
No ordinary Hover app route or automatic activation. This entry is not an
installer. After separate explicit user approval, prepare an isolated
Windows NTFS directory named hover-siwc-isolated-<unique>, with exact reviewed
release sources in its source child and the release merged-hashes.json copied
to source-manifest.json. Use the published manifest SHA256 verified outside
this directory and the previously approved exact pinned isolated Python
environment. Run from source:
    <isolated-python.exe> -I -B <isolated-root>\source\hover_siwc_operator.py --authorize --root <isolated-root> --manifest-sha256 <published-manifest-sha256> --slot 1 --timeout 180
The CLI inserts its exact isolated source directory only after manifest and complete inventory verification. Do not run until separately authorized.
The entry rejects non-Windows/non-interactive launch, absent explicit flag,
wrong source location, mismatched release hashes or linked source files.
User types exact selected slot phrase before any storage/network/browser
operation; actual native protected dummy storage and restart/tamper proof,
reviewed dependency versions (PyJWT2.15.1, cryptography51.0.1, cffi2.1.1,
pycparser3.12), per-slot lock contention/release, and fixed public issuer
metadata/JWKS preflight run before opening dedicated protected account store.
Dummy proof folder is a unique sibling inside isolated root, not real vault.
Only after these succeed is external browser launch requested. No credentials
entered or echoed in console. Callback wait and second Windows console
confirmation are bounded; Ctrl+C cancels. Explicit second slot confirmation
precedes exchange; original registration identity/nonce/signature/expiry
and selected per-slot lease checked. No inference, auto-retry, account-limit
bypass or production activation. Official provider terms/eligibility apply.
No actual native run or provider calls tested here. Current source is an
operator candidate; actual native launch and real authorization require fresh
user consent. Offline injected test exercises no real provider/browser.
