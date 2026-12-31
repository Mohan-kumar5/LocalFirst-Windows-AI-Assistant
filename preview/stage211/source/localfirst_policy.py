"""Small explicit policy layer. No arbitrary shell, network or filesystem tools."""
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import ast
import hashlib
import json
import math
import operator
import os
import re
import secrets
import stat
import threading
import time

class PolicyError(ValueError):
    pass

ALLOWED_EXT={'.txt','.md','.csv','.json','.py','.m','.v','.sv','.toml','.yaml','.yml'}
PRIVATE_NAMES={'private','secrets','credentials','passwords','logs','node_modules','__pycache__','weights','models','appdata'}
SECRET_PATTERN=re.compile(r'(?i)(?:-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|\b(?:api[_ -]?key|password|access[_ -]?token|secret)\s*[:=]\s*["\']?[A-Za-z0-9_./+\-=]{12,}|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}))')
PROJECT_RE=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$')
NOTE_RE=re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _-]{0,70}$')

def sensitive(text):
    return bool(SECRET_PATTERN.search(text))

def safe_segments(rel):
    if not isinstance(rel,str) or not rel or len(rel)>300 or '\x00' in rel or '\\' in rel or ':' in rel:
        raise PolicyError("Use a project-relative path with forward slashes")
    p=PurePosixPath(rel)
    pieces=rel.split('/')
    if p.is_absolute() or any(x in ('','.','..') for x in pieces):
        raise PolicyError("Path traversal or absolute path denied")
    for x in pieces:
        if x.startswith('.') or x.casefold() in PRIVATE_NAMES or x.rstrip(' .')!=x:
            raise PolicyError("Private, hidden, or special path denied")
        if re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)',x):
            raise PolicyError("Reserved device name denied")
    return pieces

def is_link(p):
    try:
        s=p.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))

def safe_path(root,rel,*,require_exists=True):
    root=Path(root)
    if not root.is_dir() or is_link(root):
        raise PolicyError("Workspace unavailable or linked")
    root=root.resolve(strict=True)
    p=root
    for part in safe_segments(rel):
        p=p/part
        if is_link(p):
            raise PolicyError("Links and reparse points denied")
    final=p.resolve(strict=require_exists)
    try: final.relative_to(root)
    except ValueError: raise PolicyError("Outside project")
    return final

def validate_file(root,rel):
    p=safe_path(root,rel)
    if not p.is_file() or p.suffix.casefold() not in ALLOWED_EXT:
        raise PolicyError("Unsupported file type")
    if re.search(r'(?i)(secret|credential|password|token|api[_-]?key)',p.name):
        raise PolicyError("Sensitive filename denied")
    return p

def read_text(root,rel,max_bytes=128_000):
    p=validate_file(root,rel)
    if p.stat().st_size>max_bytes: raise PolicyError("File exceeds reading limit")
    with p.open('rb') as f: raw=f.read(max_bytes+1)
    if len(raw)>max_bytes: raise PolicyError("File exceeds reading limit")
    try: text=raw.decode('utf-8-sig')
    except UnicodeError: raise PolicyError("UTF-8 text files only")
    if '\x00' in text or sensitive(text): raise PolicyError("Potential sensitive or binary content denied")
    return text

def project_name(name):
    if not isinstance(name,str) or not PROJECT_RE.fullmatch(name): raise PolicyError("Invalid project name")
    safe_segments(name)
    return name

def note_filename(title):
    if not isinstance(title,str) or not NOTE_RE.fullmatch(title): raise PolicyError("Use a short plain note title")
    name=title.strip().replace(' ','-')+'.md'
    safe_segments(name)
    return name

def note_bytes(body):
    if not isinstance(body,str) or not body.strip() or len(body)>8000 or '\x00' in body or sensitive(body):
        raise PolicyError("Note is empty, too long or appears sensitive")
    try:return (body.rstrip()+'\n').encode('utf-8')
    except UnicodeError:raise PolicyError("Note must contain valid UTF-8 text")

def write_new_note(root,title,body):
    expected=note_bytes(body)
    parent=safe_path(root,'notes')
    if not parent.is_dir(): raise PolicyError("Notes folder unavailable")
    rel='notes/'+note_filename(title)
    dest=safe_path(root,rel,require_exists=False)
    # Exclusive create, with exact bytes and no newline conversion on Windows.
    with dest.open('xb') as f:
        if f.write(expected)!=len(expected):raise OSError("Incomplete write")
    return rel

