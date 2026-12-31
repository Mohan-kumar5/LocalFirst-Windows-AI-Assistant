# Stage 197 — persistent release-uncertainty visibility

Stage 196's recorder conservatively refuses a second device open after
uncertain release, but ordinary readiness refresh re-enabled the Mic UI and
overwrote the warning. Three regression cases reproduced this.

- Typed recorder exception for the known uncertain-release boundary. The
  authenticated local client maps this exception to a fixed composer event;
  ordinary error text cannot create that event.
- On either Finish or Stop, the failure latches in the composer state before
  worker settlement; discard transcript, disable Mic and retain a red
  release-unconfirmed warning across refresh, compact/expanded views and
  ordinary status changes. No UI reset clears it. Close the floating control;
  do not interpret this instruction as proof the driver is off.
- Server readiness refresh remains available; it cannot authorize another mic
  capture. Local typed chat is unchanged. Existing recorder process quarantine
  is unchanged. Stale results cannot become a transcript.
- Real mic/WinMM and actual Tk rendering remain unverified. Simulated widget
  sinks and actual local authenticated fixture HTTP are not Windows evidence.
- No provider, account, device, external request, download or installation.

Review exact source and manifest pins before any authorized native test.
