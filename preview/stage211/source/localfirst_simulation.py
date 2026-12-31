"""Bounded educational RC step-response simulation, no files, shell or network.

The only model is an ideal resistor and capacitor charged by a constant source.
Integration uses fourth-order Runge-Kutta; verification uses the independent
analytic solution. No claim of physical validation, SPICE or arbitrary circuits.
"""
import json
import math
from localfirst_policy import PolicyError

MAX_STEPS=4000
_FIELDS={"resistance_ohm","capacitance_f","source_v","duration_s","steps"}

def _pairs(items):
    result={}
    for k,v in items:
        if k in result:raise PolicyError("Duplicate simulation input")
        result[k]=v
    return result

def _constant(_):
    raise PolicyError("Simulation parameters must be finite")

def _number(value,lower,upper):
    if type(value) not in (int,float):raise PolicyError("Expected bounded numeric SI parameters")
    if not lower<=value<=upper:raise PolicyError("Simulation parameter outside supported bounds")
    return float(value)

def simulate_rc(argument,should_continue=lambda:True):
    if type(argument) is not str or len(argument)>1000:raise PolicyError("Invalid simulation command")
    name,sep,payload=argument.partition(" ")
    if name!="rc" or not sep:raise PolicyError("Use /simulate rc with explicit JSON SI parameters")
    try:
        d=json.loads(payload,object_pairs_hook=_pairs,parse_constant=_constant)
    except (ValueError,RecursionError):raise PolicyError("Invalid simulation JSON") from None
    if type(d) is not dict or set(d)!=_FIELDS:raise PolicyError("Expected exactly resistance_ohm, capacitance_f, source_v, duration_s, steps")
    r=_number(d["resistance_ohm"],10,1e6)
    c=_number(d["capacitance_f"],1e-9,.1)
    v=_number(d["source_v"],.01,24)
    duration=_number(d["duration_s"],1e-9,2e6)
    steps=d["steps"]
    if type(steps) is not int or not 20<=steps<=MAX_STEPS:raise PolicyError("Steps must be an integer from 20 through 4000")
    tau=r*c
    ratio=duration/tau
    h=ratio/steps
    if not .1<=ratio<=20 or h>.1:raise PolicyError("Duration must be 0.1–20 time constants, with step size <= 0.1 time constant")
    # Normalize time and voltage, integrating dy/d(t/tau) = 1-y.
    # Reference is evaluated independently using expm1.
    y=0.0;max_error=0.0;samples=[];last=0.0
    picks={round(j*steps/10) for j in range(11)}
    tolerance=max(1e-9,v*1e-6)
    for i in range(steps+1):
        if not should_continue():raise PolicyError("Simulation stopped; no result returned")
        if i:
            k1=1-y
            k2=1-(y+h*k1/2)
            k3=1-(y+h*k2/2)
            k4=1-(y+h*k3)
            y+=h*(k1+2*k2+2*k3+k4)/6
        expected=-math.expm1(-i*h)
        actual=v*y
        reference=v*expected
        error=abs(actual-reference);max_error=max(max_error,error)
        if not (math.isfinite(actual) and last-1e-12<=actual<=v+1e-12):
            raise PolicyError("RC solver failed physical bounds")
        last=actual
        if i in picks:samples.append((duration*i/steps,actual,reference))
    if not should_continue():raise PolicyError("Simulation stopped; no result returned")
    ok=max_error<=tolerance
    lines=[
        "Ideal RC charging simulation — numerical RK4 vs analytic reference.",
        f"R={r:.9g} Ω, C={c:.9g} F, source={v:.9g} V, initial capacitor voltage=0 V",
        f"Time constant={tau:.9g} s; duration={duration:.9g} s; steps={steps}",
        f"Final simulated voltage={last:.9g} V; reference={v*(-math.expm1(-ratio)):.9g} V",
        f"Maximum absolute error across {steps+1} samples={max_error:.9g} V; tolerance={tolerance:.9g} V — {'PASS' if ok else 'FAIL'}",
        "Selected samples (time_s, numerical_v, analytic_v):",
        *(f"{t:.9g}, {a:.9g}, {ref:.9g}" for t,a,ref in samples),
        "Ideal mathematical model only. No SPICE, MATLAB, physical circuit, or model-generated claims."
    ]
    return {"ok":ok,"text":"\n".join(lines),"samples":samples,"max_error_v":max_error,"tolerance_v":tolerance,"steps":steps,"final_v":last}
