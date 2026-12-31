# Offline three-phase voltage symmetrical components (Stage 198)

In Hover select one project containing a CSV of aligned A, B and C phase voltages
to the same neutral reference. The exact header is
`time_s,phase_a_v,phase_b_v,phase_c_v`. Units: seconds and volts. This is NOT a
line-to-line measurement analysis. Do not mix phase labels, sampling clocks,
references or units.

Select Offline tools, then explicitly Send:
```
/csv-sequences {"file":"phases.csv","fundamental_hz":50}
```
Use 60 instead of 50 when appropriate. Optional `expected_sha256` binds the
specific raw file. The source is independently re-read after calculation; no
write, model, tool shell, external provider or simulation is triggered. The
existing Data verification switch and global Stop apply.

The DFT of each integer-period sampled record estimates its RMS phasor using
the first sample as phase reference. With a = exp(j120°), the sequence
components for ABC labels are V0=(Va+Vb+Vc)/3,
V1=(Va+aVb+a²Vc)/3, V2=(Va+a²Vb+aVc)/3.
The output reports fundamental phase RMS, each sequence magnitude, and
100|V2|/|V1| only when the denominator is numerically meaningful. The output
is not the same as maximum deviation from mean phase voltage. It is not a
standard-compliance or relay-trip decision. Nonfundamental components are
excluded; aliasing, frequency drift and sensor wiring remain unverified.

Tests generate mixed 230 V positive, 11.5 V negative and 4 V zero sequence
with independently different phasor angles, DC offsets and fifth harmonic.
They verify both 50 Hz/200 rows and 60 Hz/500 rows, direct balance/reversal,
zero sequence and undefined ratios, malformed source and uniform-time guard,
file change and Stop, explicit offline selection, and plugin switch.

No actual grid, relay, equipment, measurement, live Windows PC or model
inference was used. These are example sampled-data calculations for analysis,
not directions for live electrical operations.
