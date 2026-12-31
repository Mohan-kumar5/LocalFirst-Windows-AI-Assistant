"""Offline sliding Haar detail candidates from a bounded, selected current CSV.

Adjacent pairs overlap. This is a descriptive finite-record monitor, not a
calibrated protection threshold, fault classifier or hardware trip controller.
"""
import csv,hashlib,io,json,math,re,time,statistics
from fractions import Fraction
from decimal import InvalidOperation
from localfirst_jobs import _unique,_decimal,_csv_path,_display_fraction,MAX_CSV_ROWS,MAX_SECONDS
from localfirst_policy import PolicyError

def summarize_haar_transients(raw,workspace,should_continue=lambda:True):
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    def check():
        if not active():raise PolicyError("Haar analysis stopped; result discarded.")
    try:arg=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid Haar analysis JSON.") from None
    keys={"file","baseline_samples","sigma_multiplier","minimum_detail_a"}
    if type(arg) is not dict or set(arg) not in (keys,keys|{"expected_sha256"}):raise PolicyError("Provide exact file, baseline_samples, sigma_multiplier, minimum_detail_a; optional expected_sha256.")
    b=arg["baseline_samples"];k=arg["sigma_multiplier"];minimum=arg["minimum_detail_a"]
    if type(b) is not int or not 8<=b<=1024:raise PolicyError("Baseline must contain 8–1024 samples.")
    if type(k) not in (int,float) or not 1<=k<=20 or type(minimum) not in (int,float) or not 0<minimum<=10**9:
        raise PolicyError("Specify finite sigma multiplier 1–20 and positive bounded minimum detail in amperes.")
    expected=arg.get("expected_sha256")
    if "expected_sha256" in arg and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):raise PolicyError("Expected SHA-256 must be exact lowercase hex.")
    path=_csv_path(arg["file"]);raw_file,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(raw_file).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected source SHA-256 mismatch.")
    times=[];values=[];interval=None
    try:
        rows=csv.reader(io.StringIO(_text(raw_file),newline=""),strict=True)
        if next(rows,None)!=["time_s","current_a"]:raise PolicyError("Exact time_s,current_a header required.")
        for row in rows:
            check()
            if len(values)>=MAX_CSV_ROWS or len(row)!=2:raise PolicyError("CSV row count or shape rejected.")
            t,x=map(lambda cell:Fraction(_decimal(cell)),row)
            if not 0<=t<=10**9 or abs(x)>10**9:raise PolicyError("Timestamp or current exceeds numerical bounds.")
            if times:
                dt=t-times[-1]
                if dt<=0 or (interval is not None and dt!=interval):raise PolicyError("Strict increasing uniformly spaced times required.")
                interval=dt
            times.append(t);values.append(float(x))
    except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed current CSV.") from None
    n=len(values)
    if n<b+2 or interval is None:raise PolicyError("Need baseline plus at least two later samples.")
    # Maximal-overlap level-one Haar coefficient, associated with pair's second
    # sample. No decimation or reconstruction; values remain in amperes.
    d=[(values[i]-values[i-1])/math.sqrt(2) for i in range(1,n)]
    baseline=d[:b-1];center=statistics.median(baseline);mad=statistics.median(abs(x-center) for x in baseline)
    robust_sigma=1.4826*mad;threshold=max(float(minimum),float(k)*robust_sigma)
    groups=[];first=last=None;peak=0.;count=0
    for i in range(b,n):
        check();dev=abs(d[i-1]-center)
        if dev>threshold:
            count+=1
            if first is None:first=i;peak=dev
            last=i;peak=max(peak,dev)
        elif first is not None:
            groups.append((first,last,peak));first=last=None
    if first is not None:groups.append((first,last,peak))
    again,current_chain=_read_file(workspace.root,path,active,document=True)
    if not active() or again!=raw_file or current_chain!=chain:raise PolicyError("Selected waveform changed or analysis stopped; result discarded.")
    fmt=lambda x:f"{x:.12g}"
    lines=[f"Selected current CSV: {path}",f"Rows: {n}; uniform interval: {_display_fraction(interval)} s; baseline: {b} samples (indices 0–{b-1}).",
           "Sliding level-one Haar detail d[i]=(x[i]-x[i-1])/sqrt(2), in A. Baseline median and MAD; threshold=max(explicit minimum, multiplier × 1.4826 × MAD).",
           f"Baseline median detail: {fmt(center)} A",f"Baseline robust sigma estimate: {fmt(robust_sigma)} A",f"Absolute deviation threshold: {fmt(threshold)} A",
           f"Crossing sample count: {count}",f"Candidate groups: {len(groups)}"]
    for a,z,p in groups[:100]:
        lines.append(f"Candidate samples {a}–{z} (zero-based second-sample indices), {_display_fraction(times[a])} s to {_display_fraction(times[z])} s; peak detail deviation {fmt(p)} A.")
    if len(groups)>100:lines.append(f"Displayed first 100 groups of {len(groups)}; all crossings counted.")
    lines.extend(["Each crossing is a sampled change candidate, not a fault diagnosis or trip recommendation. Baseline must represent quiet conditions; switching, normal load steps and noise can trigger candidates. No guaranteed detection latency, current sensing accuracy or physical protection verification.",
                  "Raw file SHA-256: "+digest,"Read-only local analysis; no model, network, writes, control or shell."])
    return "\n".join(lines)
