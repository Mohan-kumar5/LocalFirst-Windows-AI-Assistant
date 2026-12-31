# Stage116 HTTP response end-of-stream fix
The native Stage114 public metadata diagnostic reached verified TLS 1.3 and
HTTP200, then failed before JSON parsing. The exact CPython HTTPConnection
close-response lifecycle was reproduced offline: after the final length byte,
HTTPResponse closes its file, detached peer fileno becomes -1, and another
peer.settimeout raises OSError. This independently reproduces a concrete
compatible error mechanism; native diagnostic did not expose exact exception.
Use one shared bounded reader for official issuer GETs, token/revocation POST,
and selected catalog/inference candidate. Check response.isclosed before
resetting socket timeout, still compare exact declared length and maximum,
recheck deadline/stop after every read and on exit. Explicit response.close
even when HTTPConnection has detached its socket (including error/redirect).
TLS certificate/hostname verification, fixed HTTPS endpoints, no redirect,
proxy, retry/query/cache, strict framing headers and cumulative time/size
limits remain unchanged. CPython parser handles the content framing; underlying
OS connect/DNS and stdlib parser limitations remain. New offline tests exercise
real CPython HTTPResponse with local socketpairs (not TLS handshake), including
successful discovery then JWKS, exact length and cap, chunked and close-delimited
body, zero body, missing terminal chunk, truncation, oversize, redirect,
conflicting framing, timeout and post-read cancellation. No actual provider,
account, MILES or real sign-in. A separately approved actual public metadata
retest is required before declaring the native issue fixed.
