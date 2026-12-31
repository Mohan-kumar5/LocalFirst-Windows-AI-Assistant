# Stage181 — Offline synchronized voltage/current sample power

Choose Offline tools, place a UTF-8 CSV in the selected project, and explicitly send:

```
/csv-wavepower {"file":"waveform.csv"}
```

The composer tool **Offline waveform V/I power & PF (edit file)** prepares an editable command, never auto-sends or reads a file. Exact CSV format, for example:

```csv
time_s,voltage_v,current_a
0.000,24,2
0.001,-24,-2
0.002,24,2
0.003,-24,-2
```

Only numeric synchronized samples and explicit seconds/volts/amperes are accepted; 2–2,000 rows within the existing 64 KiB document cap. Timestamps must be nonnegative, strictly increasing and exactly equally spaced (no inferred units, jitter correction, interpolation, or resampling). Input numerics are finite bounded decimals; voltage and current signed, magnitude <= 1e9; time <= 1e9 seconds. The command requires Offline mode with no remote consent. Selected file read is bounded and read-only; the raw bytes and descriptor identity are rechecked after arithmetic. Any changed input, Stop, path escape/link or cancelled result refuses.

For N simultaneous samples, the equal-weight discrete moments are mean(v²), mean(i²), mean(v*i). Voltage/current sample RMS are the square roots of the first two; active sample power P is mean(v*i); sample apparent power S is Vrms*Irms; signed true sample PF is P/S. Exact rational sums are used, then bounded decimal square roots; irrational results are labeled approximate. Zero apparent power is refused (PF undefined). The example yields 24 V, 2 A, 48 W, 48 VA and PF 1. Reverse the supplied current reference and the active power and PF reverse sign.

Analytical generated cases checked through actual authenticated local HTTP: in-phase 48W/48VA/PF1, quarter-cycle quadrature 0W/1VA/PF0, sampled lagging P1/VA sqrt(2)/PF1/sqrt(2), 64 synchronized samples with orthogonal 120 V fundamental and RMS current components 3 A fundamental + 4 A third harmonic yield 360W/600VA/PF0.6, reverse reference −48W/48VA/PF−1. Exact input SHA-256 and unchanged source checked, zero/mixed units/nonfinite/bad spacing/shape/scope rejected.

These are sample statistics, including DC, conditional on valid simultaneous measurements. They do not establish continuous-time power, measurement accuracy, actual waveform bandwidth, phase/displacement PF, reactive power, number of phases, distortion standards, grid performance, equipment ratings, or hardware protection. No model, provider, network, file write or native operation. Linux generated-input and synthetic UI tests only; actual Windows, live electrical signals and physical equipment not tested.

## Stage182: ready-to-try isolated preview

The portable preview creates a fixed 64-row generated harmonic waveform only in its own temporary workspace. Click **Prepare waveform RMS, power & PF**, then explicitly Send. The command is pinned to the exact generated file SHA-256 4006567126454a86c3daf230b952f2f43d936b876ea83c029cecd919047fa3df (2,520 bytes). It refuses changed bytes rather than silently comparing a modified example. Optional expected_sha256 on a manually prepared waveform command is checked against the raw input before calculating and exact bytes are read back after. No overwrite of a pending composer draft, no automatic send, model, remote access or native device.
