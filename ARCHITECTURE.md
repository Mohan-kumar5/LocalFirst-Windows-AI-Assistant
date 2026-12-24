# Architecture and system boundaries

## Component diagram

```text
Browser (loopback, ephemeral tab)
  typed chat / displayed live MediaStream / on-device speech controls
      | JSON POST, exact origin and session token
      v
LocalFirst HTTP server on 127.0.0.1
      |
      +-- deterministic calculator and project retrieval -- scoped text files
      +-- proposal gate --> explicit approval --> new note / allowlisted app
      +-- public search handoff / allowlisted HTTPS documentation read
      +-- local model adapter --> Ollama loopback 127.0.0.1:11434
      |      text, local excerpts, opt-in sampled video frame
      +-- optional free gateway --> 127.0.0.1:20128/v1
             only current typed prompt -- explicit consent; no file or frame
```

A project registry enumerates only configured workspaces. Paths and file classes are checked before reads. Document chunks are scored by lexical overlap with line ranges; the cache expires after 30 seconds and validates the file signature before reuse. A project switch clears local conversation context in the UI.

Auto mode first routes deterministic commands to the local tool. If a generative answer is needed, a configured local model is preferred. Complex requests can use the specifically authorized free-only gateway only after the user selects per-message consent; the gateway's advertised models must be exactly the expected alias. A rate-limit response pauses requests rather than changing accounts or falling back to paid models.

The live preview is a browser MediaStream from getDisplayMedia, or a clearly labeled synthetic canvas stream. Preview targets 10 FPS (demo 8 FPS) but is not a measured throughput claim. Analysis samples one JPEG periodically (every six seconds, while skipping busy intervals, no overlapping requests), sending it only to a configured local vision model. Screen questions use the current frame after user initiation. Timestamped sample responses show when the frame was captured. Per the [Ollama thinking controls](https://docs.ollama.com/capabilities/thinking), the vision request asks for a direct final answer instead of spending the limited output budget on hidden reasoning. No capture or upload occurs by default.

Text recognition checks browser on-device API capability and local pack availability. The speech selector filters browser voices by localService. The prototype never requests silent background capture, remote speech, or wake-word access.

Tools do not execute model-generated text. A human reviews the exact operation, and the one-time approval binds its payload and expiry. Stop invalidates pending proposals and discards subsequent model results; it cannot undo a completed action or force cancellation of a provider operation already underway.

Future interfaces: typed adapters, bounded browser/Windows accessibility actions, task-level memory, streamed inference, model capabilities and telemetry. No unrestricted general-purpose agent until independent safety tests and a user-visible permission model exist.