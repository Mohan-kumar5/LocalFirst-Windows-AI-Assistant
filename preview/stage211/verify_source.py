"""Verify the exact fresh Stage211 source inventory without traversing parents."""
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import stat
import sys

EXPECTED_MANIFEST="1a8aa77b8f179d7cc388658ef6e20bf9fa0ba800d6f8fc9b5e97abe8ffd7fd6f"
EXPECTED_COUNT=355
ROOT=Path(os.path.abspath(__file__)).parent
SOURCE=ROOT/"source"
REPARSE=getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)
MAX_FILE_BYTES=10_000_000

def digest(data):return hashlib.sha256(data).hexdigest()
def ordinary(info,regular):
    return (stat.S_ISREG(info.st_mode) if regular else stat.S_ISDIR(info.st_mode)) and not (
            getattr(info,"st_file_attributes",0)&REPARSE) and (not regular or info.st_nlink==1)
def identity(info):return info.st_dev,info.st_ino,info.st_nlink,info.st_size,info.st_mtime_ns
def read_regular(path):
    # Distinct path/handle creation-time representations on Windows are not
    # compared to each other: verify stable identity and same-API timestamps.
    before=path.lstat()
    if path.is_symlink() or not ordinary(before,True) or not before.st_dev or not before.st_ino or not 0<=before.st_size<=MAX_FILE_BYTES:
        raise ValueError("nonregular, linked or oversized source entry")
    with path.open("rb") as fh:
        opened=os.fstat(fh.fileno())
        if not ordinary(opened,True) or identity(before)!=identity(opened):raise ValueError("source identity changed")
        data=fh.read(MAX_FILE_BYTES+1);again=os.fstat(fh.fileno())
        if not ordinary(again,True) or identity(opened)!=identity(again) or opened.st_ctime_ns!=again.st_ctime_ns:
            raise ValueError("source changed during verification")
    after=path.lstat()
    if (not ordinary(after,True) or identity(before)!=identity(after) or before.st_ctime_ns!=after.st_ctime_ns or len(data)!=before.st_size):
        raise ValueError("source changed during verification")
    return data
def main():
    if ROOT.is_symlink() or not ordinary(ROOT.lstat(),False) or SOURCE.is_symlink() or not ordinary(SOURCE.lstat(),False):
        raise ValueError("unsafe source root")
    raw=read_regular(ROOT/"source-manifest.json")
    if digest(raw)!=EXPECTED_MANIFEST:raise ValueError("manifest hash mismatch")
    expected=json.loads(raw.decode("utf-8"))
    if type(expected) is not dict or len(expected)!=EXPECTED_COUNT:raise ValueError("unexpected manifest count")
    for name,h in expected.items():
        p=PurePosixPath(name)
        if (not name or len(p.parts)!=1 or p.is_absolute() or name in (".","..") or "\\" in name or ":" in name or
            p.as_posix()!=name or not isinstance(h,str) or len(h)!=64):
            raise ValueError("unsafe manifest entry")
    if len({n.casefold() for n in expected})!=len(expected):raise ValueError("ambiguous filenames")
    # Exact flat source inventory. No recursion or parent-directory discovery.
    found=set()
    # Windows DirEntry.stat() can report zero dev/ino/nlink. Use direct
    # lstat of each same-directory entry; no parent traversal.
    with os.scandir(SOURCE) as entries:
        for e in entries:
            if e.is_symlink() or not ordinary((SOURCE/e.name).lstat(),True):
                raise ValueError("unexpected linked or nonregular source entry")
            found.add(e.name)
    if found!=set(expected):raise ValueError("source inventory differs (fresh source-only copy required)")
    for name,sha in expected.items():
        if digest(read_regular(SOURCE/name))!=sha:raise ValueError("source SHA-256 mismatch: "+name)
    print(f"Verified {len(expected)} exact source SHA-256 hashes; no extra source entries.")
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError) as exc:
        print(f"Verification failed: {exc}",file=sys.stderr);sys.exit(1)
