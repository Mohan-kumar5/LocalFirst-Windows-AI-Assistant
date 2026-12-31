# Stage 199: floating control close waits for owned voice/capture work

Closing the floating control during native mic capture/check previously
destroyed the UI (and could exit the daemon process) before recorder cleanup
returned. If screen and mic were active, the screen could settle first and
trigger premature close. Four tests reproduce that behavior against C198.

C199 tracks mic-work in flight from the actual begin/settled mailbox boundary.
Close requests the same owned cancellation as Stop, discards any transcript,
blocks new commands while closing and waits for owned screen and mic workers
to report settlement. Tick consumes both queues before deciding. Repeated
Close does not bypass the wait. If the mic reports release uncertainty,
the warning stays visible and Mic remains disabled; a second deliberate Close
may leave the window without asserting hardware release.

Ordinary typed chat close behavior is unchanged when no screen or mic work
is active. A genuine driver hang is not resolved by this logic: waiting may
continue, and a process crash/OS termination is outside the guarantee.
Screen-controller settlement is not independent proof that hardware capture
ceased; existing screen self-report wording is unchanged.

Tests use production ComposerState and FloatingComposer handlers, actual
authenticated loopback with injected recorder waiting on a fixture gate, and
headless widget sinks. No real Tk, WinMM, device, model, signed-in provider or
user computer was accessed. Real target-window/voice/driver validation and
explicit consent remain necessary. Do not install or launch automatically.