def verify_new_note(root,title,body):
    """Read only the exact approved note, returning no unexpected file contents."""
    expected=note_bytes(body)
    rel='notes/'+note_filename(title)
    path=safe_path(root,rel)
    if not path.is_file():raise PolicyError("Note readback unavailable")
    # Bounded read, not a general-purpose file retrieval tool.
    with path.open('rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise PolicyError("Note readback unavailable")
        actual=f.read(len(expected)+1)
    if actual!=expected:raise PolicyError("Note readback differs")
    return {'status':'verified','path':rel,'bytes':len(expected),'sha256':hashlib.sha256(expected).hexdigest()}

_OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
      ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,ast.Pow:operator.pow}
def calculate(expr):
    if not isinstance(expr,str) or len(expr)>180: raise PolicyError("Expression too long")
    try: tree=ast.parse(expr,mode='eval')
    except (ValueError,SyntaxError): raise PolicyError("Invalid arithmetic expression")
    if sum(1 for _ in ast.walk(tree))>60: raise PolicyError("Expression too complex")
    def bounded(v):
        if type(v) not in (int,float) or (isinstance(v,int) and v.bit_length()>256) or (isinstance(v,float) and not math.isfinite(v)):
            raise PolicyError("Number outside calculation bounds")
        return v
    def visit(n):
        if isinstance(n,ast.Constant): return bounded(n.value)
        if isinstance(n,ast.UnaryOp) and type(n.op) in (ast.UAdd,ast.USub):
            return bounded(visit(n.operand)*(1 if type(n.op)==ast.UAdd else -1))
        if isinstance(n,ast.BinOp) and type(n.op) in _OPS:
            a,b=visit(n.left),visit(n.right)
            if isinstance(n.op,ast.Pow) and (abs(b)>32 or abs(a)>10**10):
                raise PolicyError("Exponent limit")
            try: return bounded(_OPS[type(n.op)](a,b))
            except (ZeroDivisionError,OverflowError): raise PolicyError("Arithmetic error")
        raise PolicyError("Only bounded arithmetic is allowed; no function calls")
    return visit(tree.body)

@dataclass(frozen=True)
class Proposal:
    id: str
    project: str
    action: str
    payload: dict
    expires: float
    digest: str

class ApprovalStore:
    def __init__(self,ttl=180):
        self.ttl=ttl
        self._pending={}
        self.lock=threading.RLock()
        self.stopped=False
    def propose(self,project,action,payload):
        with self.lock:
            if self.stopped: raise PolicyError("Emergency stop active")
            if action not in {'new_note','open_app'}: raise PolicyError("Unsupported action")
            self._pending={k:v for k,v in self._pending.items() if v.expires>time.monotonic()}
            if len(self._pending)>=16: raise PolicyError("Too many pending actions")
            canonical=json.dumps({'project':project,'action':action,'payload':payload},sort_keys=True,ensure_ascii=False)
            prop=Proposal(secrets.token_urlsafe(24),project,action,json.loads(json.dumps(payload)),time.monotonic()+self.ttl,hashlib.sha256(canonical.encode()).hexdigest())
            self._pending[prop.id]=prop
            return prop
    def take(self,ident,project,approve,digest):
        with self.lock:
            if self.stopped: raise PolicyError("Emergency stop active")
            p=self._pending.get(ident)
            if not p or p.expires<=time.monotonic(): raise PolicyError("Unknown or expired approval")
            if p.project!=project or not secrets.compare_digest(p.digest,str(digest)):
                raise PolicyError("Approval does not match exact action/project")
            del self._pending[ident]
            return p if approve else None
    def pending_metadata(self,ident,project):
        """Internal existing proposal metadata, not authorization or a token."""
        with self.lock:
            p=self._pending.get(ident)
            if p is None or p.project!=project or p.expires<=time.monotonic():return None
            return (p.id,p.action,p.expires)
    def revoke_actions(self, actions):
        """Invalidate pending approvals only for the disabled capability."""
        with self.lock:
            self._pending={k:v for k,v in self._pending.items() if v.action not in actions}
    def stop(self):
        with self.lock: self.stopped=True;self._pending.clear()
    def resume(self):
        with self.lock: self.stopped=False

