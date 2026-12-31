"""Internal current-user Windows DPAPI and owner-only snapshot store candidate.

No provider calls, browser bridge or plaintext fallback. Windows verification
is required before enabling live credential use; native self-test takes synthetic
data only. Same-user hostile processes and disk rollback are outside DPAPI's
protection; callers must not treat this as a sandbox or secure erasure.
"""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
from pathlib import PureWindowsPath
import re
import secrets
import sys
import threading
import uuid
from localfirst_dpapi_fixture import _DPAPICandidate
from localfirst_siwc_vault import VaultError, _ProtectedSlotRecords, _host, _json, _encode, _CLIENT, _slot

LIMIT=3_000_000
INVALID=C.c_void_p(-1).value
MASK=0x1f01ff  # FILE_ALL_ACCESS (exact one allow ACE for current user)
class Info(C.Structure):
    _fields_=[('attrs',W.DWORD),('create',W.FILETIME),('access',W.FILETIME),
        ('write',W.FILETIME),('volume',W.DWORD),('size_hi',W.DWORD),('size_lo',W.DWORD),
        ('links',W.DWORD),('index_hi',W.DWORD),('index_lo',W.DWORD)]
class SecurityAttributes(C.Structure):
    _fields_=[('length',W.DWORD),('descriptor',C.c_void_p),('inherit',W.BOOL)]
class AclInfo(C.Structure):
    _fields_=[('count',W.DWORD),('used',W.DWORD),('free',W.DWORD)]
class Ace(C.Structure):
    _fields_=[('type',C.c_ubyte),('flags',C.c_ubyte),('size',C.c_uint16),('mask',W.DWORD),('sid_start',W.DWORD)]

def _fail():
    raise VaultError('Windows protected storage verification failed')

def _root_path(value):
    p=PureWindowsPath(str(value))
    # No UNC/device namespace, alternate streams, relative path, dot components,
    # ambiguous Windows names, or drive-root storage.
    if not re.fullmatch(r'[A-Za-z]:',p.drive) or not p.is_absolute() or len(p.parts)<3:
        _fail()
    raw=str(value).replace('/','\\')
    if any(x in ('','.','..') or x.endswith(('.', ' ')) or ':' in x or re.search(r'[<>|"*?\x00-\x1f]',x)
           or re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',x)
           for x in raw[3:].split('\\')):
        _fail()
    return p

