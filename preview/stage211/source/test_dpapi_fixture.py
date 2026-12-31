"""Native ABI-boundary contract with mock native allocations, not DPAPI crypto."""
import ctypes as C
import sys
import unittest
from unittest.mock import patch
from localfirst_dpapi_fixture import Blob,_DPAPICandidate,_NativeCalls,DPAPIError,MAX_BLOB,UI_FORBIDDEN
from localfirst_siwc_vault import open_windows_vault,VaultError

def ptr_blob(pointer):
    return C.cast(pointer,C.POINTER(Blob)).contents

class Calls:
    def __init__(self):
        self.output=b"mock-sealed"
        self.alloc=None
        self.count=0
        self.freed=[]
        self.seen=[]
        self.fail=False
        self.free_fail=False
        self.oversize=False
        self.null=False
    def native(self,kind,source,descr,entropy,reserved,prompt,flags,dest):
        b,e=ptr_blob(source),ptr_blob(entropy)
        self.seen.append((kind,C.string_at(b.pbData,b.cbData),C.string_at(e.pbData,e.cbData),descr,reserved,prompt,flags))
        self.count+=1
        self.alloc=(C.c_ubyte*len(self.output)).from_buffer_copy(self.output)
        out=ptr_blob(dest)
        out.cbData=MAX_BLOB+1 if self.oversize else len(self.output)
        if not self.null:out.pbData=C.cast(self.alloc,C.POINTER(C.c_ubyte))
        return 0 if self.fail else 1
    def protect(self,*a):return self.native("protect",*a)
    def unprotect(self,*a):return self.native("unprotect",*a)
    def free(self,ptr):
        self.freed.append(C.string_at(ptr,len(self.output)))
        return ptr if self.free_fail else None

class DPAPIContractTests(unittest.TestCase):
    def setUp(self):
        self.calls=Calls();self.adapter=_DPAPICandidate(self.calls)
    def test_current_user_only_flags_and_context(self):
        self.assertEqual(self.adapter.protect(b"fixture",b"slot-1"),b"mock-sealed")
        self.assertEqual(self.calls.seen,[("protect",b"fixture",b"slot-1",None,None,None,UI_FORBIDDEN)])
        self.assertEqual(self.calls.freed,[b"\x00"*len(b"mock-sealed")])
        self.calls.output=b"fixture"
        self.assertEqual(self.adapter.unprotect(b"mock-sealed",b"slot-1"),b"fixture")
        self.assertEqual(self.calls.seen[-1],("unprotect",b"mock-sealed",b"slot-1",None,None,None,UI_FORBIDDEN))
        self.assertEqual(self.calls.freed[-1],b"\x00"*len(b"fixture"))
    def test_strict_size_and_type_before_native(self):
        for data,context in [(b"",b"x"),(bytearray(b"x"),b"y"),(b"x",b""),(b"x",b"x"*257),(b"x"*(MAX_BLOB+1),b"y"),(b"x","slot")]:
            with self.subTest(data_type=type(data),context_type=type(context)),self.assertRaises(DPAPIError):
                self.adapter.protect(data,context)
        self.assertEqual(self.calls.count,0)
    def test_failed_native_still_frees_and_zeroes(self):
        self.calls.fail=True
        with self.assertRaises(DPAPIError):self.adapter.protect(b"fixture",b"slot-1")
        self.assertEqual(self.calls.freed,[b"\x00"*len(self.calls.output)])
    def test_null_output_rejected(self):
        self.calls.null=True
        with self.assertRaises(DPAPIError):self.adapter.protect(b"fixture",b"slot-1")
        self.assertFalse(self.calls.freed)
    def test_oversize_freed_without_unbounded_read(self):
        self.calls.oversize=True
        with self.assertRaises(DPAPIError):self.adapter.protect(b"fixture",b"slot-1")
        self.assertEqual(len(self.calls.freed),1)
    def test_equal_clear_rejected(self):
        self.calls.output=b"fixture"
        with self.assertRaises(DPAPIError):self.adapter.protect(b"fixture",b"slot-1")
        self.assertEqual(self.calls.freed,[b"\x00"*7])
    def test_free_failure_refuses_output(self):
        self.calls.free_fail=True
        with self.assertRaises(DPAPIError):self.adapter.protect(b"fixture",b"slot-1")
    def test_native_gate_non_windows(self):
        with patch("localfirst_dpapi_fixture.sys.platform","linux"):
            with self.assertRaises(DPAPIError):_NativeCalls()
    def test_application_vault_still_disabled(self):
        with self.assertRaises(VaultError):open_windows_vault()
    def test_error_does_not_leak_native_exception(self):
        self.calls.protect=lambda *a: (_ for _ in ()).throw(RuntimeError("mock private value"))
        with self.assertRaisesRegex(DPAPIError,"^Windows protection failed$"):self.adapter.protect(b"fixture",b"slot-1")
    def test_input_buffers_wiped_after_native(self):
        seen=[]
        def call(src,desc,entropy,res,prompt,flags,out):
            b,e=ptr_blob(src),ptr_blob(entropy)
            # Record writable backing addresses while valid; spy on memset.
            seen.extend([(C.cast(b.pbData,C.c_void_p).value,b.cbData),(C.cast(e.pbData,C.c_void_p).value,e.cbData)])
            return self.calls.native("protect",src,desc,entropy,res,prompt,flags,out)
        self.calls.protect=call
        real=C.memset
        observed=[]
        def wipe(target,val,count):
            address=C.cast(target,C.c_void_p).value
            observed.append((address,count,val))
            return real(target,val,count)
        with patch("localfirst_dpapi_fixture.C.memset",side_effect=wipe):
            self.adapter.protect(b"fixture",b"context")
        for address,count in seen:self.assertIn((address,count,0),observed)

if __name__=="__main__":unittest.main()
