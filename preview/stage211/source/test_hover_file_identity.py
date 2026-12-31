"""Injected Windows metadata representations over real POSIX file descriptors.
These are simulated Windows cases, not a native Windows test.
"""
from hover_test_capabilities import create_hardlink
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os
import tempfile
import unittest
import hashlib
import stat
import hover_code_preview as cp
import hover_native_launch as nl
import hover_file_identity as fi
from localfirst_policy import PolicyError

def modified(info,**updates):
    fields={name:getattr(info,name) for name in
            ('st_dev','st_ino','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')}
    for name in ('st_birthtime_ns','st_file_attributes'):
        if hasattr(info,name):fields[name]=getattr(info,name)
    fields.update(updates)
    return SimpleNamespace(**fields)

class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.file=self.root/'main.py';self.raw=b'def f():\n return 1\n';self.file.write_bytes(self.raw)
        self.real=os.fstat;self.info=self.file.lstat();self.calls=0
    def tearDown(self):self.temp.cleanup()
    def injected(self,**changes):
        def fake(fd):
            info=self.real(fd)
            if info.st_ino!=self.info.st_ino:return info
            self.calls+=1
            return modified(info,**{k:(v(info,self.calls) if callable(v) else v) for k,v in changes.items()})
        return fake
    def read(self):return cp._read_file(self.root,'main.py',lambda:True)[0]
    def own(self):return nl._file(self.file)[1]
    def check_refused(self,**changes):
        for action,error in ((self.read,PolicyError),(self.own,nl.LaunchError)):
            self.calls=0
            with patch.object(fi,'WINDOWS',True),patch('os.fstat',side_effect=self.injected(**changes)):
                with self.assertRaises(error):action()
    def test_windows_stable_same_identity_incompatible_creation_time(self):
        # Across API forms creation timestamps differ; both forms remain
        # internally stable and stable ID+device+metadata+size+readback match.
        with patch.object(fi,'WINDOWS',True),patch('os.fstat',side_effect=self.injected(st_ctime_ns=lambda i,_:i.st_ctime_ns+100,st_birthtime_ns=lambda i,_:getattr(i,'st_birthtime_ns',i.st_ctime_ns)+100)):
            self.assertEqual(self.read(),self.raw)
            self.assertEqual(self.own(),hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_posix_keeps_exact_cross_api_ctime(self):
        with patch.object(fi,'WINDOWS',False),patch('os.fstat',side_effect=self.injected(st_ctime_ns=lambda i,_:i.st_ctime_ns+100)):
            with self.assertRaises(PolicyError):self.read()
            with self.assertRaises(nl.LaunchError):self.own()
    def test_different_id_volume_size_mtime_and_reparse_refused(self):
        for changes in ({'st_ino':self.info.st_ino+1},{'st_dev':self.info.st_dev+1},
                        {'st_ino':0},{'st_dev':0},{'st_size':len(self.raw)+1},{'st_mtime_ns':self.info.st_mtime_ns+100},
                        {'st_file_attributes':getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400)},{'st_nlink':2}):
            with self.subTest(changes=changes):self.check_refused(**changes)
    def test_same_handle_timestamps_change_still_refused(self):
        self.check_refused(st_ctime_ns=lambda i,n:i.st_ctime_ns+100*n)
        self.check_refused(st_birthtime_ns=lambda i,n:i.st_ctime_ns+100*n)
    def test_same_path_timestamp_change_still_refused(self):
        original=Path.lstat
        def exercise(action,error):
            count=0
            def fake(p):
                nonlocal count
                info=original(p)
                if p==self.file:
                    count+=1
                    if count>=2:return modified(info,st_ctime_ns=info.st_ctime_ns+100)
                return info
            with patch.object(fi,'WINDOWS',True),patch.object(Path,'lstat',fake):
                with self.assertRaises(error):action()
        # _path invokes more than one preliminary lstat; test the native
        # inventory's strict same-path guard and use direct chain check below.
        exercise(self.own,nl.LaunchError)
        real_chain=cp._chain
        count=0
        def chain(base,parts):
            nonlocal count
            out=real_chain(base,parts);count+=1
            if count>=2:
                leaf=out[-1];return out[:-1]+(leaf[:6]+(leaf[6]+100,)+leaf[7:],)
            return out
        with patch.object(fi,'WINDOWS',True),patch.object(cp,'_chain',side_effect=chain):
            with self.assertRaises(PolicyError):self.read()
    def test_real_replacement_still_refused(self):
        replacement=self.root/'replacement.py';replacement.write_bytes(self.raw)
        orig=cp.os.open
        def swapped(path,flags,*a,**kw):
            if Path(path).name=='main.py' and replacement.exists():
                os.replace(replacement,self.file)
            return orig(path,flags,*a,**kw)
        with patch.object(fi,'WINDOWS',True),patch.object(cp.os,'open',side_effect=swapped):
            with self.assertRaises(PolicyError):self.read()
    def test_real_hardlink_still_refused(self):
        linked=self.root/'linked.py'
        create_hardlink(self,self.file,linked)
        with patch.object(fi,'WINDOWS',True):
            with self.assertRaises(PolicyError):self.read()
            with self.assertRaises(nl.LaunchError):self.own()
