# Stage 196 — native push-to-talk boundaries

Independent source-only increment from accepted C195. No Windows device, voice
recording, ASR model, or provider was accessed. The driver tests inject a fake
WinMM ABI with synthetic PCM. These tests prove code paths, not actual driver
behavior/latency or continuous voice.

- Hold one nonblocking in-process device lease through capture and cleanup.
- If the full-buffer flag or monotonic eight-second deadline has been reached
  when Finish is observed, discard rather than transcribe the recording.
- Check cancellation again after cleanup, before returning WAV.
- Try independent safe cleanup steps even if a preceding driver call raises.
  If a queued buffer has not been returned, do not unprepare it. A failure
  retains the handle, header and buffer and refuses further capture in process.
  This is a conservative quarantine; it does not prove a device is off.
- Existing explicit Finish/review, local-only transcription and no auto-send
  are unchanged. No promise of cross-process isolation, prompt hardware cleanup
  under a driver hang, live interruption, or Tamil recognition accuracy.

Microsoft primary API references, reviewed 2026-12-31:
https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/nf-mmeapi-waveinreset
https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/nf-mmeapi-waveinunprepareheader
https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/nf-mmeapi-waveinclose

Real native mic and release tests still need specific owner consent and target
hardware. Do not install or activate this package automatically.
