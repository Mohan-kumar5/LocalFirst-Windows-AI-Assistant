"""User-authorized, one-owned-process launcher for Hover's own text composer.

No capture, mic, input/control, external app, shell, remote route or auto-launch.
Windows-only, fixed interpreter/script/current loopback port. An active Popen
handle never establishes that the window is visible or its model is ready.
"""
from pathlib import Path
import hashlib
import hmac
import importlib.util
import io
import itertools
import json
import ntpath
import os
import queue
import re
import secrets
import select
import stat
import subprocess
import sys
import threading
import time

PORTS=(8765,18766,18768)
COMPOSER_SHA256='463c9d6fcc04d45b76d2e1d839b34883ac29b6cca545f89b2705dd6d3594c29d'
MODEL_DESTINATIONS=('http://127.0.0.1:11434','http://127.0.0.1:11435')
NONCE_TTL=28.0
READY_TTL=10.0
READY_LIMIT=128
READY_PREFIX=b"HOVER_NATIVE_READY_V1 "
READY_SUFFIX=b" mapped-viewable-nontrivial\n"
MAX_FILES=180
MAX_FILE=2_000_000
MAX_TOTAL=10_000_000
# Larger release checks are never an unrestricted increase of MAX_FILES.
# Only an independently supplied exact manifest pin selects this path.
MAX_RELEASE_FILES=512
MAX_RELEASE_MANIFEST=262_144
MAX_TOP_LEVEL_ENTRIES=MAX_RELEASE_FILES+16
RELEASE_MANIFEST_NAME="source-manifest.json"
RELEASE_RUNTIME_DIRS=frozenset({"workspaces","__pycache__"})
RELEASE_NAME=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
RELEASE_DIGEST=re.compile(r"[a-f0-9]{64}\Z")
RESERVED_WINDOWS=frozenset({"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]})

from hover_file_identity import known_identity,same_path_handle,timestamp_tail

class LaunchError(RuntimeError):pass

def _attr(info):
    return bool(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))

def _stamp(info,*,regular=True,single=False):
    if (_attr(info) or not known_identity(info) or
        (not stat.S_ISREG(info.st_mode) if regular else not stat.S_ISDIR(info.st_mode)) or
        (single and info.st_nlink!=1)):
        raise LaunchError('Unconfirmed, linked or non-regular own source path.')
    return (info.st_dev,info.st_ino,stat.S_IFMT(info.st_mode),info.st_nlink,
            info.st_size,info.st_mtime_ns)+timestamp_tail(info)

def _checked_read(path,limit):
    before=_stamp(path.lstat(),single=True)
    if not 0<=before[4]<=limit:raise LaunchError('Own source fingerprint exceeds limit.')
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_CLOEXEC',0)|getattr(os,'O_NONBLOCK',0)
    fd=os.open(path,flags)
    try:
        descriptor_before=_stamp(os.fstat(fd),single=True)
        if not same_path_handle(before,descriptor_before) or _stamp(path.lstat(),single=True)!=before:raise LaunchError('Own source identity changed.')
        data=bytearray()
        while True:
            block=os.read(fd,min(65536,limit+1-len(data)))
            if not block:break
            data.extend(block)
            if len(data)>limit:raise LaunchError('Own source fingerprint exceeds limit.')
        if (_stamp(os.fstat(fd),single=True)!=descriptor_before or _stamp(path.lstat(),single=True)!=before or len(data)!=before[4]):
            raise LaunchError('Own source changed while checking.')
        return before,bytes(data)
    finally:os.close(fd)

def _file(path):
    stamp,data=_checked_read(path,MAX_FILE)
    return stamp,hashlib.sha256(data).hexdigest()

def _top_entries(root):
    # Never traverse directories or build an unbounded listing.
    entries=list(itertools.islice(root.iterdir(),MAX_TOP_LEVEL_ENTRIES+1))
    if len(entries)>MAX_TOP_LEVEL_ENTRIES:raise LaunchError("Own source inventory exceeds limit.")
    return entries

def _release_manifest(root,manifest_sha256):
    """Only fixed adjacent reviewed release manifest; not a renderer path.

    The operator pin is external authorization over exact bytes, not a signature
    or a claim that self-reported source is trusted. No alternate lookup.
    """
    if (type(manifest_sha256) is not str or not RELEASE_DIGEST.fullmatch(manifest_sha256)
        or not root.is_absolute() or root.name!="source" or root.resolve(strict=True)!=root
        or root.parent.resolve(strict=True)!=root.parent):
        raise LaunchError("Exact reviewed release manifest pin unavailable.")
    parent=_stamp(root.parent.lstat(),regular=False)
    path=root.parent/RELEASE_MANIFEST_NAME
    stamp,data=_checked_read(path,MAX_RELEASE_MANIFEST)
    digest=hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(digest,manifest_sha256):raise LaunchError("Reviewed release manifest hash mismatch.")
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ValueError()
            out[k]=v
        return out
    try:
        manifest=json.loads(data.decode("utf-8"),object_pairs_hook=unique)
        if type(manifest) is not dict or not 1<=len(manifest)<=MAX_RELEASE_FILES:raise ValueError()
        if len({n.casefold() for n in manifest})!=len(manifest):raise ValueError()
        for name,expected in manifest.items():
            if (not RELEASE_NAME.fullmatch(name) or name.endswith(".") or
                name.split(".")[0].upper() in RESERVED_WINDOWS or
                name.casefold() in RELEASE_RUNTIME_DIRS or type(expected) is not str or
                not RELEASE_DIGEST.fullmatch(expected)):
                raise ValueError()
        if manifest.get("hover_native_composer.py")!=COMPOSER_SHA256:raise ValueError()
    except (UnicodeError,TypeError,ValueError,AttributeError,RecursionError):
        raise LaunchError("Reviewed release manifest schema refused.") from None
    if _stamp(root.parent.lstat(),regular=False)[:3]!=parent[:3]:
        raise LaunchError("Reviewed release directory changed.")
    return (parent[:3],stamp,digest),manifest

def _inventory(root,manifest_sha256=None):
    # Only this application's flat source, never traverse private, workspace,
    # model, account, provider or user directories. Legacy inventory cap stays
    # unchanged for an unmanifested checkout.
    directory=_stamp(root.lstat(),regular=False)
    release=None;manifest=None
    if manifest_sha256 is not None:release,manifest=_release_manifest(root,manifest_sha256)
    entries=_top_entries(root)
    paths=sorted((p for p in entries if p.suffix.casefold()=='.py'),key=lambda p:p.name)
    stdlib={name.casefold() for name in sys.stdlib_module_names}
    known={p.stem.casefold() for p in paths}
    def check_import_entries(items):
        for p in items:
            if (p.suffix.casefold() in {'.pyd','.so','.dll','.dylib','.pyc','.pth'} or
                (p.suffix.casefold()=='.py' and p.stem.casefold() in stdlib) or
                (p.name.casefold() in stdlib|known and p.suffix.casefold()!='.py')):
                raise LaunchError('Unexpected import-shadowing own project entry.')
    def verify_names(items):
        names={p.name for p in items}
        if len({p.name.casefold() for p in items})!=len(items):
            raise LaunchError("Ambiguous own source filenames.")
        if manifest is None:
            if not paths or len(paths)>MAX_FILES:raise LaunchError('Own source inventory exceeds limit.')
            return
        # Every manifest file required; only fixed runtime directories can
        # coexist, verified as ordinary directories without reading contents.
        if not set(manifest)<=names or names-set(manifest)-RELEASE_RUNTIME_DIRS:
            raise LaunchError("Reviewed release source inventory mismatch.")
        for p in items:
            if p.name in RELEASE_RUNTIME_DIRS:_stamp(p.lstat(),regular=False)
    check_import_entries(entries);verify_names(entries)
    if manifest is not None:
        paths=sorted((root/name for name in manifest),key=lambda p:p.name)
        if not any(p.suffix.casefold()=='.py' for p in paths):raise LaunchError("Reviewed Python source unavailable.")
    rows=[];total=0
    for p in paths:
        stamp,digest=_file(p);total+=stamp[4]
        if total>MAX_TOTAL:raise LaunchError('Own source fingerprint exceeds limit.')
        if manifest is not None and not hmac.compare_digest(digest,manifest[p.name]):
            raise LaunchError("Reviewed release source hash mismatch.")
        rows.append((p.name,stamp,digest))
    final_entries=_top_entries(root);check_import_entries(final_entries);verify_names(final_entries)
    if manifest is None:
        if {p.name for p in final_entries if p.suffix.casefold()=='.py'}!={r[0] for r in rows}:
            raise LaunchError('Own source list changed.')
    else:
        if _release_manifest(root,manifest_sha256)!=(release,manifest):
            raise LaunchError("Reviewed release manifest changed.")
        # Recheck every exact path stamp after the complete bounded read, not
        # just individually while reading. Do not inspect runtime directories.
        if any(_stamp((root/n).lstat(),single=True)!=st for n,st,_ in rows):
            raise LaunchError("Reviewed release source identity changed.")
    after=_stamp(root.lstat(),regular=False)
    if directory[:3]!=after[:3]:raise LaunchError('Own project directory changed.')
    if not any(name=='hover_native_composer.py' and digest==COMPOSER_SHA256 for name,_,digest in rows):
        raise LaunchError('Expected own composer source hash did not match.')
    return directory[:3],tuple(rows),release

def _tk_present():
    return importlib.util.find_spec('tkinter') is not None and importlib.util.find_spec('_tkinter') is not None

class ReadyPipe:
    """One bounded private inherited stdout frame, never a public HTTP token.

    The single daemon reader cannot block HTTP or Tk; exact frame + EOF required.
    Timeout invalidates the result. One outstanding reader at most per server,
    even if a damaged pipe never closes. Never close a reader from another thread.
    """
    def __init__(self,stream,token,clock):
        self.stream=stream;self.expected=READY_PREFIX+token.encode("ascii")+READY_SUFFIX
        self.clock=clock;self.deadline=clock()+READY_TTL
        self.cancelled=threading.Event();self.done=threading.Event()
        self.results=queue.Queue(maxsize=1)
        self.thread=threading.Thread(target=self._read,name="hover-composer-ready",daemon=True)
        self.thread.start()
    def _blocks(self):
        # BytesIO is only the deliberately injected test fixture. A real pipe
        # uses fd-level readiness, never a blocking buffered read.
        if isinstance(self.stream,io.BytesIO):
            return self.stream.read
        fd=self.stream.fileno()
        if sys.platform=="win32":
            import ctypes
            from ctypes import wintypes
            import msvcrt
            peek=ctypes.WinDLL("kernel32",use_last_error=True).PeekNamedPipe
            peek.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,
                           ctypes.c_void_p,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
            peek.restype=wintypes.BOOL
            handle=msvcrt.get_osfhandle(fd)
            def read(limit):
                available=wintypes.DWORD()
                if not peek(handle,None,0,None,ctypes.byref(available),None):
                    code=ctypes.get_last_error()
                    if code in (109,232):return b"" # broken / closing pipe
                    raise OSError(code,"Own readiness pipe unavailable")
                if available.value:return os.read(fd,min(limit,available.value))
                self.cancelled.wait(.025);return None
        else:
            def read(limit):
                readable,_,_=select.select([fd],[],[],.025)
                return os.read(fd,limit) if readable else None
        return read

    def _read(self):
        data=bytearray();valid=False
        try:
            read=self._blocks()
            while len(data)<=READY_LIMIT and self.clock()<self.deadline:
                if self.cancelled.is_set():break
                block=read(READY_LIMIT+1-len(data))
                if block is None:continue
                if not isinstance(block,bytes):break
                if not block:
                    valid=bytes(data)==self.expected
                    break
                data.extend(block)
            if not self.cancelled.is_set():
                self.results.put_nowait((valid,self.clock()))
        except Exception:
            if not self.cancelled.is_set():self.results.put_nowait((False,self.clock()))
        finally:
            try:self.stream.close()
            except Exception:pass
            self.done.set()
    def invalidate(self):
        self.cancelled.set()
    def sample(self):
        if self.cancelled.is_set():return 'timed_out'
        try:valid,when=self.results.get_nowait()
        except queue.Empty:
            if self.clock()<self.deadline:return 'waiting'
            self.invalidate();return 'timed_out'
        self.invalidate()
        if when>=self.deadline:return 'timed_out'
        return 'self_reported' if valid else 'refused'

class NativeComposerLauncher:
    """One per LocalServer. Optional arguments inject only test fixtures."""
    def __init__(self,project,port,assistant,*,platform=None,executable=None,popen=None,
                 tk_present=None,clock=None,environ=None,allowed_ports=None,manifest_sha256=None):
        self.port=port;self.assistant=assistant
        self.platform=sys.platform if platform is None else platform
        self.allowed_ports=PORTS if allowed_ports is None else tuple(allowed_ports)
        self.project=Path(project);self.manifest_sha256=manifest_sha256;self.executable=Path(sys.executable if executable is None else executable)
        self.popen=subprocess.Popen if popen is None else popen
        self.tk_present=_tk_present if tk_present is None else tk_present
        self.clock=time.monotonic if clock is None else clock
        self.environ=os.environ if environ is None else environ
        self.lock=threading.RLock();self.owned=None;self.challenge=None;self.closed=False
        self.ready_pipe=None;self.ready_state="not_requested"
        self.previous_exit=False;self.stop_uncertain=False;self.launch_uncertain=False;self.base=None;self.exe_stamp=None
        # Startup checks do not launch a process, model or media session. Only
        # the eligible Windows server reads its own non-private source hashes.
        if self.platform=='win32' and self.port in self.allowed_ports:
            try:
                if (not self.project.is_absolute() or self.project.resolve(strict=True)!=self.project or
                    not self.executable.is_absolute() or self.executable.suffix.casefold()!='.exe' or
                    self.executable.resolve(strict=True)!=self.executable):
                    raise LaunchError('Fixed interpreter/project identity unavailable.')
                self.exe_stamp=_stamp(self.executable.lstat())
                self.base=_inventory(self.project,self.manifest_sha256)
            except (OSError,ValueError,RuntimeError):self.base=None;self.exe_stamp=None

    def _env(self):
        # Keep only Windows runtime/profile/temp paths required by Python/Tk.
        # No provider, proxy, LOCALFIRST, API key, model or PYTHONPATH variables.
        names=('SystemRoot','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOMEDRIVE','HOMEPATH')
        values={name:self.environ[name] for name in names if name in self.environ and isinstance(self.environ[name],str)}
        root=values.get('SystemRoot') or values.get('WINDIR')
        if not root:raise LaunchError('Windows runtime environment unavailable.')
        values['SystemRoot']=root
        values['PATH']=';'.join((str(self.executable.parent),ntpath.join(root,'System32'),root))
        return values

    def _invalidate_readiness(self):
        if self.ready_pipe is not None:self.ready_pipe.invalidate()
        self.ready_state="not_requested"

    def _poll(self):
        if self.owned is None:return False
        try:code=self.owned.poll()
        except Exception:
            self.stop_uncertain=True;self._invalidate_readiness()
            return None
        if code is None:return True
        self.owned=None;self.challenge=None;self.previous_exit=True;self.stop_uncertain=False;self._invalidate_readiness()
        return False

    def _readiness(self):
        if self.closed:return 'unavailable','Server is closing; native launch is unavailable.',None
        if self.ready_pipe is not None and not self.ready_pipe.done.is_set():
            return 'unconfirmed','Previous owned readiness pipe has not closed; no new launch in this state.',None
        if self.launch_uncertain:return 'unconfirmed','Earlier launch outcome unconfirmed; no retry in this server session.',None
        if self.platform!='win32':return 'unsupported','Native text composer is Windows-only. Browser chat remains available.',None
        if self.port not in self.allowed_ports:return 'unsupported','Native composer requires this server on port 8765, 18766 or 18768.',None
        if self.assistant.approvals.stopped:return 'stopped','Shared Stop is active. Resume before a new launch.',None
        if self.base is None or self.exe_stamp is None:return 'unavailable','Own composer source/interpreter was not verified at server start.',None
        try:
            if self.manifest_sha256 is not None and _release_manifest(self.project,self.manifest_sha256)[0]!=self.base[2]:
                return 'unavailable','Reviewed release manifest changed. Review and restart the chosen server.',None
            if not self.tk_present():return 'unavailable','Existing Python Tk modules are unavailable. No software was installed.',None
            if _stamp(self.executable.lstat())!=self.exe_stamp or _file(self.project/'hover_native_composer.py')[1]!=COMPOSER_SHA256:
                return 'unavailable','Own composer or interpreter changed. Review and restart the chosen server.',None
            self._env()
        except (OSError,ValueError,RuntimeError):return 'unavailable','Own composer prerequisites could not be verified.',None
        try:
            model=self.assistant.models.status()
            name,destination=model.get('local_model'),model.get('local_destination')
            if (model.get('local_available') is not True or model.get('local_configured') is not True or
                not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{1,140}',name) or
                'cloud' in name.casefold() or destination not in MODEL_DESTINATIONS):
                return 'ready','Own floating control can open; no confirmed offline text model. Text chat stays disabled until configured.',(None,None)
        except Exception:return 'ready','Own floating control can open; local model readiness unavailable. Text chat stays disabled.',(None,None)
        if self.previous_exit:
            text='Previous composer process exited. Ready to request a new local text composer; window not verified.'
        else:text='Local text model and own Windows composer prerequisites ready. Native window remains unverified.'
        return 'ready',text,(name,destination)

    def _issue(self,action,identity=None):
        token=secrets.token_hex(16);until=self.clock()+NONCE_TTL
        self.challenge=(action,token,until,identity)
        return token,int(NONCE_TTL*1000)

    def _public(self,state,message,action=None,identity=None):
        self.challenge=None
        nonce,expires=self._issue(action,identity) if action else (None,0)
        return {'schema':1,'state':state,'message':message,'port':self.port,
                'launch_enabled':action=='launch','close_enabled':action=='close',
                'nonce':nonce,'expires_ms':expires,'window_verified':False,
                'composer_readiness':self.ready_state}

    def status(self):
        with self.lock:
            active=self._poll()
            if active is True:
                if self.closed or self.assistant.approvals.stopped or self.stop_uncertain:
                    self._invalidate_readiness()
                if self.ready_state=="waiting" and self.ready_pipe is not None:
                    self.ready_state=self.ready_pipe.sample()
                    # Recheck after fetching a pipe result; a terminated child
                    # can never supply a fresh positive status.
                    if self._poll() is not True:
                        return self._public('unconfirmed','Owned composer exited or could not be rechecked; refresh.')
                text={
                    'waiting':'Owned process active; waiting for its own Tk window readiness report. Window not independently verified.',
                    'self_reported':'Own composer reported a mapped, viewable Tk window at startup. Visibility now and model readiness are not independently verified.',
                    'timed_out':'Owned process active; its readiness report timed out. Window remains unverified.',
                    'refused':'Owned process active; its readiness report was absent or invalid. Window remains unverified.',
                    'not_requested':'Owned process active; readiness invalidated. Window remains unverified.',
                }[self.ready_state]
                if self.stop_uncertain:text='Owned composer process is still active; close outcome unconfirmed. Window remains unverified.'
                return self._public('active',text,'close' if not self.closed else None)
            if active is None:return self._public('unconfirmed','Owned process status could not be verified; no new launch.')
            state,message,identity=self._readiness()
            return self._public(state,message,'launch' if state=='ready' else None,identity)

    def _consume(self,data,action):
        if (not isinstance(data,dict) or set(data)!={'nonce','confirm'} or data['confirm'] is not True or
            not isinstance(data['nonce'],str) or not re.fullmatch(r'[0-9a-f]{32}',data['nonce'])):
            raise LaunchError('Explicit fresh confirmation required; nothing launched or closed.')
        saved=self.challenge
        if (saved is None or saved[0]!=action or self.clock()>=saved[2] or
            not hmac.compare_digest(data['nonce'],saved[1])):
            raise LaunchError('Readiness/confirmation expired or changed. Refresh and click explicitly again.')
        self.challenge=None
        return saved

    @staticmethod
    def _result(ok,text):
        return {'ok':ok,'text':text,'window_verified':False}

    def launch(self,data,connected=lambda:True):
        with self.lock:
            try:
                saved=self._consume(data,'launch')
                if self._poll() is not False:raise LaunchError('An owned composer process already exists; no duplicate launch.')
                state,message,identity=self._readiness()
                if state!='ready':raise LaunchError(message)
                if identity!=saved[3]:raise LaunchError('Local model readiness changed. Review a fresh confirmation.')
                if _inventory(self.project,self.manifest_sha256)!=self.base or _stamp(self.executable.lstat())!=self.exe_stamp:
                    raise LaunchError('Own project/interpreter changed. Review and restart the chosen server.')
                # Last authority check is atomic with the shared emergency Stop.
                with self.assistant.approvals.lock:
                    if self.closed or self.assistant.approvals.stopped or self.clock()>=saved[2] or not connected():
                        raise LaunchError('Stopped, expired or disconnected before launch; no process requested.')
                    # -S excludes site customization; -E/-s ignore environment
                    # import paths/user site. -B avoids writes, and a fresh
                    # nonexistent per-request cache prefix avoids old .pyc reads.
                    cache=self.project/('.hover-native-no-cache-'+saved[1])
                    if cache.exists() or cache.is_symlink():
                        raise LaunchError('Fresh bytecode-cache scope unavailable; no process requested.')
                    args=[str(self.executable),'-E','-s','-S','-B','-X','pycache_prefix='+str(cache),
                          str(self.project/'hover_native_composer.py'),'--port',str(self.port)]
                    ready_token=secrets.token_hex(16);args+=['--ready-token',ready_token]
                    child_env=self._env()
                    try:
                        child=self.popen(args,shell=False,cwd=str(self.project),env=child_env,
                            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                            close_fds=True,bufsize=0,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0x08000000))
                        if not all(callable(getattr(child,name,None)) for name in ('poll','terminate','wait','kill')):
                            raise LaunchError('Owned process handle unavailable.')
                        self.owned=child
                        if not callable(getattr(child.stdout,'read',None)):raise LaunchError('Owned readiness pipe unavailable.')
                        self.ready_pipe=ReadyPipe(child.stdout,ready_token,self.clock)
                        self.ready_state='waiting'
                    except Exception:
                        self.launch_uncertain=True;self._invalidate_readiness()
                        raise LaunchError('Native launch outcome unconfirmed. No retry in this server session.') from None
                    self.previous_exit=False;self.stop_uncertain=False
                return self._result(True,'Own native composer launch request submitted. Window visibility/readiness not independently verified.')
            except LaunchError as exc:return self._result(False,str(exc))
            except Exception:return self._result(False,'Native launch could not be confirmed. Refresh; no automatic retry.')

    def _close_owned(self):
        # Hold lock: act only on the exact Popen object returned by our launch.
        # Never enumerate processes or use an arbitrary PID/image name.
        self._invalidate_readiness()
        active=self._poll()
        if active is False:
            if self.launch_uncertain:return self._result(False,'No owned process handle; earlier launch outcome unconfirmed.')
            return self._result(True,'No owned composer process remains.')
        if active is None:return self._result(False,'Owned process status unconfirmed; no unrelated process touched.')
        child=self.owned
        try:
            child.terminate()
            try:child.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                # Exact owned handle only, never external processes.
                if child.poll() is None:child.kill()
                child.wait(timeout=1.0)
            if self._poll() is False:
                return self._result(True,'Owned composer process exited. A provider may still finish a submitted request.')
        except Exception:pass
        self.stop_uncertain=True
        return self._result(False,'Owned composer closure could not be confirmed; refresh. No unrelated process touched.')

    def close(self,data,connected=lambda:True):
        with self.lock:
            try:
                self._consume(data,'close')
                if not connected():raise LaunchError('Disconnected before close; no process request sent.')
                return self._close_owned()
            except LaunchError as exc:return self._result(False,str(exc))

    def global_stop(self):
        with self.lock:
            self.challenge=None
            return self._close_owned()

    def shutdown(self):
        with self.lock:
            self.closed=True;self.challenge=None
            return self._close_owned()
