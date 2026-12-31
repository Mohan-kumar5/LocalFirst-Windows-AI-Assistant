"""Fixed isolated parser process, stdin bytes only; POSIX resource bounds.
No paths, credentials, rendering, application launch, or network operations.
"""
import sys,io,json

MAX_FILE=2_000_000
MAX_PAGES=32
MAX_PREVIEW=5
MAX_CHARS=1000
MAX_OBJECTS=4000
VERSION="6.21.4"
DENIED={"/AA","/OpenAction","/JavaScript","/JS","/Launch","/URI","/GoToR",
        "/EmbeddedFiles","/EmbeddedFile","/EF","/RichMedia","/AcroForm","/XFA",
        "/Annots","/Action","/SubmitForm","/ImportData","/Sound","/Movie",
        "/Collection","/Filespec","/OCProperties","/OC","/A"}

def restrict():
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(512*1024**2,512*1024**2))
    resource.setrlimit(resource.RLIMIT_CPU,(3,3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(0,0))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))

def inspect_document(raw):
    import pypdf
    from pypdf import PdfReader,filters
    from pypdf.generic import DictionaryObject,ArrayObject,IndirectObject,StreamObject
    if pypdf.__version__!=VERSION:raise ValueError("Parser version unavailable")
    for name in ("ZLIB_MAX_OUTPUT_LENGTH","ZLIB_MAX_RECOVERY_INPUT_LENGTH","MAX_DECLARED_STREAM_LENGTH",
                 "MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH","FLATE_MAX_BUFFER_SIZE"):
        setattr(filters,name,min(getattr(filters,name),8_000_000))
    if not raw.startswith(b"%PDF-") or len(raw)>MAX_FILE:raise ValueError("Unsupported PDF bytes")
    reader=PdfReader(io.BytesIO(raw),strict=True,root_object_recovery_limit=0,xref_stream_maximum_entries=MAX_OBJECTS)
    if reader.is_encrypted:raise ValueError("Encrypted PDF refused")
    # Inspect reachable syntax, never resolve links or external files.
    # Every dictionary/indirect reference is bounded; no recursive graph walk.
    pending=[reader.trailer];seen=set();objects=0
    while pending:
        value=pending.pop()
        objects+=1
        if objects>MAX_OBJECTS:raise ValueError("PDF object limit")
        if isinstance(value,IndirectObject):
            key=(value.idnum,value.generation)
            if key in seen:continue
            seen.add(key);pending.append(value.get_object())
        elif isinstance(value,DictionaryObject):
            if any(str(k) in DENIED for k in value.keys()):raise ValueError("Active/interactive PDF refused")
            if str(value.get("/Type","")) in DENIED or str(value.get("/Subtype","")) in DENIED:
                raise ValueError("Active PDF object refused")
            if isinstance(value,StreamObject):
                # No form XObjects, complex filters, or external stream inputs.
                if any(k in value for k in ("/F","/FFilter","/FDecodeParms")) or str(value.get("/Subtype",""))=="/Form":
                    raise ValueError("Unsupported stream")
                filt=value.get("/Filter")
                if filt is not None and str(filt)!="/FlateDecode":raise ValueError("Unsupported stream filter")
                if "/DecodeParms" in value:raise ValueError("Unsupported filter parameters")
            pending.extend(v for v in value.values())
        elif isinstance(value,ArrayObject):
            pending.extend(list(value))
        if len(pending)>MAX_OBJECTS:raise ValueError("PDF object queue limit")
    pages=len(reader.pages)
    if not 1<=pages<=MAX_PAGES:raise ValueError("Unsupported page count")
    result=[]
    for index in range(min(pages,MAX_PREVIEW)):
        page=reader.pages[index]
        text=" ".join(page.extract_text().split())
        # Parent independently validates returned shape and checks secrets. Do
        # not truncate before checking: return bounded full extracted page text
        # for parent screening; huge text refused rather than partially leaked.
        if len(text)>12_000:raise ValueError("Page text exceeds inspection limit")
        result.append(text)
    return {"ok":True,"pages":pages,"text":result}

def main():
    try:
        restrict()
        raw=sys.stdin.buffer.read(MAX_FILE+1)
        result=inspect_document(raw)
    except Exception:
        result={"ok":False}
    sys.stdout.write(json.dumps(result,ensure_ascii=True,separators=(",",":")))

if __name__=="__main__":main()
