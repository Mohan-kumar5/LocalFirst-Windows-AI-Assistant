# Stage146 selected ChatGPT catalog response review

## What changed
The existing official SIWC selected-profile catalog GET path can now parse one unambiguous HTTP/1.1 response containing a bounded model catalog. This is source-only, tested offline. It neither enrolls an account nor enables any real provider request. For catalog only, the maximum on-wire representation and separately decoded payload are each 1 MiB (1,048,576 bytes); neither the existing 262,144-byte inference limit nor issuer/key/token readers changed. Only catalog requests advertise gzip and identity; inference still advertises identity. No changes to provider usage reservations, durable pause, selected account, token lifecycle or commit policy.

- Length: require an unambiguous bounded decimal Content-Length, or close-delimited EOF. For close-delimited responses transport EOF defines the end; no independent sender length exists, so completeness beyond valid JSON/schema cannot be proved. Duplicate fields and transfer/length conflicts are refused rather than reconciled.
- Transfer: a single case-insensitive chunked coding with valid surrounding whitespace. Read actual buffered HTTPResponse bytes; require exact hex sizes, valid bounded extensions, CRLF after size and data, zero terminal chunk and mandatory final trailer CRLF. Bound chunk count, framing overhead, line size, trailers and body. Reject malformed/forbidden/duplicate trailer fields; discard permitted trailers, never promote them to response headers. No connection reuse.
- Content encoding: identity or a single complete gzip member. Strict zlib bounded decode, no unbounded flush; CRC/EOF required; no trailing bytes/members, concatenation or other codings. Both compressed and decompressed caps enforced.
- Preserve deadline, selected-profile/Stop checks, fixed HTTPS endpoint and existing signed-identity, explicit consent and durable usage protections. Refusal after a usage reservation remains pending and is not automatically retried. A completed body is not a successful committed catalog until schema and durable usage commit are independently verified.
- Redacted phase/reason diagnostics use a closed list of fixed codes such as catalog_length_over_cap, catalog_framing_conflict, catalog_transfer_unsupported, catalog_chunk_delimiter_invalid, catalog_chunk_truncated, catalog_gzip_decoded_over_cap and catalog_schema_refused. Never output raw headers/body/trailers/token, URL, account or identity in these diagnostics.

## Evidence and limits
Run from source using existing Python:
```
python -B -m unittest -v test_siwc_catalog_framing test_siwc_dispatch_diagnostics test_siwc_response test_siwc_dispatch
python -B run_offline_tests.py
```

The actual CPython HTTPResponse parser is exercised using private socketpairs with generated dummy packets, selected signed dummy account/token records and synthetic usage commits. No TCP/TLS handshake or actual provider connection is tested by these fixtures. The existing token mock occasionally raced a closed socket before draining the POST body; this test-only fixture now reads its exact bounded synthetic request body. Production token transport unchanged.

The separate Antigravity branch reported a real HTTP 200 catalog response followed by a framing refusal before body and commit, with pending usage. The exact rejected field/cause is unknown; this patch does not assert the real issue is gzip, size or transfer coding. No real retry, usage reset or actual model slugs/inference have been observed here. A valid chunked/gzip fixture is not a live provider proof.

## Next actual check (not authorized by this package)
Review usage with the account owner and obtain specific permission for one existing selected-slot recovery and one selected catalog request. Verify the exact reviewed source and isolated runtime, selected protected registration, consent/expiry and authoritative provider usage state. Do not export tokens or copy credentials, change protected roots, rotate accounts, create billing or clear holds merely to test. Capture only redacted phase/reason, HTTP status, body completion and durable commit status. If any phase fails, leave the hold pending and do not retry. Even a real catalog success would not itself prove conversational inference; separately authorize a bounded selected model request only after verified usage and eligibility.

Primary specifications reviewed:
- RFC 9112 HTTP/1.1 Message Syntax and Routing: https://www.rfc-editor.org/rfc/rfc9112.html
- RFC 9110 HTTP Semantics: https://www.rfc-editor.org/rfc/rfc9110.html
- Python zlib documented bounded decompress/eof: https://docs.python.org/3.12/library/zlib.html
- Official SIWC model catalog schema (models, visibility, slug): https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference

No external implementation copied. Actual native Windows and live provider response remain unverified.
