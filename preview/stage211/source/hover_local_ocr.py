"""Explicit local OCR; no model, upload, disk image or shell."""
import base64, hashlib, io, os, subprocess, threading, time
from importlib.util import find_spec
from pathlib import Path

class OCRError(RuntimeError):pass

class LocalOCR:
    engine_name="local_tesseract"
    layout_supported=True
    def __init__(self,exe=None,sha=None):
        self.exe=Path(exe) if exe else None;self.sha=sha;self.lock=threading.Lock()
    @classmethod
    def windows(cls,sha):
        if os.name!='nt':raise OCRError('Windows OCR configuration requires Windows.')
        return cls(Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Tesseract-OCR'/'tesseract.exe',sha)
    def ready(self):
        try:
            if find_spec('PIL') is None:return False
            if os.name=='nt' and self.exe:
                data=self.exe.parent/'tessdata'/'eng.traineddata'
                if not data.is_file() or data.is_symlink() or getattr(data.lstat(),'st_file_attributes',0)&0x400:return False
            return bool(self.exe and self.exe.is_absolute() and self.exe.is_file() and not self.exe.is_symlink()
                and not getattr(self.exe.lstat(),'st_file_attributes',0)&0x400 and self.exe.stat().st_nlink==1
                and self.exe.stat().st_size<=30_000_000 and hashlib.sha256(self.exe.read_bytes()).hexdigest()==self.sha)
        except OSError:return False
    def read(self,encoded,active):
        return self._recognize(encoded,active,layout=False)
    def read_layout(self,encoded,active):
        return self._recognize(encoded,active,layout=True)
    def _recognize(self,encoded,active,*,layout):
        if not active() or not self.ready():raise OCRError('Reviewed local OCR unavailable or stopped.')
        if not isinstance(encoded,str) or not 0<len(encoded)<=900000:raise OCRError('Invalid screen frame.')
        if not self.lock.acquire(False):raise OCRError('Local OCR is busy.')
        proc=None
        try:
            from PIL import Image
            raw=base64.b64decode(encoded,validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format!='JPEG' or not 1<=im.width<=960 or not 1<=im.height<=960:raise OCRError('Invalid bounded JPEG frame.')
                width,height=im.size;im.load();buffer=io.BytesIO();im.convert('RGB').save(buffer,format='PNG')
            if not active() or not self.ready():raise OCRError('Local OCR stopped or changed.')
            # No user-controlled executable, switches, language or file path.
            proc=subprocess.Popen([str(self.exe),'stdin','stdout','-l','eng','--psm','6']+(['tsv'] if layout else []),
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,shell=False,cwd=str(self.exe.parent),
                env={**os.environ,'OMP_THREAD_LIMIT':'1','OMP_NUM_THREADS':'1'})
            end=time.monotonic()+5
            first=True
            while active() and time.monotonic()<end:
                try:
                    out,_=proc.communicate(buffer.getvalue() if first else None,timeout=.1)
                    if proc.returncode!=0 or len(out)>(64000 if layout else 16000) or not active():raise OCRError('Local OCR failed, stopped or exceeded output limit.')
                    text=out.decode('utf-8','strict')
                    if layout:
                        from hover_ocr_geometry import parse_tsv
                        text,lines=parse_tsv(text,width,height)
                        return text,width,height,lines
                    return text.strip()
                except subprocess.TimeoutExpired:first=False
            raise OCRError('Local OCR cancelled or timed out.')
        except OCRError:raise
        except Exception:raise OCRError('Local OCR could not read this frame.') from None
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill();proc.communicate()
            self.lock.release()