class _WindowsFiles:
    """Native handle/API layer; no default path or global settings."""
    def __init__(self):
        if sys.platform!='win32':_fail()
        k=C.WinDLL('kernel32.dll',winmode=0x800,use_last_error=True)
        a=C.WinDLL('advapi32.dll',winmode=0x800,use_last_error=True)
        self._dlls=(k,a)
        P=C.c_void_p; PP=C.POINTER(P); D=W.DWORD; PD=C.POINTER(D); B=W.BOOL
        def bind(d,n,ret,*args):
            f=getattr(d,n);f.argtypes=args;f.restype=ret;setattr(self,n,f)
        bind(k,'GetCurrentProcess',P)
        bind(k,'CloseHandle',B,P)
        bind(k,'LocalFree',P,P)
        bind(k,'CreateFileW',P,W.LPCWSTR,D,D,C.POINTER(SecurityAttributes),D,D,P)
        bind(k,'CreateDirectoryW',B,W.LPCWSTR,C.POINTER(SecurityAttributes))
        bind(k,'GetDriveTypeW',D,W.LPCWSTR)
        bind(k,'GetVolumeInformationW',B,W.LPCWSTR,W.LPWSTR,D,PD,PD,PD,W.LPWSTR,D)
        bind(k,'GetFileType',D,P)
        bind(k,'GetFileInformationByHandle',B,P,C.POINTER(Info))
        bind(k,'ReadFile',B,P,P,D,PD,P)
        bind(k,'WriteFile',B,P,P,D,PD,P)
        bind(k,'FlushFileBuffers',B,P)
        bind(k,'MoveFileExW',B,W.LPCWSTR,W.LPCWSTR,D)
        bind(a,'OpenProcessToken',B,P,D,PP)
        bind(a,'GetTokenInformation',B,P,D,P,D,PD)
        bind(a,'ConvertSidToStringSidW',B,P,PP)
        bind(a,'ConvertStringSecurityDescriptorToSecurityDescriptorW',B,W.LPCWSTR,D,PP,PD)
        bind(a,'GetSecurityInfo',D,P,D,D,PP,PP,PP,PP,PP)
        bind(a,'GetSecurityDescriptorControl',B,P,C.POINTER(C.c_uint16),PD)
        bind(a,'GetAclInformation',B,P,P,D,D)
        bind(a,'GetAce',B,P,D,PP)
        bind(a,'EqualSid',B,P,P)
        bind(a,'IsValidSid',B,P)
        bind(a,'GetLengthSid',D,P)
        token=P();size=D()
        if not self.OpenProcessToken(self.GetCurrentProcess(),8,C.byref(token)):_fail()
        try:
            self.GetTokenInformation(token,1,None,0,C.byref(size))
            if not 8<=size.value<=65536:_fail()
            self._token_user=C.create_string_buffer(size.value)
            if not self.GetTokenInformation(token,1,self._token_user,size,C.byref(size)):_fail()
            self.sid=C.cast(self._token_user,PP)[0]
            if not self.sid or not self.IsValidSid(self.sid):_fail()
            sid_text=P()
            if not self.ConvertSidToStringSidW(self.sid,C.byref(sid_text)):_fail()
            try:s=C.wstring_at(sid_text)
            finally:self.LocalFree(sid_text)
            if not re.fullmatch(r'S-1-[0-9-]+',s):_fail()
            self.sd=P()
            # Explicit owner, protected non-inheriting DACL, one full-access
            # ACE for that exact user; directory/file children created with
            # independent descriptors rather than trusting inherited ACLs.
            if not self.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                f'O:{s}D:P(A;;FA;;;{s})',1,C.byref(self.sd),None):_fail()
            self.sa=SecurityAttributes(C.sizeof(SecurityAttributes),self.sd,False)
        finally:self.CloseHandle(token)
    def close(self):
        if getattr(self,'sd',None):self.LocalFree(self.sd);self.sd=None
    def _acl(self,h):
        P=C.c_void_p;owner=P();acl=P();sd=P();control=C.c_uint16();revision=W.DWORD()
        try:
            if self.GetSecurityInfo(h,1,5,C.byref(owner),None,C.byref(acl),None,C.byref(sd))!=0:_fail()
            if not owner or not acl or not sd or not self.EqualSid(owner,self.sid):_fail()
            if not self.GetSecurityDescriptorControl(sd,C.byref(control),C.byref(revision)) or not control.value&0x1000:_fail()
            info=AclInfo()
            if not self.GetAclInformation(acl,C.byref(info),C.sizeof(info),2) or info.count!=1:_fail()
            ace=P()
            if not self.GetAce(acl,0,C.byref(ace)) or not ace:_fail()
            val=C.cast(ace,C.POINTER(Ace)).contents
            if val.type!=0 or val.flags!=0 or val.mask!=MASK or val.size<16:_fail()
            sid=ace.value+Ace.sid_start.offset
            if not self.IsValidSid(sid) or self.GetLengthSid(sid)!=val.size-Ace.sid_start.offset or not self.EqualSid(sid,self.sid):_fail()
        finally:
            if sd:self.LocalFree(sd)
    def info(self,h,*,directory=False,private=True):
        i=Info()
        if self.GetFileType(h)!=1 or not self.GetFileInformationByHandle(h,C.byref(i)):_fail()
        if i.attrs&0x400 or bool(i.attrs&0x10)!=directory or i.attrs&0x40:_fail()
        identity=(i.volume,i.index_hi,i.index_lo)
        if not i.volume or not any(identity[1:]) or (not directory and i.links!=1):_fail()
        if private:self._acl(h)
        return (identity,(i.size_hi<<32)|i.size_lo,i.write.dwHighDateTime,i.write.dwLowDateTime,i.links)
    @contextmanager
    def open(self,path,*,directory=False,private=True,create=False,exclusive=False,missing=False,existing_only=False):
        # OPEN_REPARSE_POINT and BACKUP_SEMANTICS for directories, directory
        # ancestors never share DELETE so their name cannot be renamed while held.
        access=(0x80000000|0x20000) if private else 0x80
        if existing_only and create:_fail()
        if create or (exclusive and not existing_only):access|=0x40000000
        h=self.CreateFileW(str(path),access,0 if exclusive or create else (3 if directory else 1),
            C.byref(self.sa) if create or (exclusive and not existing_only) else None,
            1 if create else (4 if exclusive and not existing_only else 3),0x00200000|(0x02000000 if directory else 0),None)
        if h==INVALID:
            if missing and C.get_last_error()==2:
                yield None;return
            _fail()
        try:self.info(h,directory=directory,private=private);yield h
        finally:
            if not self.CloseHandle(h):_fail()
    def mkdir(self,path,*,new_only=False):
        if not self.CreateDirectoryW(str(path),C.byref(self.sa)) and (new_only or C.get_last_error()!=183):_fail()
    def read(self,h):
        before=self.info(h);n=before[1]
        if not 0<n<=LIMIT:_fail()
        b=C.create_string_buffer(n);got=W.DWORD()
        if not self.ReadFile(h,b,n,C.byref(got),None) or got.value!=n or self.info(h)!=before:_fail()
        return b.raw
    def write(self,h,data):
        n=W.DWORD()
        if not self.WriteFile(h,data,len(data),C.byref(n),None) or n.value!=len(data) or not self.FlushFileBuffers(h):_fail()
    def replace(self,src,dst):
        if not self.MoveFileExW(str(src),str(dst),0x1|0x8):_fail()

