"""Opt-in Windows.Media.Ocr via a fixed, isolated Windows PowerShell worker.
Image bytes only on stdin; no shell interpolation, arbitrary commands, paths,
temporary image files, credentials, provider calls or downloads.
"""
import base64, json, os, subprocess, threading, time
from pathlib import Path
from hover_local_ocr import OCRError

# Static program, never concatenated with a user prompt, image or path.
_SETUP=r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'No installed OCR language' }
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapPixelFormat,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapAlphaMode,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$asTask=@([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
 $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
 $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and
 $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})
if ($asTask.Count -ne 1) { throw 'WinRT task adapter unavailable' }
$null=[System.IO.WindowsRuntimeStreamExtensions]
"""
_PROBE="try {\n"+_SETUP+"\n[Console]::Write('READY')\n} catch { exit 2 }"
_READ="try {\n"+_SETUP+r"""
function Await-Local($operation,[Type]$type) {
 $task=$asTask[0].MakeGenericMethod($type).Invoke($null,@($operation))
 $task.GetAwaiter().GetResult()
}
$encoded=[Console]::In.ReadToEnd()
if ($encoded.Length -lt 4 -or $encoded.Length -gt 900000) { throw 'Invalid image length' }
$bytes=[Convert]::FromBase64String($encoded)
if ($bytes.Length -lt 4 -or $bytes[0] -ne 255 -or $bytes[1] -ne 216) { throw 'JPEG required' }
$memory=[System.IO.MemoryStream]::new([byte[]]$bytes)
$stream=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$bitmap=$null
try {
 $decoder=Await-Local ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
 if ($decoder.PixelWidth -lt 1 -or $decoder.PixelHeight -lt 1 -or
     $decoder.PixelWidth -gt 960 -or $decoder.PixelHeight -gt 960 -or
     $decoder.PixelWidth -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension -or
     $decoder.PixelHeight -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension) { throw 'Image bounds' }
 $bitmap=Await-Local ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,[Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)) ([Windows.Graphics.Imaging.SoftwareBitmap])
 $result=Await-Local ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
 $out=[Text.Encoding]::UTF8.GetBytes([string]$result.Text)
 if ($out.Length -gt 16000) { throw 'Output bounds' }
 [Console]::Write('OK:'+[Convert]::ToBase64String($out))
} finally {
 if ($null -ne $bitmap) { $bitmap.Dispose() }
 $stream.Dispose()
 $memory.Dispose()
}
} catch { exit 2 }
"""

# OcrWord.BoundingRect refers to top-left image pixels only at TextAngle 0.
# Preserve plain text but withhold geometry for rotated, absent or excessive
# line layouts. The Python boundary validates each union again.
_READ_LAYOUT=_READ.replace("[Console]::Write('OK:'+[Convert]::ToBase64String($out))",r"""
 $lines=@()
 if ($null -ne $result.TextAngle -and [double]$result.TextAngle -eq 0) {
   foreach ($line in $result.Lines) {
     if ($lines.Count -ge 64) { $lines=@(); break }
     $boxes=@($line.Words | ForEach-Object { $_.BoundingRect })
     $text=[string]$line.Text
     if ($boxes.Count -eq 0 -or $boxes.Count -gt 128 -or $text.Length -gt 256 -or -not $text.Trim()) { $lines=@(); break }
     $l=[double]::PositiveInfinity; $t=$l; $r=[double]::NegativeInfinity; $b=$r
     foreach ($rect in $boxes) {
       if ($rect.X -lt 0 -or $rect.Y -lt 0 -or $rect.Width -le 0 -or $rect.Height -le 0 -or
           $rect.X+$rect.Width -gt $decoder.PixelWidth -or $rect.Y+$rect.Height -gt $decoder.PixelHeight) { throw 'Invalid word geometry' }
       $l=[Math]::Min($l,[double]$rect.X); $t=[Math]::Min($t,[double]$rect.Y)
       $r=[Math]::Max($r,[double]($rect.X+$rect.Width)); $b=[Math]::Max($b,[double]($rect.Y+$rect.Height))
     }
     $lines+=@{text=$text;box=@($l,$t,$r,$b)}
   }
 }
 $layout=@{text=[string]$result.Text;lines=@($lines)}
 $payload=[Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $layout -Compress -Depth 5))
 if ($payload.Length -gt 16000) { throw 'Layout output bounds' }
 [Console]::Write('OK:'+[Convert]::ToBase64String($payload))
