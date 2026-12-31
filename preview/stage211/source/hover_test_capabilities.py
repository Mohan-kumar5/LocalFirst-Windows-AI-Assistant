"""Test-only hardlink fixture setup. Does not alter runtime refusal policy."""
from pathlib import Path
import os
import stat

def windows_access_denied(error, platform):
    return platform == "nt" and getattr(error, "winerror", None) == 5

def create_hardlink(test, source, destination):
    source, destination = Path(source), Path(destination)
    # Only new same-directory test artifacts; unexpected setup failures fail.
    if source.parent != destination.parent or destination.exists() or destination.is_symlink():
        raise AssertionError("hardlink test must use a fresh sibling destination")
    before = source.lstat()
    if not stat.S_ISREG(before.st_mode) or source.is_symlink() or before.st_nlink != 1:
        raise AssertionError("hardlink fixture source must be a regular single-link test file")
    try:
        os.link(source, destination)
    except OSError as exc:
        # Windows sandbox/ACL denial is a native fixture limitation, not
        # evidence that Hover rejects or accepts a hardlink.
        if not windows_access_denied(exc, os.name):
            raise
        after = source.lstat()
        if destination.exists() or destination.is_symlink() or (
            after.st_dev, after.st_ino, after.st_nlink, after.st_size,
            after.st_mtime_ns
        ) != (
            before.st_dev, before.st_ino, before.st_nlink, before.st_size,
            before.st_mtime_ns
        ):
            raise
        test.skipTest("Real Windows hardlink fixture unavailable (WinError 5 Access denied); linked-file refusal not exercised here")
    linked = destination.lstat()
    if linked.st_dev != before.st_dev or linked.st_ino != before.st_ino or linked.st_nlink != 2:
        raise AssertionError("fixture did not create a genuine same-file hardlink")
