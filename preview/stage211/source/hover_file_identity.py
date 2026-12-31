"""Conservative path/descriptor file identity checks for Windows and POSIX.

Python 3.13 documents the nonzero st_ino + st_dev identity (Windows file
index and device). A separate Microsoft FILE_ID_INFO handle API expresses
the same concept. No cached DirEntry metadata or unknown IDs are accepted.
On Windows st_ctime is deprecated as creation time and path and descriptor
representations may differ: never compare it across API forms. Each API's
full before/after stamp is still compared exactly by the caller. No claim of
native race-proof Windows traversal; retain all existing link/chain/digest
checks and fail closed if the supported identity is unavailable.
"""
import os

WINDOWS=os.name=='nt'

def known_identity(info):
    # A nonzero file index is required on every platform. Windows additionally
    # requires a known nonzero volume/device identifier; no fallback to path.
    return (type(info.st_ino) is int and info.st_ino>0 and
            type(info.st_dev) is int and info.st_dev>=0 and
            (not WINDOWS or info.st_dev>0))

def same_path_handle(path_stamp,handle_stamp):
    """Both stamps must have been independently validated for type/link/size.
    Positions: device,index,type,nlink,size,mtime_ns,ctime_ns[,birthtime_ns].
    Only Windows' creation timestamp representation is excluded from this
    cross-API check. The caller must compare each full same-API stamp again.
    """
    if not WINDOWS:return path_stamp==handle_stamp
    if len(path_stamp)<7 or len(handle_stamp)<7:return False
    if any(type(s[0]) is not int or s[0]<=0 or type(s[1]) is not int or s[1]<=0 for s in (path_stamp,handle_stamp)):
        return False
    return path_stamp[:6]==handle_stamp[:6]

def timestamp_tail(info):
    # Keep actual full timestamp metadata from each API form. Birth time is
    # optional (introduced on Windows in Python 3.12); never fabricate it.
    return (info.st_ctime_ns, getattr(info,'st_birthtime_ns',None))
