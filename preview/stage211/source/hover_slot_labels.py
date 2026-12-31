"""Non-secret workspace-local friendly labels, independent of credentials/routes.
Bounded atomic replace under an exclusive per-workspace lock; stale lock
refuses changes rather than guessing another process has exited.
"""
import os,stat,json,re,tempfile
from pathlib import Path
from localfirst_agents import PROVIDERS
from localfirst_policy import PolicyError,is_link,sensitive
from hover_file_identity import known_identity,same_path_handle,timestamp_tail
LIMITS={p[0]:p[2] for p in PROVIDERS}
MAX_BYTES=8192
LABEL=re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{0,23}")
def accepted_label(value):
    return type(value) is str and (value=="" or LABEL.fullmatch(value) is not None and value==value.strip() and not sensitive(value) and not re.search(r"(?i)password|secret|credential|token|api[- ]?key",value))
def stamp(st):
    if not known_identity(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>MAX_BYTES or getattr(st,"st_file_attributes",0)&0x400:raise PolicyError("Label record identity unavailable")
    return (st.st_dev,st.st_ino,stat.S_IFMT(st.st_mode),st.st_nlink,st.st_size,st.st_mtime_ns,*timestamp_tail(st))
def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise PolicyError("Duplicate label record field")
        out[k]=v
    return out
class SlotLabels:
    def __init__(self,root):
        self.root=Path(root).absolute();self.path=self.root/".hover-slot-labels.json";self.lock=self.root/".hover-slot-labels.lock"
        try:self.root_id=self._root()
        except (PolicyError,OSError):self.root_id=None
    def _root(self):
        st=self.root.lstat()
        if not stat.S_ISDIR(st.st_mode) or is_link(self.root) or not known_identity(st):raise PolicyError("Label workspace identity unavailable")
        return st.st_dev,st.st_ino
    def _check(self):
        if self.root_id is None or self._root()!=self.root_id:raise PolicyError("Label workspace changed")
    def _read(self):
        self._check()
        try:before=stamp(self.path.lstat())
        except FileNotFoundError:return {"schema":1,"revision":0,"labels":{}}
        if is_link(self.path):raise PolicyError("Linked label file denied")
        fd=os.open(self.path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)|getattr(os,"O_BINARY",0))
        try:
            opened=stamp(os.fstat(fd))
            if not same_path_handle(before,opened):raise PolicyError("Label file changed")
            data=os.read(fd,MAX_BYTES+1)
            if len(data)!=opened[4] or stamp(os.fstat(fd))!=opened or stamp(self.path.lstat())!=before:raise PolicyError("Label file changed")
        finally:os.close(fd)
        self._check()
        try:v=json.loads(data.decode("utf-8"),object_pairs_hook=unique)
        except (ValueError,UnicodeError,RecursionError):raise PolicyError("Invalid local label record") from None
        if type(v) is not dict or set(v)!={"schema","revision","labels"} or type(v["schema"]) is not int or v["schema"]!=1 or type(v["revision"]) is not int or not 0<=v["revision"]<2**31 or type(v["labels"]) is not dict:raise PolicyError("Invalid local label record")
        for key,label in v["labels"].items():
            provider,sep,slot=key.partition(":")
            if not sep or provider not in LIMITS or not slot.isascii() or not slot.isdigit() or slot not in [str(i) for i in range(1,LIMITS[provider]+1)] or not label or not accepted_label(label):raise PolicyError("Invalid local label record")
        return v
    def read(self):
        return self._read()
    def rename(self,provider,slot,label,revision):
        if type(provider) is not str or provider not in LIMITS or type(slot) is not int or not 1<=slot<=LIMITS[provider] or not accepted_label(label) or type(revision) is not int or not 0<=revision<2**31-1:raise PolicyError("Use a short non-secret friendly label or empty to reset.")
        self._check();fd=None;tmp=None;lock_id=None
        try:
            fd=os.open(self.lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_BINARY",0),0o600)
            lock_id=os.fstat(fd);current=self._read();baseline={**current,"labels":dict(current["labels"])}
            if current["revision"]!=revision:raise PolicyError("Labels changed; reload before saving.")
            key=f"{provider}:{slot}"
            if label:current["labels"][key]=label
            else:current["labels"].pop(key,None)
            current["revision"]+=1
            data=json.dumps(current,sort_keys=True,separators=(",",":")).encode("utf-8")
            if len(data)>MAX_BYTES:raise PolicyError("Label record exceeds limit")
            t,tmp=tempfile.mkstemp(prefix=".hover-labels-",dir=self.root)
            with os.fdopen(t,"wb") as out:out.write(data);out.flush();os.fsync(out.fileno())
            self._check()
            if self.lock.lstat().st_ino!=lock_id.st_ino or self.lock.lstat().st_dev!=lock_id.st_dev or is_link(self.lock):raise PolicyError("Label lock changed")
            # Re-read the same revision under the lock before atomic replace.
            if self._read()!=baseline:raise PolicyError("Labels changed; reload before saving.")
            os.replace(tmp,self.path);tmp=None
            if self._read()!=current:raise PolicyError("Label save readback unconfirmed")
            return current
        except FileExistsError:raise PolicyError("Another label edit is active or previous cleanup unconfirmed.") from None
        finally:
            if tmp is not None:
                try:os.unlink(tmp)
                except OSError:pass
            if fd is not None:
                os.close(fd)
                try:
                    st=self.lock.lstat()
                    if lock_id is not None and (st.st_dev,st.st_ino)==(lock_id.st_dev,lock_id.st_ino) and not is_link(self.lock):self.lock.unlink()
                except OSError:pass
