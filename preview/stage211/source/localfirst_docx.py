"""Conservative local-only plain body paragraph preview, not a Word renderer."""
import io
import json
import os
import re
import stat
import zipfile
from localfirst_policy import PolicyError,safe_path,sensitive
from localfirst_xlsx import MAX_ZIP,MAX_TOTAL,MAX_MEMBER,MAX_FILES,_xml,CT,REL

W="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OFFICE="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
MAX_PARAGRAPHS=12
MAX_TEXT=240
HIDE={W+"vanish",W+"webHidden",W+"specVanish"}
SKIP={W+x for x in ("ins","del","moveFrom","moveTo","sdt","hyperlink","drawing","pict","object","altChunk","commentRangeStart","commentRangeEnd","commentReference","footnoteReference","endnoteReference","fldSimple")}
FIELD={W+x for x in ("fldChar","instrText","delInstrText")}
ACTIVE=("vbaproject","macroenabled","activex","embeddings/","oleobject","customui/","altchunk","afchunk")

def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise PolicyError("Duplicate document request field")
        d[k]=v
    return d

def _read(root,rel):
    if type(rel) is not str or not rel.lower().endswith(".docx") or sensitive(rel):
        raise PolicyError("Choose a project-relative .docx file")
    p=safe_path(root,rel)
    if re.search(r"(?i)(secret|credential|password|token|api[_-]?key)",p.name):
        raise PolicyError("Sensitive filename denied")
    info=p.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=MAX_ZIP:
        raise PolicyError("Document file or size refused")
    with p.open("rb") as f:
        opened=os.fstat(f.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1 or
            (opened.st_dev,opened.st_ino)!=(info.st_dev,info.st_ino) or safe_path(root,rel)!=p):
            raise PolicyError("Document file changed")
        raw=f.read(MAX_ZIP+1);after=os.fstat(f.fileno())
    if len(raw)!=opened.st_size or len(raw)>MAX_ZIP or (after.st_size,after.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns):
        raise PolicyError("Document file changed or exceeds limit")
    return raw

def _part(z,name):
    try:return _xml(z,name)
    except PolicyError:raise PolicyError("Unsupported or invalid document XML") from None

def _package(z,active):
    infos=z.infolist()
    if not 1<=len(infos)<=MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:
        raise PolicyError("Document archive limits exceeded")
    names=set()
    for i in infos:
        if not active():raise PolicyError("Document preview stopped")
        name=i.filename;fold=name.casefold();parts=name.rstrip("/").split("/")
        if (not name or name.startswith("/") or "\\" in name or ":" in name or
            any(x in ("",".","..") for x in parts) or fold in names or stat.S_ISLNK(i.external_attr>>16)
            or i.flag_bits&1 or i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
            or i.file_size>MAX_MEMBER or i.file_size>200*max(1,i.compress_size) or any(x in fold for x in ACTIVE)):
            raise PolicyError("Unsupported, active or oversized document member")
        names.add(fold)
    content=_part(z,"[Content_Types].xml")
    if content.tag!=CT+"Types" or not any(e.get("PartName")=="/word/document.xml" and
        e.get("ContentType")=="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml" for e in content):
        raise PolicyError("Only ordinary .docx documents supported")
    for e in content:
        if any(x in e.get("ContentType","").casefold() for x in ACTIVE):raise PolicyError("Active document refused")
    for i in infos:
        if not active():raise PolicyError("Document preview stopped")
        if i.filename.lower().endswith(".rels"):
            node=_part(z,i.filename)
            if node.tag!=REL+"Relationships":raise PolicyError("Invalid document relationships")
            ids=set()
            for e in node:
                rid=e.get("Id")
                if e.tag!=REL+"Relationship" or not rid or rid in ids or e.get("TargetMode","Internal")!="Internal":
                    raise PolicyError("External or invalid document relationships refused")
                ids.add(rid)
                if any(x in e.get("Type","").casefold() for x in ACTIVE):raise PolicyError("Active document relationship refused")
    links=_part(z,"_rels/.rels")
    main=[e for e in links if e.get("Type")==OFFICE]
    if len(main)!=1 or main[0].get("Target") not in ("word/document.xml","/word/document.xml"):
        raise PolicyError("Unexpected main document relationship")

def _has_hidden(node):
    # Conservatively skip even explicit false/toggle hidden properties.
    return any(e.tag in HIDE for e in node.iter())

