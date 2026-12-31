"""Optional strictly gated POSIX PDF stored-text preview; no installation."""
import importlib.metadata
import json,os,re,stat,subprocess,sys
from pathlib import Path
from localfirst_policy import PolicyError,safe_path,sensitive

REVIEWED_VERSION="6.21.4"
MAX_FILE=2_000_000
MAX_RESPONSE=750_000
TIMEOUT=6

def pdf_available():
    if os.name!="posix":return False
    try:
        import resource
        return (hasattr(resource,"RLIMIT_AS") and hasattr(resource,"RLIMIT_CPU") and
                importlib.metadata.version("pypdf")==REVIEWED_VERSION)
    except (ImportError,importlib.metadata.PackageNotFoundError):return False

def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise PolicyError("Duplicate PDF request field")
        out[k]=v
    return out

def read_pdf(root,rel):
    if type(rel) is not str or not rel.lower().endswith(".pdf") or sensitive(rel):
        raise PolicyError("Choose a project-relative .pdf file")
    p=safe_path(root,rel)
    if re.search(r"(?i)(secret|credential|password|token|api[_-]?key)",p.name):
        raise PolicyError("Sensitive filename denied")
    info=p.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=MAX_FILE:
        raise PolicyError("PDF file or size refused")
    with p.open("rb") as f:
        opened=os.fstat(f.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1 or
                (opened.st_dev,opened.st_ino)!=(info.st_dev,info.st_ino) or safe_path(root,rel)!=p):
            raise PolicyError("PDF file changed")
        raw=f.read(MAX_FILE+1);after=os.fstat(f.fileno())
    if len(raw)!=opened.st_size or len(raw)>MAX_FILE or (after.st_size,after.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns):
        raise PolicyError("PDF file changed or exceeds limit")
    return raw

def preview_pdf(root,arg,*,should_continue=lambda:True):
    try:req=json.loads(arg,object_pairs_hook=unique)
    except (ValueError,RecursionError):raise PolicyError('Use /pdf {"file":"report.pdf"}') from None
    if type(req) is not dict or set(req)!={"file"}:raise PolicyError('Use /pdf {"file":"report.pdf"}')
    if not should_continue():raise PolicyError("PDF preview stopped")
    if not pdf_available():
        raise PolicyError("PDF preview unavailable: reviewed parser and POSIX resource limits required. Windows support is pending.")
    raw=read_pdf(root,req["file"])
    if not should_continue():raise PolicyError("PDF preview stopped")
    worker=Path(__file__).with_name("localfirst_pdf_worker.py")
    # Fixed trusted bundled worker. Pass only the selected bytes, not filenames,
    # API keys or arbitrary environment. Isolated Python, no bytecode writes.
    try:
        completed=subprocess.run([sys.executable,"-I","-B",str(worker)],input=raw,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=TIMEOUT,
            env={"LANG":"C.UTF-8"},check=False)
    except (OSError,subprocess.TimeoutExpired):
        raise PolicyError("PDF parser unavailable or timed out; no result") from None
    if not should_continue():raise PolicyError("PDF preview stopped; results discarded")
    if completed.returncode or len(completed.stdout)>MAX_RESPONSE:
        raise PolicyError("PDF parser refused or exceeded limit")
    try:result=json.loads(completed.stdout,object_pairs_hook=unique)
    except (ValueError,RecursionError,UnicodeError):raise PolicyError("Invalid PDF parser result") from None
    if (type(result) is not dict or set(result)!={"ok","pages","text"} or result["ok"] is not True or
        type(result["pages"]) is not int or not 1<=result["pages"]<=32 or type(result["text"]) is not list or
        len(result["text"])!=min(result["pages"],5) or any(type(t) is not str or len(t)>12000 for t in result["text"])):
        raise PolicyError("Unsupported, active, encrypted or invalid PDF; no preview")
    out=[]
    for i,t in enumerate(result["text"],1):
        if sensitive(t):raise PolicyError("Potential sensitive PDF content denied")
        t=t[:1000]+(" [truncated]" if len(t)>1000 else "")
        out.append(f"Page {i}: "+(t or "(No extractable text; OCR not supported)"))
    final=f"Stored PDF text preview (not rendered visibility or OCR). First {len(out)} of {result['pages']} pages.\n"+"\n".join(out)
    if sensitive(final):raise PolicyError("Potential sensitive PDF content denied")
    return final
