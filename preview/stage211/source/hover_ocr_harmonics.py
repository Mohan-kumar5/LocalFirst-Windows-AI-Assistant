"""Strict local harmonic report arithmetic; server-bound historical OCR provenance, not measurement."""
import hashlib,json,math,re
from localfirst_policy import PolicyError

def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise PolicyError("Duplicate harmonic report field")
        d[k]=v
    return d

def review_payload(arg):
    try:data=json.loads(arg,object_pairs_hook=_unique)
    except (ValueError,TypeError):raise PolicyError("Invalid reviewed harmonic report JSON")
    if type(data) is not dict or set(data)!={"source","receipt","scope"}:
        raise PolicyError("Exact server-issued OCR receipt and reviewed text required")
    raw=data["source"]
    if type(raw) is not str or not 1<=len(raw)<=1024 or any(type(data[k]) is not str or not re.fullmatch(r"[a-f0-9]{32}",data[k]) for k in ("receipt","scope")):
        raise PolicyError("Invalid bounded reviewed text or receipt")
    return data

def calculate_reviewed_harmonics(raw,receipt):
    original,frame=receipt["original_sha256"],receipt["frame_sha256"]
    if re.search(r'[\x00-\x08\x0b-\x1f\x7f]',raw.replace('\r\n','\n')):
        raise PolicyError("Unexpected control characters")
    lines=[x.strip(' \t\r') for x in raw.split('\n') if x.strip(' \t\r')]
    if len(lines)!=4 or not re.fullmatch(r'ORDER[ \t]+BEFORE[ \t]+RMS[ \t]+A[ \t]+AFTER[ \t]+RMS[ \t]+A',lines[0]):
        raise PolicyError("Require exact RMS A header and orders 1, 5, 7")
    rows=[]
    for order,line in zip((1,5,7),lines[1:]):
        m=re.fullmatch(rf'{order}[ \t]+([0-9]{{1,7}}(?:\.[0-9]{{1,6}})?)[ \t]+([0-9]{{1,7}}(?:\.[0-9]{{1,6}})?)',line)
        if not m:raise PolicyError("Missing, invalid or unexpected harmonic order/value")
        row=tuple(map(float,m.groups()))
        if any(v>1000000 or v<0 for v in row) or order==1 and min(row)<=0:
            raise PolicyError("RMS currents must be bounded; positive fundamentals required")
        rows.append(row)
    digest=hashlib.sha256(raw.encode('utf-8')).hexdigest()
    before,after=(100*math.hypot(rows[1][i],rows[2][i])/rows[0][i] for i in range(2))
    fmt=lambda v:format(v,'.8g')
    return '\n'.join([
        "Reviewed text matches server-observed OCR output hash." if digest==original else "USER-EDITED reviewed text; differs from server-observed OCR output hash.",
        "Server-observed encoded JPEG bytes SHA-256: "+frame,
        "Original OCR text SHA-256 (server computed): "+original,
        "Reviewed text SHA-256 (server computed): "+digest,
        "Conditional limited-order RMS current THD (A; orders 5 and 7 only):",
        f"Before: {fmt(before)} %; after: {fmt(after)} %.",
        f"Before minus after: {fmt(before-after)} percentage points.",
        f"Relative reduction versus before: {fmt(100*(before-after)/before)} %." if before else "Relative reduction undefined for zero baseline.",
        "Other orders excluded, not assumed zero. Receipt binds this historical OCR request, not desktop origin, hardware identity, measurement accuracy or standards compliance."
    ])