""")

class OCRCleanupError(OCRError):pass

def jpeg_dimensions(raw):
    """Bound JPEG SOF dimensions before native decoder; no image decoding."""
    if len(raw)<4 or raw[:2]!=b"\xff\xd8":raise ValueError("JPEG required")
    i=2
    while i<len(raw):
        if raw[i]!=255:raise ValueError("JPEG marker")
        while i<len(raw) and raw[i]==255:i+=1
        if i>=len(raw):break
        marker=raw[i];i+=1
        if marker in (0xd9,0xda):break
        if marker in (0xd8,0x01) or 0xd0<=marker<=0xd7:continue
        if i+2>len(raw):break
        size=int.from_bytes(raw[i:i+2],"big")
        if size<2 or i+size>len(raw):raise ValueError("JPEG segment")
        if marker in (0xc0,0xc1,0xc2):
            if size<8:raise ValueError("JPEG SOF")
            h=int.from_bytes(raw[i+3:i+5],"big");w=int.from_bytes(raw[i+5:i+7],"big")
            if not 1<=w<=960 or not 1<=h<=960:raise ValueError("JPEG bounds")
            return w,h
        i+=size
    raise ValueError("JPEG dimensions unavailable")

def _system_worker():
    if os.name!='nt':return None
    # OS-owned Windows directory from kernel32, not environment or user path.
    try:
        import ctypes
        buf=ctypes.create_unicode_buffer(32768)
        n=ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf))
        if not 0<n<len(buf):return None
        path=Path(buf.value)/'WindowsPowerShell'/'v1.0'/'powershell.exe'
        if not path.is_absolute() or not path.is_file() or path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:return None
        return path
    except Exception:return None

def _command(exe,script):
    if script not in (_PROBE,_READ,_READ_LAYOUT):raise OCRError('Invalid fixed OCR worker.')
    return [str(exe),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',
            base64.b64encode(script.encode('utf-16le')).decode('ascii')]

def _run(exe,script,data,active,*,timeout=5,popen=subprocess.Popen):
    if not active():raise OCRError('Windows OCR stopped.')
    p=None
    try:
        p=popen(_command(exe,script),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
               shell=False,cwd=str(exe.parent),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        end=time.monotonic()+timeout;first=True
        while active() and time.monotonic()<end:
            try:
                out,_=p.communicate(data if first else None,timeout=.1)
                if p.returncode!=0 or not active() or len(out)>22000:raise OCRError('Windows OCR failed or stopped.')
                return out
            except subprocess.TimeoutExpired:first=False
        raise OCRError('Windows OCR cancelled or timed out.')
    except OCRError:raise
    except Exception:raise OCRError('Windows OCR worker unavailable.') from None
    finally:
        if p is not None and p.poll() is None:
            try:
                p.kill();p.communicate(timeout=1)
                if p.poll() is None:raise OCRCleanupError('Windows OCR cleanup unconfirmed.')
            except Exception:raise OCRCleanupError('Windows OCR cleanup unconfirmed.') from None

class WindowsOCR:
    engine_name="windows_media_ocr"
    layout_supported=True
    def __init__(self,*,_exe=None,_runner=_run):
        self.exe=_exe if _exe is not None else _system_worker()
        self.runner=_runner;self.lock=threading.Lock();self.available=False;self.cleanup_unconfirmed=False
    def probe(self,active=lambda:True):
        if self.exe is None or self.cleanup_unconfirmed or not active():return False
        try:self.available=self.runner(self.exe,_PROBE,b'',active)==b'READY' and active()
        except OCRCleanupError:self.available=False;self.cleanup_unconfirmed=True
        except OCRError:self.available=False
        return self.available
    def ready(self):return self.available
    def read(self,encoded,active):
        return self._recognize(encoded,active,layout=False)
    def read_layout(self,encoded,active):
        return self._recognize(encoded,active,layout=True)
    def _recognize(self,encoded,active,*,layout):
        if not self.ready() or not active():raise OCRError('Windows OCR unavailable or stopped.')
        if not isinstance(encoded,str) or not 0<len(encoded)<=900000:raise OCRError('Invalid screen frame.')
        try:
            raw=base64.b64decode(encoded,validate=True)
            width,height=jpeg_dimensions(raw)
        except Exception:raise OCRError('Invalid JPEG frame.') from None
        if not self.lock.acquire(False):raise OCRError('Windows OCR is busy.')
        try:
            out=self.runner(self.exe,_READ_LAYOUT if layout else _READ,encoded.encode('ascii'),active)
            if not active() or not out.startswith(b'OK:') or len(out)>22000:raise OCRError('Windows OCR failed or stopped.')
            text=base64.b64decode(out[3:],validate=True)
            if len(text)>16000:raise OCRError('Windows OCR output exceeded limit.')
            decoded=text.decode('utf-8','strict')
            if layout:
                from hover_ocr_geometry import validate_lines
                obj=json.loads(decoded)
                if type(obj) is not dict or set(obj)!={'text','lines'} or type(obj['text']) is not str or len(obj['text'].encode('utf-8'))>16000:
                    raise OCRError('Invalid Windows OCR layout.')
                return obj['text'].strip(),width,height,validate_lines(obj['lines'],width,height)
            return decoded.strip()
        except OCRCleanupError:
            self.available=False;self.cleanup_unconfirmed=True
            raise
        except OCRError:raise
        except Exception:raise OCRError('Windows OCR returned invalid text.') from None
        finally:self.lock.release()
