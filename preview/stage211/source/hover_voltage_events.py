"""Offline, user-threshold voltage RMS events, with exact sampled window boundaries."""
import csv,hashlib,io,json,re,time
from decimal import Decimal,InvalidOperation,localcontext
from fractions import Fraction
from localfirst_jobs import _unique,_decimal,_csv_path,_display_fraction,MAX_CSV_ROWS,MAX_SECONDS
from localfirst_policy import PolicyError

def summarize_voltage_events(raw,workspace,should_continue=lambda:True):
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    try:
        arg=json.loads(raw,object_pairs_hook=_unique,parse_float=Decimal) if type(raw) is str and len(raw)<=1200 else None
    except (ValueError,RecursionError,InvalidOperation):raise PolicyError("Invalid voltage event JSON.") from None
    fields={"file","fundamental_hz","periods_per_window","nominal_voltage_v","lower_ratio","upper_ratio"}
    if type(arg) is not dict or set(arg) not in (fields,fields|{"expected_sha256"}):
        raise PolicyError("Provide file, fundamental_hz, periods_per_window, nominal_voltage_v, lower_ratio and upper_ratio; optional expected_sha256.")
    f,p=arg["fundamental_hz"],arg["periods_per_window"]
    if type(f) is not int or f not in (50,60) or type(p) is not int or not 1<=p<=10:
        raise PolicyError("Select 50/60 Hz and 1–10 whole periods per window.")
    def number(name):
        value=arg[name]
        if type(value) not in (int,Decimal):raise PolicyError("Use explicit numeric thresholds, not booleans or strings.")
        return Fraction(_decimal(value))
    nominal,lower,upper=map(number,("nominal_voltage_v","lower_ratio","upper_ratio"))
    if not Fraction(1,1000)<=nominal<=10**9 or not 0<lower<1<upper<=10:
        raise PolicyError("Positive nominal voltage and ratios 0 < lower < 1 < upper ≤ 10 required.")
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):
        raise PolicyError("Expected SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);original,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(original).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected source SHA-256 mismatch.")
    first=previous=interval=None;squares=[]
    try:
        reader=csv.reader(io.StringIO(_text(original),newline=""),strict=True)
        if next(reader,None)!=["time_s","voltage_v"]:raise PolicyError("Exact time_s,voltage_v header required.")
        for row in reader:
            if not active():raise PolicyError("Voltage event analysis stopped; result discarded.")
            if len(squares)>=MAX_CSV_ROWS or len(row)!=2:raise PolicyError("CSV row count or shape rejected.")
            timestamp,v=map(lambda value:Fraction(_decimal(value)),row)
            if not 0<=timestamp<=10**9 or abs(v)>10**9:raise PolicyError("Sample or timestamp exceeds bounds.")
            if previous is not None:
                dt=timestamp-previous
                if dt<=0 or (interval is not None and dt!=interval):raise PolicyError("Strictly increasing, exactly uniform sample timestamps required.")
                interval=dt
            else:first=timestamp
            previous=timestamp;squares.append(v*v)
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed voltage waveform CSV.") from None
    if interval is None:raise PolicyError("Insufficient samples.")
    n=Fraction(p,f)/interval
    if n.denominator!=1 or n<8*p or n>MAX_CSV_ROWS:
        raise PolicyError("Window must contain an exact integer count with ≥8 samples per period; no interpolation. At 60 Hz, try three periods if the timestamp grid permits.")
    n=int(n)
    if len(squares)%n:raise PolicyError("Partial final window refused; provide complete windows.")
    limits=((nominal*lower)**2,(nominal*upper)**2)
    counts={"SAG":0,"SWELL":0,"IN-BAND":0};events=[]
    for start in range(0,len(squares),n):
        if not active():raise PolicyError("Voltage event analysis stopped; result discarded.")
        ms=sum(squares[start:start+n])/n
        kind="SAG" if ms<limits[0] else "SWELL" if ms>limits[1] else "IN-BAND"
        counts[kind]+=1
        index=start//n+1
        if kind=="IN-BAND":continue
        if events and events[-1][0]==kind and events[-1][2]==index-1:
            e=events[-1];e[2]=index;e[3]=min(e[3],ms);e[4]=max(e[4],ms)
        else:
            if len(events)>=100:raise PolicyError("More than 100 event runs; narrow the record.")
            events.append([kind,index,index,ms,ms])
    def rms(ms):
        with localcontext() as ctx:
            ctx.prec=32
            root=(Decimal(ms.numerator)/Decimal(ms.denominator)).sqrt()
        return str(root) if Fraction(root)**2==ms else "approximately "+format(root,".12g")
    lines=["Selected project voltage waveform: "+path,
        f"Window count: {sum(counts.values())}; {n} samples each, {p} whole periods at {f} Hz.",
        f"Nominal RMS: {_display_fraction(nominal)} V; lower ratio {_display_fraction(lower)}; upper ratio {_display_fraction(upper)}.",
        f"Sag windows: {counts['SAG']}; swell windows: {counts['SWELL']}; in-band windows: {counts['IN-BAND']}.",
        "Grouped adjacent windows (sample-window times, not independently measured start/end events):"]
    duration=n*interval
    for kind,start,end,lo,hi in events:
        lines.append(f"{kind} windows {start}–{end}: start {_display_fraction(first+(start-1)*duration)} s; end {_display_fraction(first+end*duration)} s; duration {_display_fraction((end-start+1)*duration)} s; minimum RMS {rms(lo)} V; maximum RMS {rms(hi)} V")
    if not events:lines.append("No out-of-band windows at the selected thresholds.")
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected waveform changed or analysis stopped; result discarded.")
    return "\n".join(lines+["Raw file SHA-256: "+digest,
        "Equal-weight sampled RMS includes DC. Strict below/above user thresholds; equality is in-band. Zero RMS is grouped as sag, not a separate interruption category.",
        "Non-overlapping windows aligned to first sample; events can be missed or smeared. End is an exclusive sample-grid boundary, not a measured physical transition. No standard compliance, protection action, or hardware measurement.",
        "Read-only local calculation; no model, network, writes or shell."])