class _NativeStore:
    """Opaque encrypted bytes, serialized across processes by exclusive lock file."""
    def __init__(self,folder,filename):
        self.folder=_root_path(folder)
        if filename not in ('installation.bin','profiles.bin','api-profiles.bin','siwc-usage.bin'):_fail()
        self.filename=filename;self._thread=threading.RLock()
    @contextmanager
    def _locked(self,lock_name="storage.lock",*,existing_only=False):
        if lock_name not in ("storage.lock","siwc-usage.lock") and not re.fullmatch(r"refresh-[1-5]\.lock",lock_name):_fail()
        from contextlib import ExitStack
        with self._thread,ExitStack() as stack:
            api=_WindowsFiles();stack.callback(api.close)
            fs=C.create_unicode_buffer(32)
            if api.GetDriveTypeW(self.folder.anchor)!=3 or not api.GetVolumeInformationW(self.folder.anchor,None,0,None,None,None,fs,len(fs)) or fs.value.upper()!='NTFS':_fail()
            # Open every component from drive root and hold it, refusing
            # reparse points on the entire path. Only the vault root is
            # created and required to have the exact owner-only DACL.
            for p in reversed(self.folder.parents):
                stack.enter_context(api.open(p,directory=True,private=False))
            if not existing_only:api.mkdir(self.folder)
            root=stack.enter_context(api.open(self.folder,directory=True))
            if existing_only:stack.enter_context(api.open(self.folder/lock_name,exclusive=True,existing_only=True))
            else:stack.enter_context(api.open(self.folder/lock_name,exclusive=True))
            yield api,root
    @contextmanager
    def refresh_lease(self,slot):
        _slot(slot)
        if self.filename!='profiles.bin':_fail()
        # Separate per-slot owner-only lock held across request and CAS.
        # Ordinary short storage.lock remains available to nested reads/writes.
        # Do not hold this snapshot object's in-process mutex across network
        # work: another thread may hold the vault mutex while entering read.
        # A separate store handle uses only the native per-slot lock and
        # independent mutex, leaving normal CAS/read lock ordering intact.
        lease_store=_NativeStore(self.folder,self.filename)
        with lease_store._locked('refresh-'+str(slot)+'.lock'):yield
    @contextmanager
    def usage_lease(self):
        if self.filename!='siwc-usage.bin':_fail()
        lease_store=_NativeStore(self.folder,self.filename)
        with lease_store._locked('siwc-usage.lock'):yield
    def _read(self,api,path):
        with api.open(path,missing=True) as h:
            if h is None:return None
            ident=api.info(h);data=api.read(h)
            with api.open(path) as check:
                if api.info(check)!=ident or api.info(h)!=ident:_fail()
            return data
    def read(self):
        with self._locked() as (api,root):
            return self._read(api,self.folder/self.filename)
    def compare_exchange(self,expected,replacement):
        if type(replacement) is not bytes or not 0<len(replacement)<=LIMIT or (
            expected is not None and (type(expected) is not bytes or not 0<len(expected)<=LIMIT)):_fail()
        with self._locked() as (api,root):
            dest=self.folder/self.filename
            if self._read(api,dest)!=expected:return False
            tmp=self.folder/('pending-'+secrets.token_hex(16)+'.bin')
            with api.open(tmp,create=True) as h:
                api.write(h,replacement);created_id=api.info(h)[0]
            with api.open(tmp) as h:
                identity=api.info(h)
                if identity[0]!=created_id or api.read(h)!=replacement:_fail()
            if self._read(api,dest)!=expected:_fail()
            api.info(root,directory=True)
            api.replace(tmp,dest)
            with api.open(dest) as h:
                if api.info(h)!=identity or api.read(h)!=replacement:_fail()
            api.info(root,directory=True)
            return True

