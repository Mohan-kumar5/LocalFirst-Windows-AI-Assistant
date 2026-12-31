"""Read-only paired analysis of APF simulation records, not a simulator.

Matches the published Weak-Grid-APF-RL prospective CSV schema. Exact scenario
condition and method pairing; all rows must be successful and finite. Results
are descriptive, not a controller recommendation or grid-compliance evidence.
"""
import csv
from decimal import Decimal, localcontext
from fractions import Fraction
import hashlib
import io
import json
import re
import time

from localfirst_jobs import _csv_path, _decimal, _unique, MAX_SECONDS
from localfirst_policy import PolicyError

HEADER = ("scenario_id,method,wind,SCR,XR,Kp_i,Ki_i,Kp_dc,Ki_dc,"
          "phaseA_THD,phaseB_THD,phaseC_THD,fundamental_A_rms,DCmean,DCstd,"
          "max_DC_abs_deviation,wall_seconds,status,error_identifier").split(",")
METHODS = ("DEFAULT_PI", "HIGH_KP_PI", "INTERPOLATED_RL_TABLE")
MAX_SCENARIOS = 24


def _format(x):
    with localcontext() as ctx:
        ctx.prec = 40
        return f"{Decimal(x.numerator)/Decimal(x.denominator):.6f}"


def _comparison(new, old):
    return "lower" if new < old else "higher" if new > old else "equal"


def summarize_apf_comparison(raw, workspace, should_continue=lambda: True):
    """Only explicit pinned file, no remote requests, executable code or writes."""
    from hover_code_preview import _read_file, _text
    deadline = time.monotonic() + MAX_SECONDS
    def active():
        return time.monotonic() < deadline and should_continue()
    try:
        args = json.loads(raw, object_pairs_hook=_unique) if type(raw) is str and len(raw) <= 1000 else None
    except (ValueError, RecursionError):
        raise PolicyError("Invalid APF comparison JSON.") from None
    if type(args) is not dict or set(args) != {"file", "expected_sha256"}:
        raise PolicyError("APF comparison requires file and exact expected_sha256.")
    expected = args["expected_sha256"]
    if type(expected) is not str or not re.fullmatch("[a-f0-9]{64}", expected):
        raise PolicyError("APF comparison requires a lowercase SHA-256 pin.")
    path = _csv_path(args["file"])
    original, chain = _read_file(workspace.root, path, active, document=True)
    digest = hashlib.sha256(original).hexdigest()
    if digest != expected:
        raise PolicyError("APF CSV source SHA-256 differs from the selected pin.")
    records = {}
    conditions = {}
    try:
        reader = csv.reader(io.StringIO(_text(original), newline=""), strict=True)
        if next(reader, None) != HEADER:
            raise PolicyError("APF CSV requires the exact prospective simulation schema.")
        for n, row in enumerate(reader, 1):
            if not active():
                raise PolicyError("APF comparison stopped; no result.")
            if n > MAX_SCENARIOS * len(METHODS) or len(row) != len(HEADER):
                raise PolicyError("APF CSV shape or size rejected.")
            scenario, method = row[:2]
            if (not re.fullmatch(r"P[0-9]{2}", scenario) or method not in METHODS or
                    row[-2:] != ["SIM_OK", ""]):
                raise PolicyError("APF comparison refuses unknown, invalid or failed simulation records.")
            nums = tuple(Fraction(_decimal(v)) for v in row[2:17])
            if any(v < 0 or v > 10**6 for v in nums) or nums[1] <= 0 or nums[2] <= 0 or nums[10] <= 0:
                raise PolicyError("APF numeric range or positive operating conditions rejected.")
            cond = nums[:3]
            if scenario in conditions and conditions[scenario] != cond:
                raise PolicyError("Operating conditions differ across paired methods.")
            conditions[scenario] = cond
            values = records.setdefault(scenario, {})
            if method in values:
                raise PolicyError("Duplicate APF scenario/method record.")
            # nums index 7..9 are three recorded phase THD values; index 13
            # is recorded max DC absolute deviation, not recomputed waveforms.
            values[method] = (max(nums[7:10]), nums[13])
    except (csv.Error, OverflowError):
        raise PolicyError("Malformed APF CSV.") from None
    if (not records or len(records) > MAX_SCENARIOS or
            len(conditions) != len(set(conditions.values())) or
            any(set(rows) != set(METHODS) for rows in records.values())):
        raise PolicyError("Each distinct scenario needs one successful row for all three methods.")
    ordered = sorted(records)
    n = len(ordered)
    lines = [
        "Paired APF simulation CSV: " + path,
        f"Matched scenarios: {n}; successful records: {n*3}; same operating conditions within each scenario.",
        "Worst-phase THD (%) = max of the recorded phase A/B/C THD. Max DC deviation (V) is the recorded value, not a new waveform calculation.",
        "Per-method mean worst-phase THD (%), largest worst-phase THD (%) and mean of recorded max DC deviation (V):",
    ]
    for method in METHODS:
        if not active():
            raise PolicyError("APF comparison stopped; no result.")
        values = [records[s][method] for s in ordered]
        lines.append(f"{method}: {_format(sum(x[0] for x in values)/n)}%, "
                     f"{_format(max(x[0] for x in values))}%, "
                     f"{_format(sum(x[1] for x in values)/n)} V")
    thd = dc = both = neither = default_thd = 0
    lines.append("RL table vs HIGH_KP_PI (worst-phase THD %, recorded max DC deviation V; RL minus fixed deltas):")
    for scenario in ordered:
        if not active():
            raise PolicyError("APF comparison stopped; no result.")
        all_rows = records[scenario]
        fixed, rl, default = all_rows["HIGH_KP_PI"], all_rows["INTERPOLATED_RL_TABLE"], all_rows["DEFAULT_PI"]
        low_t, low_d = rl[0] < fixed[0], rl[1] < fixed[1]
        thd += low_t; dc += low_d; both += low_t and low_d
        neither += rl[0] >= fixed[0] and rl[1] >= fixed[1]
        default_thd += rl[0] < default[0]
        lines.append(f"{scenario}: fixed {_format(fixed[0])}% / {_format(fixed[1])} V; "
                     f"RL {_format(rl[0])}% / {_format(rl[1])} V; "
                     f"dTHD {_format(rl[0]-fixed[0])} pp, dDC {_format(rl[1]-fixed[1])} V "
                     f"({_comparison(rl[0],fixed[0])} THD; {_comparison(rl[1],fixed[1])} DC deviation).")
    lines.extend([
        f"RL THD lower than default PI: {default_thd}/{n}.",
        f"RL THD lower than high-Kp PI: {thd}/{n}; DC deviation lower: {dc}/{n}; both lower: {both}/{n}; neither lower: {neither}/{n}.",
        "Strict lower comparisons use exact rational values from the stored decimals; displayed values rounded to six decimal places.",
        "Raw CSV SHA-256: " + digest,
        "Comparison of recorded simulation outcomes only. No new MATLAB run, hardware measurement, stability proof, controller deployment or IEEE/IEC compliance claim.",
        "Read-only local analysis; no provider/model, network, writes or shell.",
    ])
    again, current_chain = _read_file(workspace.root, path, active, document=True)
    if not active() or again != original or current_chain != chain:
        raise PolicyError("APF CSV changed or comparison stopped; result discarded.")
    return "\n".join(lines)
