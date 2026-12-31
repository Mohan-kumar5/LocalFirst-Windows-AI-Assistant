"""Explicit read-only verification jobs. No model-selected actions, shell or network."""
import csv
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
import hashlib
import io
import json
import math
import re
import time

from localfirst_policy import PolicyError, calculate, safe_segments, sensitive

MAX_STEPS = 8
MAX_SECONDS = 5.0
MAX_CSV_ROWS = 2000
MAX_CSV_COLUMNS = 64

def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise PolicyError("Duplicate JSON field in verification plan")
        out[k] = v
    return out

def _string(value, limit):
    if type(value) is not str or not value.strip() or len(value) > limit or sensitive(value):
        raise PolicyError("Invalid verification text")
    return value

def _numeric(value):
    if type(value) is int:
        if value.bit_length() <= 256:
            return value
    elif type(value) is float and math.isfinite(value):
        return value
    raise PolicyError("Expected a finite bounded number")

def _decimal(value):
    """Bounded base-10 numbers, no formulas or expressions."""
    text=str(value).strip()
    if len(text)>80 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?",text):
        raise PolicyError("CSV metrics require plain finite decimal numbers")
    try:
        number=Decimal(text)
    except InvalidOperation as exc:
        raise PolicyError("Invalid decimal number") from exc
    if not number.is_finite() or len(number.as_tuple().digits)>32 or not -100<=number.as_tuple().exponent<=100 or (number and not -100<=number.adjusted()<=100):
        raise PolicyError("CSV decimal exceeds bounds")
    return number

def _csv_expected(value):
    if type(value) is Decimal:return _decimal(value)
    return _decimal(_numeric(value))

def _csv_path(value):
    value=_string(value,300);safe_segments(value)
    if not value.lower().endswith(".csv"):
        raise PolicyError("CSV checks require a project CSV file")
    return value

def _csv_value(body,step,available):
    """Strict rectangular comma-separated UTF-8 table. No formula execution."""
    if type(body) is not str or len(body.encode("utf-8"))>128000:
        raise PolicyError("CSV exceeds reading limit")
    reader=csv.reader(io.StringIO(body,newline=""),strict=True)
    header=next(reader,None)
    if not header or len(header)>MAX_CSV_COLUMNS or len(set(header))!=len(header) or any(not c.strip() or len(c)>100 or c!=c.strip() for c in header):
        raise PolicyError("CSV needs unique, nonempty column names")
    metric=step["check"] in ("csv_metric","csv_compare")
    paired=step["check"]=="csv_compare"
    if metric:
        columns=[step["actual_column"],step["reference_column"]] if paired else [step["column"]]
        if any(c not in header for c in columns):raise PolicyError("CSV column unavailable")
        indices=[header.index(c) for c in columns]
    values=[];count=0
    for row in reader:
        if not available():raise PolicyError("Verification stopped")
        count+=1
        if count>MAX_CSV_ROWS or len(row)!=len(header):
            raise PolicyError("CSV row count or shape rejected")
        if metric:
            nums=[Fraction(_decimal(row[i])) for i in indices]
            values.append(nums[0]-nums[1] if paired else nums[0])
    if not metric:return count
    if not values:raise PolicyError("CSV metric needs at least one row")
    # Rational arithmetic preserves exact sums, differences and tolerance
    # comparisons, even for recurring means and large/small decimals together.
    reducer=step["metric"]
    if reducer=="sum":return sum(values)
    if reducer in ("mean","mean_signed_error"):return sum(values)/count
    if reducer=="min":return min(values)
    if reducer=="max":return max(values)
    if reducer=="mean_abs_error":return sum(map(abs,values))/count
    if reducer=="max_abs_error":return max(map(abs,values))
    raise PolicyError("Unsupported CSV metric")

def _display_fraction(value):
    with localcontext() as ctx:
        ctx.prec=32
        displayed=Decimal(value.numerator)/Decimal(value.denominator)
    return ("" if Fraction(displayed)==value else "approximately ")+str(displayed)