class _NativeExistingReadStore(_NativeStore):
    """Existing-only read view: never create directory, lock, credential or usage record."""
    def read(self):
        with self._locked(existing_only=True) as (api,root):
            return self._read(api,self.folder/self.filename)
    def compare_exchange(self,*args,**kwargs):_fail()
    @contextmanager
    def refresh_lease(self,slot):
        _slot(slot)
        if self.filename!='profiles.bin':_fail()
        store=_NativeExistingReadStore(self.folder,self.filename)
        with store._locked('refresh-'+str(slot)+'.lock',existing_only=True):yield
    @contextmanager
    def usage_lease(self):
        _fail()
        yield


class _InstallationRecords:
    """Encrypted durable installation ID + callback-validated pending client IDs.
    No connected status is derived from an unbound enrollment record.
    """
    CONTEXT=b'Hover|SIWC|installation|v1'
    def __init__(self,store,protector):
        self._store=store;self._protector=protector;self._lock=threading.RLock();self._uncertain=False
    def _read(self):
        if self._uncertain:_fail()
        raw=self._store.read()
        if raw is None:return raw,None
        try:
            d=_json(self._protector.unprotect(raw,self.CONTEXT),8192)
            if set(d)!={'host','pending','version'} or type(d['version']) is not int or d['version']!=1:_fail()
            _host(d['host']);p=d['pending']
            if type(p) is not dict or any(k not in '12345' or len(k)!=1 or type(v) is not str or not _CLIENT.fullmatch(v) for k,v in p.items()) or len(set(p.values()))!=len(p):_fail()
            return raw,d
        except Exception:_fail()
    def _commit(self,old,d):
        data=_encode(d);sealed=self._protector.protect(data,self.CONTEXT)
        if type(sealed) is not bytes or sealed==data or self._protector.unprotect(sealed,self.CONTEXT)!=data:_fail()
        try:result=self._store.compare_exchange(old,sealed)
        except Exception:
            self._uncertain=True;_fail()
        if result is False:_fail()
        try:
            if result is not True:_fail()
            raw,actual=self._read()
            if raw!=sealed or actual!=d:_fail()
        except Exception:
            self._uncertain=True;_fail()
    def host(self):
        with self._lock:
            raw,d=self._read()
            if d is None:
                d={'version':1,'host':'urn:uuid:'+str(uuid.uuid4()),'pending':{}}
                self._commit(raw,d)
            return d['host']
    def get_pending(self,slot):
        _slot(slot)
        with self._lock:
            _,d=self._read()
            if d is None:_fail()
            return d['pending'].get(str(slot))
    def remember_pending(self,slot,client_id,*,expected=None):
        _slot(slot)
        if type(client_id) is not str or not _CLIENT.fullmatch(client_id):_fail()
        with self._lock:
            raw,d=self._read()
            if d is None or d['pending'].get(str(slot))!=expected or any(k!=str(slot) and v==client_id for k,v in d['pending'].items()):_fail()
            d['pending'][str(slot)]=client_id;self._commit(raw,d)
    def clear_pending(self,slot,expected):
        _slot(slot)
        with self._lock:
            raw,d=self._read()
            if d is None or expected is None or d['pending'].get(str(slot))!=expected:_fail()
            del d['pending'][str(slot)];self._commit(raw,d)

