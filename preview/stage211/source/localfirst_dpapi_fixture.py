"""Native current-user DPAPI adapter candidate, synthetic acceptance only.

Not wired to provider sign-in, storage, HTTP, UI, credentials or network.
No durable files are opened. Use only the fixed synthetic self-test on Windows.
Python immutable copies cannot be securely zeroed; the native boundary clears
its own writable copies but this is not an end-to-end secret memory guarantee.
"""
import ctypes as C
import sys

MAX_BLOB=3_000_000
MAX_CONTEXT=256
UI_FORBIDDEN=0x1
SYSTEM32_ONLY=0x800
BYTE=C.c_ubyte
PBYTE=C.POINTER(BYTE)

class DPAPIError(ValueError):
    pass

class Blob(C.Structure):
    _fields_=[("cbData",C.c_uint32),("pbData",PBYTE)]

def _copy_blob(data):
    buf=(BYTE*len(data)).from_buffer_copy(data)
    return Blob(len(data),C.cast(buf,PBYTE)),buf

class _NativeCalls:
    def __init__(self):
        if sys.platform!="win32":
            raise DPAPIError("Native Windows protection unavailable")
        try:
            crypt=C.WinDLL("crypt32.dll",winmode=SYSTEM32_ONLY,use_last_error=True)
            kernel=C.WinDLL("kernel32.dll",winmode=SYSTEM32_ONLY,use_last_error=True)
            self.protect=crypt.CryptProtectData
            self.protect.argtypes=[C.POINTER(Blob),C.c_wchar_p,C.POINTER(Blob),C.c_void_p,C.c_void_p,C.c_uint32,C.POINTER(Blob)]
            self.protect.restype=C.c_int32
            self.unprotect=crypt.CryptUnprotectData
            self.unprotect.argtypes=[C.POINTER(Blob),C.c_void_p,C.POINTER(Blob),C.c_void_p,C.c_void_p,C.c_uint32,C.POINTER(Blob)]
            self.unprotect.restype=C.c_int32
            self.free=kernel.LocalFree
            self.free.argtypes=[C.c_void_p]
            self.free.restype=C.c_void_p
            # Keep the DLL objects alive with the bound functions.
            self._libraries=(crypt,kernel)
        except (OSError,AttributeError):
            raise DPAPIError("Native Windows protection unavailable") from None

class _DPAPICandidate:
    """Backend adapter candidate; constructor is not exposed in application."""
    def __init__(self,calls=None):
        self._api=calls if calls is not None else _NativeCalls()

    def protect(self,clear,context):
        return self._transform(clear,context,True)

    def unprotect(self,sealed,context):
        return self._transform(sealed,context,False)

    def _transform(self,data,context,protecting):
        if (type(data) is not bytes or not 0<len(data)<=MAX_BLOB or
            type(context) is not bytes or not 0<len(context)<=MAX_CONTEXT):
            raise DPAPIError("Invalid protected data size or context")
        incoming,buf=_copy_blob(data)
        entropy,entbuf=_copy_blob(context)
        outgoing=Blob()
        result=None
        failed=False
        try:
            fn=self._api.protect if protecting else self._api.unprotect
            # No description, reserved pointer, prompts, machine scope or audit.
            ok=fn(C.byref(incoming),None,C.byref(entropy),None,None,
                  UI_FORBIDDEN,C.byref(outgoing))
            if not ok or not outgoing.pbData or not 0<outgoing.cbData<=MAX_BLOB:
                raise DPAPIError("Windows protection failed")
            result=C.string_at(outgoing.pbData,outgoing.cbData)
            if protecting and result==data:
                raise DPAPIError("Windows protection failed")
        except Exception:
            failed=True
        finally:
            # Clear allocated native copies before releasing; Python's input
            # and returned bytes are immutable and are not promised erased.
            C.memset(buf,0,len(data))
            C.memset(entbuf,0,len(context))
            if outgoing.pbData:
                try:
                    if 0<outgoing.cbData<=MAX_BLOB:
                        C.memset(outgoing.pbData,0,outgoing.cbData)
                    if self._api.free(C.cast(outgoing.pbData,C.c_void_p)):
                        failed=True
                except Exception:
                    failed=True
        if failed or result is None:
            raise DPAPIError("Windows protection failed") from None
        return result

def synthetic_self_test():
    # Fixed data only. No file, command argument, clipboard or account input.
    adapter=_DPAPICandidate()
    sample=b"LocalFirst synthetic DPAPI boundary test v1"
    context=b"LocalFirst|SIWC|fixture|slot-1"
    sealed=adapter.protect(sample,context)
    if sealed==sample or adapter.unprotect(sealed,context)!=sample:
        raise DPAPIError("Synthetic round trip failed")
    wrong=b"LocalFirst|SIWC|fixture|slot-2"
    try:
        recovered=adapter.unprotect(sealed,wrong)
    except DPAPIError:
        recovered=None
    if recovered==sample:raise DPAPIError("Synthetic context isolation failed")
    corrupted=bytearray(sealed);corrupted[len(corrupted)//2]^=1
    try:
        recovered=adapter.unprotect(bytes(corrupted),context)
    except DPAPIError:
        recovered=None
    if recovered==sample:raise DPAPIError("Synthetic alteration accepted")
    return True

if __name__=="__main__":
    if sys.argv[1:]!=["--self-test"] or sys.platform!="win32":
        print("Windows fixed synthetic fixture only; no vault enabled.",file=sys.stderr)
        raise SystemExit(2)
    try:
        synthetic_self_test()
    except DPAPIError:
        print("Synthetic DPAPI boundary test failed; no vault enabled.",file=sys.stderr)
        raise SystemExit(2)
    print("Synthetic current-user DPAPI round trip, context and alteration checks passed. No vault enabled.")