def _styles(z):
    if "word/styles.xml" not in z.namelist():return {},None,None
    doc=_part(z,"word/styles.xml")
    if doc.tag!=W+"styles":raise PolicyError("Invalid document styles")
    defaults=doc.find(W+"docDefaults")
    if defaults is not None and _has_hidden(defaults):raise PolicyError("Hidden default document formatting")
    styles={};para=None;char=None
    for x in doc.findall(W+"style"):
        key=x.get(W+"styleId")
        if not key or key in styles or len(styles)>=512:raise PolicyError("Unsupported document style list")
        styles[key]=x
        if x.get(W+"default") in ("1","true"):
            typ=x.get(W+"type")
            if typ=="paragraph":
                if para is not None:raise PolicyError("Ambiguous default paragraph style")
                para=key
            if typ=="character":
                if char is not None:raise PolicyError("Ambiguous default character style")
                char=key
    return styles,para,char

def _style_visible(key,styles):
    visited=set()
    while key is not None:
        if key in visited or key not in styles or len(visited)>32:return False
        visited.add(key)
        node=styles[key]
        if _has_hidden(node):return False
        parent=node.find(W+"basedOn")
        key=parent.get(W+"val","") if parent is not None else None
    return True

def _paragraph(p,styles,para,char):
    if any(e.tag in SKIP for e in p.iter()) or _has_hidden(p):return None
    # Only direct plain runs. Conditional/unknown body wrappers omitted.
    prop=p.find(W+"pPr")
    sty=prop.find(W+"pStyle") if prop is not None else None
    if not _style_visible(sty.get(W+"val","") if sty is not None else para,styles):return None
    if any(x.tag not in (W+"r",W+"pPr",W+"bookmarkStart",W+"bookmarkEnd",W+"proofErr") for x in p):return None
    chunks=[]
    for r in p.findall(W+"r"):
        rp=r.find(W+"rPr")
        rs=rp.find(W+"rStyle") if rp is not None else None
        if not _style_visible(rs.get(W+"val","") if rs is not None else char,styles):return None
        for n in r:
            if n.tag==W+"t":chunks.append(n.text or "")
            elif n.tag in (W+"tab",W+"br",W+"cr"):chunks.append(" ")
            elif n.tag!=W+"rPr":return None
    value=" ".join("".join(chunks).split())
    if sensitive(value):raise PolicyError("Potential sensitive document content denied")
    if not value:return None
    return value[:MAX_TEXT]+(" [truncated]" if len(value)>MAX_TEXT else "")

def preview_docx(root,arg,*,should_continue=lambda:True):
    try:req=json.loads(arg,object_pairs_hook=_unique)
    except (ValueError,RecursionError):raise PolicyError('Use /docx {"file":"report.docx"}') from None
    if type(req) is not dict or set(req)!={"file"}:raise PolicyError('Use /docx {"file":"report.docx"}')
    if not should_continue():raise PolicyError("Document preview stopped")
    try:
        raw=_read(root,req["file"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            _package(z,should_continue)
            doc=_part(z,"word/document.xml")
            body=doc.find(W+"body")
            if doc.tag!=W+"document" or body is None:raise PolicyError("Unsupported document body")
            # Complex fields can span paragraphs; avoid exposing field results.
            if any(e.tag in FIELD for e in body.iter()):raise PolicyError("Complex body fields refused")
            styles,para,char=_styles(z)
            out=[]
            for idx,p in enumerate(body,1):
                if not should_continue():raise PolicyError("Document preview stopped")
                if p.tag!=W+"p":continue
                value=_paragraph(p,styles,para,char)
                if value:
                    out.append(f"Body block {idx}: "+value)
                    if len(out)>=MAX_PARAGRAPHS:break
            if not should_continue():raise PolicyError("Document preview stopped")
            result="Plain body paragraph preview (not Word rendering). Tables, fields, revisions, comments, headers, drawings and unsupported/hidden formatting omitted or refused. Up to 12 paragraphs, 240 characters each.\n"+"\n".join(out or ["No supported plain paragraphs found."])
            if sensitive(result):raise PolicyError("Potential sensitive document content denied")
            return result
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,OSError) as e:
        if isinstance(e,PolicyError):raise
        raise PolicyError("Invalid or unsupported document archive") from None
