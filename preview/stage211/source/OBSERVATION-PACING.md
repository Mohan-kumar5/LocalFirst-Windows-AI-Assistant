# Adaptive automatic observation pacing

This independent browser-side change is inspired by the public renderer's
idle/active pacing principle in https://github.com/JuanQuenga/skydive-ios/blob/main/Examples/CellUseDemo/SkydiveRenderer.swift (Apache-2.0 original project, reviewed blob d3d4b97d4c9eb4cda23a9d61b4e189a2ca6a89b0).
No code, imagery, private-protocol connection, or implementation-specific timing was copied.

Hover's existing automatic local **analysis sample** scheduler uses a 2 s
minimum cycle and 750 ms rest. After three consecutive exact duplicate samples
already skipped by the existing digest gate, the next cycle target becomes 4 s.
A change, busy/not-ready check, stop, new generation, or other non-duplicate
returns to normal pacing. Existing 30 s duplicate-inference freshness gate,
one-flight drain, explicit sharing, Stop, user-question priority and local-only
model selection remain unchanged. The renderer's live preview is not slowed.
No claim of video FPS or continuous model processing is made.

A scheduled callback that was queued before cancellation may not clear a new
generation's timer. The callback checks its own timer identity; the generation
and scope are rechecked before sampling. Tests reproduce both missing backoff
and lost timer before the fix, then exercise duplicate, changed, cancelled and
restarted scopes through the production app.js using controlled fake timers and
synthetic DOM/media transport. No native Windows capture, live model, provider,
screen permission or actual hardware power measurement was involved.

Tradeoff: after idle, a changed screen may wait up to approximately 4 s plus
browser scheduling delays before automatic analysis samples it. Manual questions
still take their own fresh sample; the power/CPU benefit is not measured.
