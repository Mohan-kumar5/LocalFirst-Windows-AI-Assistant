"""Balanced sinusoidal 3-phase load equations, local educational calculation."""
from decimal import Decimal,localcontext,DecimalException
import json
from localfirst_policy import PolicyError

FIELDS={"line_voltage_rms_v","line_current_rms_a","power_factor","pf_type"}
EXAMPLE='/power3 {"line_voltage_rms_v":415,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}'

def unique(pairs):
    d={}
    for key,value in pairs:
        if key in d:raise PolicyError("Duplicate power calculation field")
        d[key]=value
    return d

def constant(_):
    raise PolicyError("Expected finite numeric values")

def number(v,low,high,min_nonzero=Decimal("1e-6")):
    if type(v) is not Decimal or not v.is_finite():raise PolicyError("Use finite JSON decimal numbers, not text or booleans")
    if len(v.as_tuple().digits)>24 or not -24<=v.as_tuple().exponent<=24:
        raise PolicyError("Numeric precision or exponent outside supported range")
    if not low<=v<=high or (v and v.copy_abs()<min_nonzero):
        raise PolicyError("Power parameter outside supported range")
    return v

def fmt(n):
    if not n:return "0"
    return format(n,'.9g')

def calculate_power3(payload,*,should_continue=lambda:True):
    if type(payload) is not str or not 1<=len(payload)<=600:
        raise PolicyError("Use "+EXAMPLE)
    try:
        d=json.loads(payload,parse_int=Decimal,parse_float=Decimal,
                     parse_constant=constant,object_pairs_hook=unique)
    except (ValueError,DecimalException,RecursionError):raise PolicyError("Invalid bounded power calculation JSON; use "+EXAMPLE) from None
    if type(d) is not dict or set(d)!=FIELDS:raise PolicyError("Provide exactly line_voltage_rms_v, line_current_rms_a, power_factor, and pf_type")
    voltage=number(d["line_voltage_rms_v"],Decimal("1e-6"),Decimal("1e7"))
    current=number(d["line_current_rms_a"],Decimal(0),Decimal("1e7"))
    pf=number(d["power_factor"],Decimal(0),Decimal(1),Decimal("1e-12"))
    kind=d["pf_type"]
    if type(kind) is not str or kind not in ("lagging","leading","unity"):
        raise PolicyError("Choose pf_type: lagging, leading or unity")
    if (kind=="unity")!=(pf==1):raise PolicyError("Unity requires PF=1; otherwise select lagging or leading")
    if not should_continue():raise PolicyError("Power calculation stopped")
    with localcontext() as ctx:
        ctx.prec=50
        apparent=Decimal(3).sqrt()*voltage*current
        active=apparent*pf
        # (1-pf)*(1+pf) is stable near unity. Load sign convention.
        reactive=apparent*((1-pf)*(1+pf)).sqrt()
        if kind=="leading":reactive=-reactive
        residual=(apparent*apparent-active*active-reactive*reactive).copy_abs()
        tolerance=max(Decimal("1e-80"),apparent*apparent*Decimal("1e-45"))
        ok=residual<=tolerance
        text=(
            "Balanced sinusoidal three-phase load calculation (RMS line-to-line voltage, RMS line current).\n"
            f"V_LL={voltage} V, I_L={current} A, PF={pf} ({kind})\n"
            f"S = √3 × V_LL × I_L = {fmt(apparent)} VA\n"
            f"P = S × PF = {fmt(active)} W\n"
            f"Q = ±S × √(1−PF²) = {fmt(reactive)} var\n"
            f"Numerical power-triangle identity before display rounding: {'PASS' if ok else 'FAIL'} (P² + Q² = S²).\n"
            "Displayed power values rounded to 9 significant digits. Load convention: positive Q inductive/lagging, negative Q capacitive/leading. "
            "Ideal balanced sinusoidal load only; not an unbalanced/harmonic system, equipment rating, protection setting or physical measurement."
        )
    if not should_continue():raise PolicyError("Power calculation stopped; result discarded")
    return {"ok":ok,"text":text,"apparent_va":apparent,"active_w":active,"reactive_var":reactive,
            "identity_residual_va2":residual,"identity_tolerance_va2":tolerance}
