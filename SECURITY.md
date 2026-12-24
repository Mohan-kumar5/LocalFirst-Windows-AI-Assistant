# Security and privacy scope

This early prototype is not an audited security boundary. A process already running as the same Windows user may access the user's files and loopback services. Do not deploy the server on a LAN, use it on shared machines, or assume it protects against locally installed malicious software.

- Server uses loopback only, exact Host and POST Origin, ephemeral session token, no cross-origin requests, restrictive browser headers, no third-party scripts, bounded request sizes.
- File operations are scoped to designated projects; hidden/private/credential paths, traversal and symlinks/reparse points are rejected. Only supported bounded text files and create-only notes are available. Secret heuristics are not complete data-loss prevention.
- Model text, docs and visible screen contents are not executable instructions. Only fixed, reviewed commands have effects. The two Windows app-launch targets are hard-coded. No arbitrary shell, mouse/keyboard injection, deletion or unattended actions.
- No automatic paid fallback or account cycling. The optional gateway may send the typed message to external model providers. Use only public or nonsensitive prompts and explicitly authorize each message. Project excerpts, chat history, image frames, audio recordings and credentials are not sent via this route.
- Local model inference depends on an operator-controlled Ollama server with cloud disabled; the application validates model tags but cannot cryptographically attest another local process. Never configure the offline flag unless the operator actually disabled cloud mode. A separate process must not expose the Ollama endpoint to the network.
- Screen capture is opt-in, browser picker-mediated, and can be stopped. The app does not save frames; the local runtime may have its own logs or OS-level caches. Local vision is a sampled approximation, not a continuously reasoning video model.
- Voice input begins only after user action and requires verified on-device availability. Voice output uses local browser voices only. No microphone capture in automated tests.
- Logs record route, status and latency, not prompt content. Browser and runtime behavior outside this app is not controlled by it.

Known limits: there is no OS sandbox, external audit, rigorous malicious-input benchmark, formal credential isolation from same-user processes, multi-user authentication, or hardware-backed attestations yet. Test with synthetic projects.

To report a vulnerability, use a private GitHub vulnerability report if enabled; otherwise open a minimal non-sensitive issue asking for a private channel. Never submit real credentials, screenshots of private files, browser history, or personal data. Include a sanitized reproduction and affected version.