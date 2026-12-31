# Sampled voltage RMS event analysis (Stage194)

Select Offline tools in Hover. With an explicitly selected project CSV of
`time_s,voltage_v`, submit:
```
/csv-waveevents {"file":"events.csv","fundamental_hz":50,"periods_per_window":1,"nominal_voltage_v":100,"lower_ratio":0.9,"upper_ratio":1.1}
```
Optional expected_sha256 pins exact bytes. The isolated preview includes a
generated nine-window example; Prepare fills the editable draft only. Send
explicitly starts the bounded read-only operation.

The exact timestamps must be uniformly spaced. N = periods/(frequency × dt)
must be an integer, at least eight samples per period. Discarding partial
windows or inferring missing samples is prohibited. Compute mean squared
voltage in each non-overlapping window; compare with squared nominal times
user ratios before rounding; consecutive same-class windows are grouped.
Equality is in-band. Zero is a below-threshold window, not a separate
interruption class. At 60 Hz a three-period block can fit a decimal timestamp
grid exactly, e.g. 500 × 100 microseconds. Frequency is user supplied, not measured.

This is educational offline postprocessing, not real-time protection,
measurement, IEC/IEEE conformance, or detection of precise transitions.
Window alignment and DC affect results; short events can be missed.
The selected source identity and bytes are rechecked before output. No model,
network, account, shell, external simulation, or device action.
