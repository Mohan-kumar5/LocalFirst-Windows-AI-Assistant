"""Bounded offline signed energy integration from synchronized sampled V/I.

No assumption of calibrated sensors, true between-sample behavior or hardware
safety. The explicitly stated interpolation is on instantaneous sampled power.
"""
import csv,hashlib,io,json,re,time
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from localfirst_jobs import _unique,_decimal,_csv_path,MAX_CSV_ROWS,MAX_SECONDS
from localfirst_policy import PolicyError

def summarize_dc_energy(raw,workspace,should_continue=lambda:True):
    from hover_code_preview import _read_file,_text
    deadline=time.monotonic()+MAX_SECONDS
    def active():return time.monotonic()<deadline and should_continue()
    def check():
        if not active():raise PolicyError("DC energy calculation stopped; result discarded.")
    try:args=json.loads(raw,object_pairs_hook=_unique) if type(raw) is str and len(raw)<=1000 else None
    except (ValueError,RecursionError):raise PolicyError("Invalid DC energy JSON.") from None
    if type(args) is not dict or set(args) not in ({"file"},{"file","expected_sha256"}):
        raise PolicyError("Provide exact selected file and optional expected_sha256.")
    expected=args.get("expected_sha256")
    if "expected_sha256" in args and (type(expected) is not str or not re.fullmatch("[a-f0-9]{64}",expected)):
        raise PolicyError("Expected SHA-256 must be exact lowercase hex.")
    path=_csv_path(args["file"])
    original,chain=_read_file(workspace.root,path,active,document=True)
    digest=hashlib.sha256(original).hexdigest()
    if expected is not None and expected!=digest:raise PolicyError("Selected source SHA-256 mismatch.")
    previous=None;start=None;rows=0;net=Fraction(0);positive=Decimal(0);negative=Decimal(0);peak=None
    # Net trapezoids combine exact decimal input as rationals. Directional
    # areas with arbitrary crossing fractions use bounded high precision.
    with localcontext() as ctx:
        ctx.prec=64
        def dec(x):return Decimal(x.numerator)/Decimal(x.denominator)
        def show(x):
            value=dec(x) if isinstance(x,Fraction) else x
            if not value:return "0"
            # Avoid padded integer or signed zero; display 12 significant digits.
            rounded=Decimal(format(value,".12g")).normalize()
            return format(rounded,"f") if -6<=rounded.adjusted()<=11 else str(rounded)
        try:
            reader=csv.reader(io.StringIO(_text(original),newline=""),strict=True)
            if next(reader,None)!=["time_s","voltage_v","current_a"]:raise PolicyError("Exact time_s,voltage_v,current_a header required.")
            for row in reader:
                check()
                if rows>=MAX_CSV_ROWS or len(row)!=3:raise PolicyError("CSV row count or shape rejected.")
                t,v,i=map(lambda x:Fraction(_decimal(x)),row)
                if not 0<=t<=10**9 or abs(v)>10**9 or abs(i)>10**9:
                    raise PolicyError("Timestamp, voltage or current exceeds numerical bounds.")
                p=v*i;peak=abs(p) if peak is None else max(peak,abs(p))
                if previous is None:start=t
                else:
                    old_t,old_p=previous;dt=t-old_t
                    if dt<=0:raise PolicyError("Strictly increasing timestamps required; nonuniform intervals supported.")
                    area=dt*(old_p+p)/2
                    net+=area
                    if old_p>=0 and p>=0:positive+=dec(area)
                    elif old_p<=0 and p<=0:negative+=dec(-area)
                    else:
                        pos=max(old_p,p);neg=-min(old_p,p);denom=2*(pos+neg)
                        positive+=dec(dt*pos*pos/denom)
                        negative+=dec(dt*neg*neg/denom)
                previous=t,p;rows+=1
            if rows<2:raise PolicyError("Need at least two synchronized samples.")
        except (csv.Error,InvalidOperation,OverflowError):raise PolicyError("Malformed synchronized V/I CSV.") from None
        duration=previous[0]-start
        updated,new_chain=_read_file(workspace.root,path,active,document=True)
        if not active() or updated!=original or new_chain!=chain:raise PolicyError("Selected waveform changed or calculation stopped; result discarded.")
        return "\n".join([
            f"Selected synchronized V/I CSV: {path}",f"Rows: {rows}; sampled interval: {show(start)} s to {show(previous[0])} s; duration: {show(duration)} s.",
            "Instantaneous power p[i]=v[i]×i[i]. Trapezoidal integration assumes linear interpolation of sampled power, not of V and I separately. Strict, possibly nonuniform times; directional energy splits intervals at interpolated zero-power crossings.",
            f"Net signed energy: {show(net)} J ({show(net/3600)} Wh)",
            f"Positive-direction energy: {show(positive)} J",f"Negative-direction energy magnitude: {show(negative)} J",
            f"Time-weighted mean power: {show(net/duration)} W",f"Maximum absolute sampled power: {show(peak)} W",
            "Direction is according to the supplied current and voltage signs. These sampled estimates do not measure unsampled transients, establish sensor accuracy or authorize any control. Values displayed to 12 significant digits.",
            "Raw file SHA-256: "+digest,"Read-only local analysis; no model, network, writes, control or shell."])