def summarize_csv(raw,workspace,should_continue=lambda:True):
    """One exact selected numeric column, no model, formulas or inferred units."""
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    if type(raw) is not str or len(raw)>1000:raise PolicyError("CSV summary requires explicit JSON file and column.")
    try:arg=json.loads(raw,object_pairs_hook=_unique)
    except (ValueError,RecursionError):raise PolicyError("Invalid CSV summary JSON") from None
    if type(arg) is not dict or set(arg)!={"file","column"}:raise PolicyError("CSV summary accepts only file and column.")
    path=_csv_path(arg["file"]);column=_string(arg["column"],100)
    # Reuse exact descriptor-identity document read, capped at 64 KiB.
    original,chain=_read_file(workspace.root,path,active,document=True)
    body=_text(original)
    try:
        reader=csv.reader(io.StringIO(body,newline=""),strict=True)
        header=next(reader,None)
        if not header or len(header)>MAX_CSV_COLUMNS or len(set(header))!=len(header) or any(not c.strip() or len(c)>100 or c!=c.strip() for c in header):
            raise PolicyError("CSV needs unique, nonempty column names")
        if column not in header:raise PolicyError("CSV column unavailable")
        idx=header.index(column);values=[]
        for row in reader:
            if not active():raise PolicyError("CSV summary stopped; no result returned")
            if len(values)>=MAX_CSV_ROWS or len(row)!=len(header):raise PolicyError("CSV row count or shape rejected")
            values.append(Fraction(_decimal(row[idx])))
        if not values:raise PolicyError("CSV column needs at least one numeric sample")
    except (csv.Error,UnicodeError,InvalidOperation,OverflowError):raise PolicyError("Malformed CSV data") from None
    count=len(values);mean=sum(values)/count;mean_square=sum(x*x for x in values)/count
    ordered=sorted(values);median=(ordered[(count-1)//2]+ordered[count//2])/2
    with localcontext() as ctx:
        ctx.prec=32
        rms=(Decimal(mean_square.numerator)/Decimal(mean_square.denominator)).sqrt()
    shown_rms=("" if Fraction(rms)**2==mean_square else "approximately ")+str(rms)
    results=("Data rows: "+str(count),"Minimum: "+_display_fraction(ordered[0]),"Maximum: "+_display_fraction(ordered[-1]),
             "Mean: "+_display_fraction(mean),"Median: "+_display_fraction(median),"Peak-to-peak: "+_display_fraction(ordered[-1]-ordered[0]),
             "Maximum absolute sample: "+_display_fraction(max(map(abs,values))),"Sample RMS (includes DC): "+shown_rms)
    # Re-observe file path/identity and exact bytes after calculation, not
    # merely the decoded text fingerprint from the first snapshot.
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected CSV changed or summary stopped; result discarded.")
    return "\n".join([f"Selected project CSV: {path} · column: {column}",*results,
        "Raw file SHA-256: "+hashlib.sha256(original).hexdigest(),
        "Equal-weight discrete samples only; no sample-rate assumptions, physical measurement verification, inferred units, continuous-time RMS or THD.",
        "Read-only local calculation; no model, network, writes or shell."])

def summarize_waveform_power(raw,workspace,should_continue=lambda:True):
    """One synchronized, uniformly sampled voltage/current CSV in explicit SI units."""
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    try:arg=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid waveform power JSON") from None
    if type(arg) is not dict or set(arg) not in ({"file"},{"file","expected_sha256"}):raise PolicyError("Waveform power accepts explicit file and optional exact expected_sha256.")
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):raise PolicyError("Expected waveform SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);original,chain=_read_file(workspace.root,path,active,document=True)
    if expected is not None and hashlib.sha256(original).hexdigest()!=expected:raise PolicyError("Selected waveform CSV differs from expected source SHA-256; result refused.")
    body=_text(original);previous=None;interval=None;count=0;v2=i2=vi=Fraction(0)
    try:
        reader=csv.reader(io.StringIO(body,newline=""),strict=True)
        if next(reader,None)!=["time_s","voltage_v","current_a"]:raise PolicyError("Exact header time_s,voltage_v,current_a required (seconds, volts, amperes).")
        for row in reader:
            if not active():raise PolicyError("Waveform power stopped; result discarded.")
            if count>=MAX_CSV_ROWS or len(row)!=3:raise PolicyError("Waveform row count or shape rejected.")
            timestamp,v,i=map(lambda x:Fraction(_decimal(x)),row)
            if not 0<=timestamp<=10**9 or max(abs(v),abs(i))>10**9:raise PolicyError("Timestamp or sample exceeds explicit numerical bounds.")
            if previous is not None:
                delta=timestamp-previous
                if delta<=0 or (interval is not None and delta!=interval):raise PolicyError("Strictly increasing, exactly uniform sample timestamps required; no interpolation.")
                interval=delta
            previous=timestamp;count+=1;v2+=v*v;i2+=i*i;vi+=v*i
        if count<2:raise PolicyError("At least two synchronized numeric sample rows required.")
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed waveform CSV data.") from None
    vms,ims,p=v2/count,i2/count,vi/count
    s2=vms*ims
    if s2<=0:raise PolicyError("Zero apparent power: true PF is undefined; no PF result.")
    with localcontext() as ctx:
        ctx.prec=32
        dec=lambda x:Decimal(x.numerator)/Decimal(x.denominator)
        rv,ri,s=dec(vms).sqrt(),dec(ims).sqrt(),dec(s2).sqrt()
        pf=Decimal(1 if p>0 else -1) if p*p==s2 else dec(p)/s
        def root_label(value,squared):
            return ("" if Fraction(value)**2==squared else "approximately ")+str(value)
        shown_pf=("" if Fraction(pf)**2*s2==p*p and (pf>=0)==(p>=0) else "approximately ")+str(pf)
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected waveform CSV changed or calculation stopped; result discarded.")
    return "\n".join([
        "Selected synchronized project CSV: "+path,
        "Sample rows: "+str(count)+"; uniform interval: "+_display_fraction(interval)+" s.",
        "Sample voltage RMS: "+root_label(rv,vms)+" V.",
        "Sample current RMS: "+root_label(ri,ims)+" A.",
        "Mean instantaneous active power: "+_display_fraction(p)+" W.",
        "Sample apparent power: "+root_label(s,s2)+" VA.",
        "Signed true sample PF = P/S: "+shown_pf+".",
        "Raw file SHA-256: "+hashlib.sha256(original).hexdigest(),
        "Equal-weight synchronized discrete samples, including DC. Sign follows supplied voltage/current reference; no phase, displacement PF, RMS bandwidth, grid performance, physical measurement or standards-compliance claim.",
        "Read-only local calculation; no model, network, writes or shell."
    ])

def summarize_waveform_harmonics(raw,workspace,should_continue=lambda:True):
    """Explicit finite-record DFT projections, not a grid or compliance measurement."""
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    try:arg=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid waveform harmonic JSON") from None
    required={"file","fundamental_hz","orders"}
    if type(arg) is not dict or set(arg) not in (required,required|{"expected_sha256"}):
        raise PolicyError("Waveform harmonics requires explicit file, fundamental_hz (50 or 60), orders and optional expected_sha256.")
    f=arg["fundamental_hz"];orders=arg["orders"]
    if type(f) is not int or f not in (50,60):raise PolicyError("Choose 50 or 60 Hz explicitly.")
    if type(orders) is not list or not 1<=len(orders)<=49 or any(type(h) is not int or not 2<=h<=50 for h in orders) or len(set(orders))!=len(orders):
        raise PolicyError("Choose unique harmonic orders 2–50 explicitly.")
    orders=[1]+sorted(orders)
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):
        raise PolicyError("Expected waveform SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);original,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(original).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected waveform CSV differs from expected source SHA-256; result refused.")
    samples=[[],[]];previous=None;interval=None
    try:
        reader=csv.reader(io.StringIO(_text(original),newline=""),strict=True)
        if next(reader,None)!=["time_s","voltage_v","current_a"]:raise PolicyError("Exact header time_s,voltage_v,current_a required.")
        for row in reader:
            if not active():raise PolicyError("Waveform harmonics stopped; result discarded.")
            if len(samples[0])>=MAX_CSV_ROWS or len(row)!=3:raise PolicyError("Waveform row count or shape rejected.")
            timestamp,v,i=map(lambda x:Fraction(_decimal(x)),row)
            if not 0<=timestamp<=10**9 or max(abs(v),abs(i))>10**9:raise PolicyError("Timestamp or sample exceeds numerical bounds.")
            if previous is not None:
                dt=timestamp-previous
                if dt<=0 or (interval is not None and dt!=interval):raise PolicyError("Strictly increasing exactly uniform sample timestamps required.")
                interval=dt
            previous=timestamp;samples[0].append(float(v));samples[1].append(float(i))
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed waveform CSV data.") from None
    count=len(samples[0])
    if count<32 or interval is None:raise PolicyError("At least 32 synchronized samples required.")
    periods=count*interval*f
    if periods.denominator!=1 or periods<1:raise PolicyError("Record length N × sample interval must span whole fundamental periods; no interpolation or leakage correction.")
    if 1/interval<4*f*orders[-1]:raise PolicyError("Sample rate must be at least four times the highest selected harmonic frequency.")
    periods=int(periods)
    results=[]
    for values in samples:
        magnitudes=[]
        for h in orders:
            if not active():raise PolicyError("Waveform harmonics stopped; result discarded.")
            # Exact integer DFT bin grid; reduce angle modulo N to limit error.
            k=h*periods
            angles=[math.tau*((k*n)%count)/count for n in range(count)]
            c=math.fsum(x*math.cos(a) for x,a in zip(values,angles))
            q=math.fsum(x*math.sin(a) for x,a in zip(values,angles))
            magnitudes.append(math.sqrt(2)*math.hypot(c,q)/count)
        peak=max(map(abs,values))
        if peak==0 or magnitudes[0]<=max(peak*1e-10,1e-100):
            raise PolicyError("Zero or numerically negligible fundamental on voltage or current; THD undefined.")
        pct=100*math.hypot(*magnitudes[1:])/magnitudes[0]
        results.append((magnitudes,pct))
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected waveform changed or calculation stopped; result discarded.")
    lines=["Selected synchronized project CSV: "+path,
           f"Sample rows: {count}; uniform interval: {_display_fraction(interval)} s; fundamental: {f} Hz; whole periods: {periods}.",
           "Finite-record harmonic RMS = sqrt(2) × |DFT bin| / N (positive non-DC/non-Nyquist bins).",
           "Limited-order THD = 100 × sqrt(sum(selected harmonic RMS²)) / fundamental RMS."]
    for quantity,unit,(magnitudes,pct) in zip(("Voltage","Current"),("V","A"),results):
        lines.extend(f"{quantity} order {h} RMS: {val:.12g} {unit}" for h,val in zip(orders,magnitudes))
        lines.append(f"{quantity} limited-order THD: {pct:.12g} %")
    lines.extend(["Raw file SHA-256: "+digest,
        "Approximate floating-point projections on the exact integer-period sampled record. Aliasing, interharmonics, noise, actual measurement bandwidth and frequency drift are not verified. Unlisted harmonics are unknown, not zero. No IEC/IEEE compliance or physical grid performance inferred.",
        "Read-only local calculation; no model, network, writes or shell."])
    return "\n".join(lines)

def _thd_snapshot(workspace,path,orders,active):
    expected={1,*orders}
    from hover_code_preview import _read_file,_text
    original,chain=_read_file(workspace.root,path,active,document=True)
    body=_text(original);values={}
    try:
        reader=csv.reader(io.StringIO(body,newline=""),strict=True)
        if next(reader,None)!=["order","current_rms_a"]:raise PolicyError("CSV header must be exactly order,current_rms_a (RMS amperes).")
        for row in reader:
            if not active():raise PolicyError("THD stopped; no result returned.")
            if len(row)!=2 or not re.fullmatch(r"[1-9]|[1-4][0-9]|50",row[0]):
                raise PolicyError("Each row needs one integer order 1–50 and one RMS current in amperes.")
            order=int(row[0]);value=Fraction(_decimal(row[1]))
            if order not in expected or order in values or value<0:raise PolicyError("Unexpected/duplicate order or negative RMS magnitude.")
            values[order]=value
        if set(values)!=expected or values[1]<=0:raise PolicyError("All explicitly selected orders and one positive fundamental are required.")
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed harmonic CSV data.") from None
    squared=10000*sum(values[x]**2 for x in orders)/(values[1]**2)
    with localcontext() as ctx:
        ctx.prec=32
        pct=(Decimal(squared.numerator)/Decimal(squared.denominator)).sqrt()
    exact=Fraction(pct)**2==squared
    return original,chain,values,squared,pct,exact

def summarize_current_thd(raw,workspace,should_continue=lambda:True):
    """Single or paired limited-order current distortion, from explicit RMS magnitudes."""
    from hover_code_preview import _read_file
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    if type(raw) is not str or len(raw)>1000:raise PolicyError("THD requires explicit JSON files and harmonic orders.")
    try:arg=json.loads(raw,object_pairs_hook=_unique)
    except (ValueError,RecursionError):raise PolicyError("Invalid THD JSON") from None
    if type(arg) is not dict or set(arg) not in ({"file","orders"},{"before_file","after_file","orders"}):
        raise PolicyError("CSV THD accepts file and orders, or distinct before_file, after_file and orders.")
    paired="before_file" in arg
    paths=[_csv_path(arg[k]) for k in (("before_file","after_file") if paired else ("file",))]
    if paired and paths[0].casefold()==paths[1].casefold():raise PolicyError("Select two distinct files for comparison.")
    orders=arg["orders"]
    if not isinstance(orders,list) or not 1<=len(orders)<=49 or any(type(x) is not int or not 2<=x<=50 for x in orders) or len(set(orders))!=len(orders):
        raise PolicyError("Choose unique harmonic orders 2–50 explicitly; the fundamental is mandatory in each file.")
    snapshots=[_thd_snapshot(workspace,path,orders,active) for path in paths]
    if paired and snapshots[0][1][-1][:2]==snapshots[1][1][-1][:2]:
        raise PolicyError("Before and after files must have distinct identities.")
    result=[]
    if paired:result.append("Before/after limited-order current THD comparison (same explicit harmonic orders)")
    for n,(path,(original,chain,values,squared,pct,exact)) in enumerate(zip(paths,snapshots)):
        prefix=("Before" if n==0 else "After")+" · " if paired else ""
        shown=("" if exact else "approximately ")+str(pct)
        result.extend([prefix+f"Selected project CSV: {path}", "Fundamental RMS current (order 1): "+_display_fraction(values[1])+" A"])
        result.extend(f"Order {x} RMS current: "+_display_fraction(values[x])+" A" for x in sorted(orders))
        result.extend(["Limited-order current THD = 100 × sqrt(sum(I_h² for explicitly listed h)) / I_1",
                       prefix+"Limited-order current THD: "+shown+" %",
                       prefix+"Raw file SHA-256: "+hashlib.sha256(original).hexdigest()])
    if paired:
        b,a=snapshots
        direction="decreased" if a[3]<b[3] else "increased" if a[3]>b[3] else "unchanged"
        # Direction is exact rational comparison of squared THD, not
        # rounded display. Difference/relative reduction may be irrational.
        with localcontext() as ctx:
            ctx.prec=32
            reduction=b[4]-a[4]
            if a[5] and b[5]:
                exact_change=Fraction(b[4])-Fraction(a[4])
                shown_change=_display_fraction(exact_change)
            else:
                shown_change="approximately "+str(reduction)
            result.extend(["Limited-order THD "+direction+" (exact squared-ratio comparison).",
                           "Before minus after: "+shown_change+" percentage points."])
            if b[3]==0:result.append("Relative reduction undefined: before THD is zero.")
            elif a[5] and b[5]:
                relative=100*(Fraction(b[4])-Fraction(a[4]))/Fraction(b[4])
                result.append("Relative reduction versus before: "+_display_fraction(relative)+" %.")
            else:
                relative=100*reduction/b[4]
                result.append("Relative reduction versus before: approximately "+str(relative)+" %.")
        if b[2][1]!=a[2][1]:result.append("Fundamental RMS currents differ; each THD is normalized to its own fundamental. Do not infer absolute harmonic-current reduction.")
        result.append("File observations are sequential, not simultaneous; comparison does not establish matched test conditions or causality.")
    result.extend(["Only listed RMS harmonic orders are included; unlisted orders are unknown, not zero. No DC component, waveform FFT, standards compliance or physical grid performance inferred.",
                   "Read-only local calculation; no model, network, writes or shell."])
    # Re-observe BOTH files after all calculations to prevent combining a
    # retained first result with a silently changed second source.
    for path,(original,chain,*_) in zip(paths,snapshots):
        again,current_chain=_read_file(workspace.root,path,active,document=True)
        if not active() or again!=original or current_chain!=chain:raise PolicyError("Selected harmonic CSV changed or summary stopped; result discarded.")
    return "\n".join(result)

def _json_path(value):
    value=_string(value,300);safe_segments(value)
    if not value.lower().endswith(".json"):
        raise PolicyError("JSON checks require a project JSON file")
    return value

def _pointer(value):
    # RFC 6901 string form; root is empty, no URI-fragment form.
    if type(value) is not str or len(value)>300 or sensitive(value) or '\x00' in value:
        raise PolicyError("Invalid JSON pointer")
    if not value:return []
    if not value.startswith("/") or re.search(r"~(?![01])",value):
        raise PolicyError("Use a JSON pointer such as /result/value")
    parts=value[1:].split("/")
    if len(parts)>16:raise PolicyError("JSON pointer too deep")
    return [part.replace("~1","/").replace("~0","~") for part in parts]

def _json_document(body):
    if type(body) is not str or len(body.encode("utf-8"))>128000:
        raise PolicyError("JSON exceeds reading limit")
    try:
        return json.loads(body,object_pairs_hook=_unique,parse_int=_decimal,parse_float=_decimal,
            parse_constant=lambda _: (_ for _ in ()).throw(PolicyError("Nonfinite JSON number")))
    except (ValueError,RecursionError) as exc:
        raise PolicyError("Invalid or unsupported JSON document") from exc

def _json_lookup(doc,pointer):
    value=doc
    for part in _pointer(pointer):
        if type(value) is dict and part in value:
            value=value[part]
        elif type(value) is list and re.fullmatch(r"0|[1-9][0-9]{0,5}",part) and int(part)<len(value):
            value=value[int(part)]
        else:raise PolicyError("JSON pointer unavailable")
    return value

def _json_expected(value):
    if value is None or type(value) is bool:return value
    if type(value) is str:
        if len(value)>400 or sensitive(value) or '\x00' in value:
            raise PolicyError("Invalid JSON scalar")
        return value
    if type(value) is Decimal:return _decimal(value)
    return _decimal(_numeric(value))

def _json_matches(value,expected):
    return type(value) is type(expected) and value==expected

def parse_plan(raw):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 4000:
        raise PolicyError("Verification plan must be JSON up to 4000 characters")
    try:
        steps = json.loads(raw, object_pairs_hook=_unique, parse_float=Decimal, parse_constant=lambda _: (_ for _ in ()).throw(PolicyError("Nonfinite JSON number")))
    except (ValueError, RecursionError, InvalidOperation) as exc:
        raise PolicyError("Use /verify followed by a JSON array of checks") from exc
    if type(steps) is not list or not 1 <= len(steps) <= MAX_STEPS:
        raise PolicyError("A verification plan needs 1–8 checks")
    for step in steps:
        if type(step) is not dict:
            raise PolicyError("Every check must be a JSON object")
        kind = step.get("check")
        # Preserve exact decimal expectations for file checks. Only calc
        # uses the existing numeric expression evaluator.
        if kind == "calc":
            for field in ("equals","abs_tol"):
                if type(step.get(field)) is Decimal:step[field]=float(step[field])
        if kind == "calc":
            if set(step) not in ({"check", "expression", "equals"}, {"check", "expression", "equals", "abs_tol"}):
                raise PolicyError("calc accepts expression, equals and optional abs_tol")
            _string(step["expression"], 180)
            _numeric(step["equals"])
            if "abs_tol" in step and _numeric(step["abs_tol"]) < 0:
                raise PolicyError("Tolerance cannot be negative")
        elif kind == "contains":
            if set(step) != {"check", "file", "text"}:
                raise PolicyError("contains accepts file and text")
            safe_segments(_string(step["file"], 300)); _string(step["text"], 400)
        elif kind == "text_sha256":
            if set(step) != {"check", "file", "equals"}:
                raise PolicyError("text_sha256 accepts file and equals")
            safe_segments(_string(step["file"], 300))
            if type(step["equals"]) is not str or not re.fullmatch(r"[0-9a-fA-F]{64}", step["equals"]):
                raise PolicyError("Expected a 64-character SHA-256")
        elif kind == "csv_rows":
            if set(step)!={"check","file","equals"}:
                raise PolicyError("csv_rows accepts file and equals")
            _csv_path(step["file"])
            if type(step["equals"]) is not int or not 0<=step["equals"]<=MAX_CSV_ROWS:
                raise PolicyError("Expected bounded integer row count")
        elif kind == "csv_metric":
            fields={"check","file","column","metric","equals"}
            if set(step) not in (fields,fields|{"abs_tol"}):
                raise PolicyError("csv_metric accepts file, column, metric, equals and optional abs_tol")
            _csv_path(step["file"]);_string(step["column"],100)
            if step["metric"] not in ("sum","mean","min","max"):
                raise PolicyError("Unsupported CSV metric")
            _csv_expected(step["equals"])
            if "abs_tol" in step and _csv_expected(step["abs_tol"])<0:
                raise PolicyError("Tolerance cannot be negative")
        elif kind=="csv_compare":
            fields={"check","file","actual_column","reference_column","metric","equals"}
            if set(step) not in (fields,fields|{"abs_tol"}):
                raise PolicyError("csv_compare accepts file, actual_column, reference_column, metric, equals and optional abs_tol")
            _csv_path(step["file"])
            for key in ("actual_column","reference_column"):_string(step[key],100)
            if step["actual_column"]==step["reference_column"]:
                raise PolicyError("Choose two distinct columns")
            if step["metric"] not in ("mean_abs_error","max_abs_error","mean_signed_error"):
                raise PolicyError("Unsupported paired CSV metric")
            expected=_csv_expected(step["equals"])
            if step["metric"]!="mean_signed_error" and expected<0:
                raise PolicyError("Absolute error cannot be negative")
            if "abs_tol" in step and _csv_expected(step["abs_tol"])<0:
                raise PolicyError("Tolerance cannot be negative")
        elif kind in ("json_scalar","json_count"):
            if set(step)!={"check","file","pointer","equals"}:
                raise PolicyError("JSON checks accept file, pointer and equals")
            _json_path(step["file"]);_pointer(step["pointer"])
            if kind=="json_scalar":_json_expected(step["equals"])
            elif type(step["equals"]) is not int or not 0<=step["equals"]<=128000:
                raise PolicyError("Expected bounded integer JSON count")
        else:
            raise PolicyError("Unsupported verification check: use calc, contains, text_sha256, csv_rows, csv_metric, csv_compare, json_scalar or json_count")
    return steps

def execute_plan(raw, workspace, should_continue=lambda: True, *, clock=time.monotonic):
    steps = parse_plan(raw)  # Validate entire plan before reading anything.
    start = clock()
    rows = []
    snapshots = {}
    documents = {}
    def available():
        return should_continue() and clock() - start <= MAX_SECONDS
    for i, step in enumerate(steps, 1):
        if not available():
            break
        kind = step["check"]
        try:
            if kind == "calc":
                actual = calculate(step["expression"])
                expected = step["equals"]
                if "abs_tol" in step:
                    passed = abs(actual - expected) <= step["abs_tol"]
                else:
                    passed = actual == expected
                detail = "calculated " + str(actual) + "; expected " + str(expected)
            else:
                path=step["file"]
                # Each requested path is read at most once per job; repeated
                # checks reference the same observed text, not later versions.
                if path not in snapshots:
                    try:snapshots[path]=workspace.read(path)
                    except (PolicyError,OSError):snapshots[path]=None
                body=snapshots[path]
                if type(body) is not str:raise PolicyError("File snapshot unavailable")
                if kind in ("json_scalar","json_count"):
                    if path not in documents:documents[path]=_json_document(body)
                    value=_json_lookup(documents[path],step["pointer"])
                    if kind=="json_scalar":
                        if type(value) in (list,dict):raise PolicyError("JSON scalar required")
                        passed=_json_matches(value,_json_expected(step["equals"]))
                        label="scalar matches" if passed else "scalar differs"
                    else:
                        if type(value) not in (list,dict):raise PolicyError("JSON container required")
                        actual=len(value);passed=actual==step["equals"]
                        label="container count "+str(actual)+"; expected "+str(step["equals"])
                    detail=path+": "+(step["pointer"] or "(root)")+" "+label
                    detail+="; decoded text SHA-256 "+hashlib.sha256(body.encode("utf-8")).hexdigest()
                elif kind in ("csv_rows","csv_metric","csv_compare"):
                    actual=_csv_value(body,step,available)
                    if kind=="csv_rows":
                        expected=step["equals"];passed=actual==expected
                        label="data rows"
                    else:
                        expected=_csv_expected(step["equals"])
                        passed=abs(actual-Fraction(expected))<=Fraction(_csv_expected(step.get("abs_tol",0)))
                        label=step["metric"]+" of "+(step["actual_column"]+" minus "+step["reference_column"] if kind=="csv_compare" else step["column"])
                        actual=_display_fraction(actual)
                    detail=step["file"]+": "+label+" "+str(actual)+"; expected "+str(expected)
                    if "abs_tol" in step:detail+=" (abs tol "+str(step["abs_tol"])+")"
                    detail+="; decoded text SHA-256 "+hashlib.sha256(body.encode("utf-8")).hexdigest()
                elif kind == "contains":
                    offset = body.find(step["text"])
                    passed = offset >= 0
                    detail = step["file"] + (f": found at line {body.count(chr(10), 0, offset) + 1}" if passed else ": text not found")
                    detail+="; decoded text SHA-256 "+hashlib.sha256(body.encode("utf-8")).hexdigest()
                else:
                    actual = hashlib.sha256(body.encode("utf-8")).hexdigest()
                    passed = actual == step["equals"].lower()
                    detail = step["file"] + ": decoded UTF-8 text SHA-256 " + actual
            if not available():
                break
            rows.append({"step": i, "check": kind, "passed": bool(passed), "detail": detail})
        except (PolicyError, OSError, OverflowError, ValueError, csv.Error, InvalidOperation):
            if not available():
                break
            rows.append({"step": i, "check": kind, "passed": False, "detail": "Check unavailable or rejected by local policy."})
    complete=len(rows)==len(steps) and available()
    passed=sum(r["passed"] for r in rows)
    lines=[("PASS" if complete and passed==len(steps) else "INCOMPLETE" if not complete else "FAIL")+f": {passed}/{len(steps)} checks passed."]
    lines += [f'{r["step"]}. {"PASS" if r["passed"] else "FAIL"} · {r["check"]} · {r["detail"]}' for r in rows]
    if not complete:
        lines.append("Stopped or time budget reached; remaining checks were not executed.")
    lines.append("Read-only local verification; no model, file writes, shell or network.")
    return {"ok": complete and passed==len(steps), "text":"\n".join(lines), "complete":complete, "passed":passed,"total":len(steps),"checks":rows}
