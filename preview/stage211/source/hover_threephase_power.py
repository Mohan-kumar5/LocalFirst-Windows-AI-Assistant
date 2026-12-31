"""Read-only finite-record four-wire ABC power from synchronized samples."""
import csv,hashlib,io,json,math,re,time
from decimal import InvalidOperation
from fractions import Fraction
from localfirst_jobs import _unique,_decimal,_csv_path,_display_fraction,MAX_CSV_ROWS,MAX_SECONDS
from localfirst_policy import PolicyError

HEADER=["time_s","phase_a_v","phase_b_v","phase_c_v","phase_a_a","phase_b_a","phase_c_a"]

def summarize_threephase_power(raw,workspace,should_continue=lambda:True):
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    def check():
        if not active():raise PolicyError("ABC power analysis stopped; result discarded.")
    try:arg=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid ABC power JSON.") from None
    fields={"file","fundamental_hz"}
    if type(arg) is not dict or set(arg) not in (fields,fields|{"expected_sha256"}):
        raise PolicyError("Provide exact file, fundamental_hz (50/60), optional expected_sha256.")
    f=arg["fundamental_hz"]
    if type(f) is not int or f not in (50,60):raise PolicyError("Choose 50 or 60 Hz explicitly.")
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):
        raise PolicyError("Expected SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);raw_file,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(raw_file).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected source SHA-256 mismatch.")
    previous=interval=None;channels=[[] for _ in range(6)]
    try:
        reader=csv.reader(io.StringIO(_text(raw_file),newline=""),strict=True)
        if next(reader,None)!=HEADER:raise PolicyError("Exact time_s,phase_a_v,phase_b_v,phase_c_v,phase_a_a,phase_b_a,phase_c_a header required; common neutral volts and phase currents in amperes.")
        for row in reader:
            check()
            if len(channels[0])>=MAX_CSV_ROWS or len(row)!=7:raise PolicyError("CSV row count or shape rejected.")
            timestamp,*values=map(lambda x:Fraction(_decimal(x)),row)
            if not 0<=timestamp<=10**9 or max(map(abs,values))>10**9:raise PolicyError("Timestamp or sample exceeds numerical bounds.")
            if previous is not None:
                dt=timestamp-previous
                if dt<=0 or (interval is not None and dt!=interval):raise PolicyError("Strictly increasing, exactly uniform sample timestamps required.")
                interval=dt
            previous=timestamp
            for c,x in zip(channels,values):c.append(float(x))
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed ABC power CSV.") from None
    n=len(channels[0])
    if n<32 or interval is None:raise PolicyError("At least 32 synchronized samples required.")
    periods=n*interval*f
    if periods.denominator!=1 or periods<1 or interval*f>Fraction(1,8):raise PolicyError("Whole-period record and at least eight samples per fundamental period required; no interpolation.")
    k=int(periods);angles=[math.tau*((k*j)%n)/n for j in range(n)]
    cosines=[math.cos(x) for x in angles];sines=[math.sin(x) for x in angles]
    def rms(x):return math.sqrt(math.fsum(y*y for y in x)/n)
    def phasor(x):
        return math.sqrt(2)/n*complex(math.fsum(y*z for y,z in zip(x,cosines)),-math.fsum(y*z for y,z in zip(x,sines)))
    def fmt(x):return f"{x:.12g}"
    def pf(p,s):return fmt(max(-1,min(1,p/s))) if s>0 else "undefined (zero apparent power)"
    powers=[];qs=[];appar=[];lines=[]
    for label,v,i in zip("ABC",channels[:3],channels[3:]):
        check();vr,ir=rms(v),rms(i);p=math.fsum(x*y for x,y in zip(v,i))/n;s=vr*ir
        q=(phasor(v)*phasor(i).conjugate()).imag
        powers.append(p);qs.append(q);appar.append(s)
        lines.extend([f"Phase {label} voltage RMS: {fmt(vr)} V",f"Phase {label} current RMS: {fmt(ir)} A",f"Phase {label} active power: {fmt(p)} W",f"Phase {label} fundamental reactive power: {fmt(q)} var",f"Phase {label} apparent power: {fmt(s)} VA",f"Phase {label} signed sample PF: {pf(p,s)}"])
    p,q,s=map(math.fsum,(powers,qs,appar));neutral=rms([math.fsum(x) for x in zip(*channels[3:])])
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=raw_file or current_chain!=chain:raise PolicyError("Selected waveform changed or analysis stopped; result discarded.")
    return "\n".join(["Selected synchronized four-wire project CSV: "+path,
        f"Sample rows: {n}; uniform interval: {_display_fraction(interval)} s; {f} Hz; {k} whole periods.",
        "Assumes phase-to-common-neutral voltage and signed currents into load. All sample RMS and active powers include DC and sampled distortion. Fundamental Q only, positive inductive under load convention.",
        *lines,f"Total active power: {fmt(p)} W",f"Total fundamental reactive power: {fmt(q)} var",
        f"Arithmetic apparent power: {fmt(s)} VA",f"Arithmetic apparent signed PF: {pf(p,s)}",
        f"Inferred neutral RMS: {fmt(neutral)} A",
        "Definitions: P=sum(mean(v*i)); arithmetic S=sum(Vrms*Irms); PF=P/S; Q1=sum(Im(V1*conj(I1))) using RMS fundamental DFT. Neutral current inferred by KCL as negative sum of three line currents; not measured.",
        "Arithmetic apparent power is not effective apparent power or a compliance metric for distorted/unbalanced loads. No assumption P²+Q1²=S². No verification of wiring, calibration, actual frequency, anti-aliasing, neutral path or equipment ratings.",
        "Raw file SHA-256: "+digest,"Read-only local calculation; no model, network, writes or shell."])