def _create_new_account_folder(folder):
    """Only successful native CREATE_DIRECTORY is proof of new installation.
    Existing directory, including a crash remnant, must never initialize usage.
    """
    from contextlib import ExitStack
    p=_root_path(folder)
    with ExitStack() as stack:
        api=_WindowsFiles();stack.callback(api.close)
        fs=C.create_unicode_buffer(32)
        if api.GetDriveTypeW(p.anchor)!=3 or not api.GetVolumeInformationW(p.anchor,None,0,None,None,None,fs,len(fs)) or fs.value.upper()!='NTFS':_fail()
        for parent in reversed(p.parents):stack.enter_context(api.open(parent,directory=True,private=False))
        api.mkdir(p,new_only=True)
        stack.enter_context(api.open(p,directory=True))

def _open_candidate(folder):
    """Trusted native candidate only; no browser/server route or live credentials."""
    protector=_DPAPICandidate()
    registration=_InstallationRecords(_NativeStore(folder,'installation.bin'),protector)
    host=registration.host()
    return registration,_ProtectedSlotRecords(host,protector,_NativeStore(folder,'profiles.bin'))

def synthetic_storage_self_test(folder):
    """Explicitly invoked only in a new isolated folder, fixed dummy bytes."""
    from localfirst_siwc_identity import VerifiedIdentity,ISSUER
    from localfirst_siwc_vault import TokenBundle
    from pathlib import Path
    # Do not touch preexisting vaults or files selected by a user.
    p=Path(folder)
    if p.exists() or not p.parent.is_dir() or not p.name.startswith('hover-dpapi-synthetic-'):_fail()
    registration,vault=_open_candidate(folder)
    host=registration.host()
    registration.remember_pending(1,'oaiapp_synthetic_only')
    reg2,vault2=_open_candidate(folder)
    if reg2.host()!=host or reg2.get_pending(1)!='oaiapp_synthetic_only':_fail()
    identity=VerifiedIdentity(slot=1,client_id='oaiapp_synthetic_only',issuer=ISSUER,
         subject='synthetic-only',expires_at=2000,email=None,plan_scope_granted=False)
    tokens=TokenBundle('synthetic-id','synthetic-access',None,1500,1000,'openid')
    revision=vault2.save(identity,tokens)
    reg2.clear_pending(1,'oaiapp_synthetic_only')
    reg3,vault3=_open_candidate(folder)
    if reg3.host()!=host or reg3.get_pending(1) is not None or vault3.load_selected(1).tokens!=tokens:_fail()
    try:vault3.save(identity,tokens,expected_revision='stale')
    except VaultError:pass
    else:_fail()
    vault3.sign_out_selected(1,revision,now=1100)
    _,vault4=_open_candidate(folder)
    if vault4.load_selected(1) is not None or vault4.load_registration(1) is None:_fail()
    # Existing primitive self-test independently exercises wrong entropy and
    # tampered ciphertext without corrupting an actual account record.
    from localfirst_dpapi_fixture import synthetic_self_test
    if not synthetic_self_test():_fail()
    return {'host_restart':True,'pending_restart':True,'profile_restart':True,
            'stale_revision_refused':True,'signed_out_restart':True,
            'wrong_entropy_and_tamper_refused':True,'live_sign_in_enabled':False}
