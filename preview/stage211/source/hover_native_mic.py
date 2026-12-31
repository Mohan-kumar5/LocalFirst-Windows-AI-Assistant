"""Windows-only bounded opt-in push-to-talk PCM capture. No file/network access.

Original Hover code. Uses Windows WinMM in the existing native app; no new
dependency, installation or device access until the native Mic button click.
"""
import ctypes
import io
import sys
import threading
import time
import wave

RATE=16000
SECONDS=8
MAX_PCM=RATE*SECONDS*2
WHDR_DONE=1
_WAVE_MAPPER=0xffffffff
_unreleased=[]
_capture_lock=threading.Lock()

class MicError(RuntimeError):pass
class MicReleaseUnconfirmed(MicError):pass

class Format(ctypes.Structure):
    _pack_=1
    _fields_=[('tag',ctypes.c_uint16),('channels',ctypes.c_uint16),('rate',ctypes.c_uint32),
              ('average',ctypes.c_uint32),('align',ctypes.c_uint16),('bits',ctypes.c_uint16),('extra',ctypes.c_uint16)]
class Header(ctypes.Structure):
    _fields_=[('data',ctypes.c_void_p),('length',ctypes.c_uint32),('recorded',ctypes.c_uint32),
              ('user',ctypes.c_size_t),('flags',ctypes.c_uint32),('loops',ctypes.c_uint32),
              ('next',ctypes.c_void_p),('reserved',ctypes.c_size_t)]

def wav_bytes(pcm):
    if not isinstance(pcm,bytes) or not RATE//2<=len(pcm)<=MAX_PCM or len(pcm)%2:
        raise MicError("Recording too short or invalid; no audio sent.")
    with io.BytesIO() as out:
        with wave.open(out,'wb') as wav:
            wav.setparams((1,2,RATE,0,'NONE','not compressed'));wav.writeframes(pcm)
        return out.getvalue()

def record_pcm(finish,cancel,notify):
    if sys.platform!='win32':raise MicError("Native microphone requires Windows; no device opened.")
    if not _capture_lock.acquire(blocking=False):
        raise MicError("Microphone recording already active; finish or Stop first.")
    try:
        if _unreleased:raise MicReleaseUnconfirmed("Previous device cleanup unconfirmed; close the floating control.")
        cancel.check()
        return _record_pcm(finish,cancel,notify)
    finally:
        _capture_lock.release()

def _record_pcm(finish,cancel,notify):
    cancel.check()
    api=ctypes.WinDLL('winmm.dll',use_last_error=True,winmode=0x800)
    h=ctypes.c_void_p();fmt=Format(1,1,RATE,RATE*2,2,16,0)
    buf=ctypes.create_string_buffer(MAX_PCM);header=Header();header.data=ctypes.addressof(buf);header.length=MAX_PCM
    size=ctypes.sizeof(header)
    api.waveInOpen.argtypes=[ctypes.POINTER(ctypes.c_void_p),ctypes.c_uint32,ctypes.POINTER(Format),ctypes.c_size_t,ctypes.c_size_t,ctypes.c_uint32]
    api.waveInOpen.restype=ctypes.c_uint32
    for name in ('waveInPrepareHeader','waveInAddBuffer','waveInUnprepareHeader'):
        fn=getattr(api,name);fn.argtypes=[ctypes.c_void_p,ctypes.POINTER(Header),ctypes.c_uint32];fn.restype=ctypes.c_uint32
    for name in ('waveInStart','waveInReset','waveInClose'):
        fn=getattr(api,name);fn.argtypes=[ctypes.c_void_p];fn.restype=ctypes.c_uint32
    def checked(result,message):
        if result:raise MicError(message)
    opened=prepared=False;pcm=None;cleanup_failed=False
    try:
        checked(api.waveInOpen(ctypes.byref(h),_WAVE_MAPPER,ctypes.byref(fmt),0,0,0),
                "Default microphone unavailable or 16-kHz mono capture unsupported.")
        opened=True;cancel.check()
        checked(api.waveInPrepareHeader(h,ctypes.byref(header),size),"Microphone buffer preparation failed.")
        prepared=True
        checked(api.waveInAddBuffer(h,ctypes.byref(header),size),"Microphone buffer unavailable.")
        cancel.check();checked(api.waveInStart(h),"Microphone did not start.")
        deadline=time.monotonic()+SECONDS
        notify()
        while True:
            cancel.check()
            # Finish must be observed before either capture bound expires.
            if header.flags&WHDR_DONE or time.monotonic()>=deadline:
                raise MicError("Eight-second recording limit reached; recording discarded. Tap Finish sooner.")
            if finish.is_set():break
            cancel.event.wait(.025)
        cancel.check()
        checked(api.waveInReset(h),"Microphone stop could not be confirmed.")
        if not header.flags&WHDR_DONE or header.recorded>MAX_PCM or header.recorded%2:
            raise MicError("Microphone buffer completion unconfirmed; recording discarded.")
        pcm=bytes(buf[:header.recorded]);cancel.check()
    finally:
        if opened:
            def release(fn,*args):
                # One failing cleanup call must not prevent later safe cleanup.
                try:return fn(*args)==0
                except Exception:return False
            reset_ok=release(api.waveInReset,h)
            cleanup_failed=not reset_ok
            if prepared:
                # Do not unprepare a potentially driver-owned queued buffer.
                if reset_ok or header.flags&WHDR_DONE:
                    if not release(api.waveInUnprepareHeader,h,ctypes.byref(header),size):cleanup_failed=True
                else:cleanup_failed=True
            if not release(api.waveInClose,h):cleanup_failed=True
            if cleanup_failed:
                # Keep native buffer alive if driver still owns it. Never reuse
                # device or claim off; process close is the recovery path.
                _unreleased.append((api,h,header,buf))
                raise MicReleaseUnconfirmed("Microphone release unconfirmed. Close the floating control; no audio sent.")
    cancel.check()
    return wav_bytes(pcm)
