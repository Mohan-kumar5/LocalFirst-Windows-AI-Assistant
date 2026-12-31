"""Shared native capture contracts; no OS or network operations."""
from dataclasses import dataclass

class CaptureError(RuntimeError):
    pass

@dataclass(frozen=True)
class WindowIdentity:
    hwnd: int
    pid: int
    born: int
    title: str
    class_name: str

@dataclass(frozen=True)
class PreviewFrame:
    png: bytes
    jpeg: bytes
    sequence: int
    timestamp: float
    width: int
    height: int
    window_rect: tuple = None  # optional geometry checked around encoding
    source: str = 'stream'
    session_id: int = 0  # distinct independently opened WGC observation session
    native_stamp: int | None = None  # native SystemRelativeTime when exposed
