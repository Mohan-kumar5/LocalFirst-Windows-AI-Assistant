# Stage120 selected protected status review
Separate interactive Windows command, exact same isolated root/source and
published source-manifest SHA as the authorization entry:
  <isolated-python.exe> -I -B <root>\source\hover_siwc_operator.py --review-status --root <root> --manifest-sha256 <published-sha>
Type REVIEW CHATGPT RECORDS. It opens a local read-only review server with
no model/gateway configuration, no browser launch; open its printed local
URL yourself. Settings > Agent logins > ChatGPT > select slot > Inspect.
This explicit status request uses the existing protected store in the
same root, only if present. Native existing-only lock opens cannot create
or initialize store, lock, registration or usage data. No writes to
protected account storage. New empty isolated review workspace is allowed.
Other mutation/chat/model/native control POST routes are refused in this
review server; Stop/Resume are local session controls. Default normal
server has no status adapter and returns 404. Renderer cannot choose root.
The authenticated same-origin endpoint returns only selected slot state,
local recorded plan permission, and protected provider-wide usage state.
Local record saved does not assert live account/permission/model access.
No account ID/email/client/revision/URL/token, no automatic activation.
Busy or missing lock, changed registration, unreadable data, invalid input
and Stop fail closed. Even an expired/quarantined/registered record or
provider usage pause cannot enable inference. A missing usage marker is
uninitialized, not ready. No reset or provider request is issued.
Native read-only mode remains unverified on Windows; actual native status
review requires separate user approval. Synthetic signed store and UI
tested in cloud, no actual account or provider operation.
