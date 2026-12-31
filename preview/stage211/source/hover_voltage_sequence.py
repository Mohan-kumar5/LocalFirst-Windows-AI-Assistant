"""Fundamental symmetrical components for an explicitly scoped three-phase CSV."""
import cmath,csv,hashlib,io,json,math,re,time
from decimal import InvalidOperation
from fractions import Fraction
from localfirst_jobs import _unique,_decimal,_csv_path,_display_fraction,MAX_CSV_ROWS,MAX_SECONDS
from localfirst_policy import PolicyError


def summarize_voltage_sequences(raw,workspace,should_continue=lambda:True):
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    try:arg=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid voltage sequence JSON.") from None
    fields={"file","fundamental_hz"}
    if type(arg) is not dict or set(arg) not in (fields,fields|{"expected_sha256"}):
        raise PolicyError("Provide exact file, fundamental_hz (50/60), optional expected_sha256.")
    f=arg["fundamental_hz"]
    if type(f) is not int or f not in (50,60):raise PolicyError("Choose 50 or 60 Hz explicitly.")
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):
        raise PolicyError("Expected SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);original,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(original).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected source SHA-256 mismatch.")
    previous=interval=None;channels=[[],[],[]]
    try:
        reader=csv.reader(io.StringIO(_text(original),newline=""),strict=True)
        if next(reader,None)!=["time_s","phase_a_v","phase_b_v","phase_c_v"]:
            raise PolicyError("Exact time_s,phase_a_v,phase_b_v,phase_c_v header required (phase-to-common-neutral volts).")
        for row in reader:
            if not active():raise PolicyError("Voltage sequence analysis stopped; result discarded.")
            if len(channels[0])>=MAX_CSV_ROWS or len(row)!=4:raise PolicyError("CSV row count or shape rejected.")
            timestamp,*v=map(lambda x:Fraction(_decimal(x)),row)
            if not 0<=timestamp<=10**9 or max(map(abs,v))>10**9:raise PolicyError("Timestamp or sample exceeds numerical bounds.")
            if previous is not None:
                dt=timestamp-previous
                if dt<=0 or (interval is not None and dt!=interval):raise PolicyError("Strictly increasing, exactly uniform sample timestamps required.")
                interval=dt
            previous=timestamp
            for channel,x in zip(channels,v):channel.append(float(x))
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed voltage waveform CSV.") from None
    n=len(channels[0])
    if n<32 or interval is None:raise PolicyError("At least 32 synchronized samples required.")
    periods=n*interval*f
    if periods.denominator!=1 or periods<1 or interval*f>Fraction(1,8):
        raise PolicyError("Whole-period record and at least eight samples per fundamental period required; no interpolation.")
    k=int(periods)
    angles=[math.tau*((k*j)%n)/n for j in range(n)]
    # RMS phasors referenced to the first sample: real cosine, imaginary
    # negative sine. Synchronization/phase labeling must be supplied correctly.
    phasors=[]
    for v in channels:
        if not active():raise PolicyError("Voltage sequence analysis stopped; result discarded.")
        phasors.append(math.sqrt(2)/n*complex(math.fsum(x*math.cos(t) for x,t in zip(v,angles)),
                          -math.fsum(x*math.sin(t) for x,t in zip(v,angles))))
    va,vb,vc=phasors;a=cmath.exp(2j*math.pi/3)
    v0=(va+vb+vc)/3
    v1=(va+a*vb+a*a*vc)/3
    v2=(va+a*a*vb+a*vc)/3
    # Ratios involving an almost absent positive sequence are unstable.
    # Report the projections but no finite ratio in that condition.
    peak=max(max(map(abs,v)) for v in channels)
    floor=max(peak*1e-10,1e-100)
    ratio=(f"{100*abs(v2)/abs(v1):.12g} %" if abs(v1)>floor else "undefined (positive sequence negligible at displayed numerical floor)")
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected waveform changed or analysis stopped; result discarded.")
    return "\n".join([
        "Selected synchronized three-phase project CSV: "+path,
        f"Sample rows: {n}; uniform interval: {_display_fraction(interval)} s; {f} Hz; {k} whole periods.",
        "ABC convention; phase-to-common-neutral input assumed from explicit header. RMS fundamental phasors referenced to first sample; DC and nonfundamental components excluded.",
        *(f"Phase {label} fundamental RMS: {abs(v):.12g} V" for label,v in zip("ABC",phasors)),
        f"Positive sequence RMS: {abs(v1):.12g} V",
        f"Negative sequence RMS: {abs(v2):.12g} V",
        f"Zero sequence RMS: {abs(v0):.12g} V",
        "Negative/positive ratio: "+ratio,
        f"Numerical denominator floor: {floor:.12g} V (not a protection threshold).",
        "Raw file SHA-256: "+digest,
        "Approximate finite-record projections C = sqrt(2)/N × sum(v[n] exp(-j2πkn/N)); a = exp(j120°); V1=(Va+aVb+a²Vc)/3; V2=(Va+a²Vb+aVc)/3; V0=(Va+Vb+Vc)/3.",
        "No verification of sensor wiring, phase order, neutral reference, actual frequency/aliasing, grid compliance or protection trip. Values describe supplied samples only.",
        "Read-only local calculation; no model, network, writes or shell."])
