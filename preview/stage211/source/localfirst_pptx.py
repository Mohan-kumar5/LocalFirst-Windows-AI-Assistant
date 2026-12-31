"""Read-only bounded stored slide shape text, not a PowerPoint renderer."""
import io,json,os,re,stat,zipfile
from localfirst_policy import PolicyError,safe_path,sensitive
from localfirst_xlsx import MAX_ZIP,MAX_TOTAL,MAX_MEMBER,MAX_FILES,_xml,CT,REL

P="{http://schemas.openxmlformats.org/presentationml/2006/main}"
A="{http://schemas.openxmlformats.org/drawingml/2006/main}"
O="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RID="{"+O+"}id"
MAIN="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
SLIDE="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
ACTIVE=("vbaproject","macroenabled","activex","embeddings/","oleobject","customui/","altchunk","externalLink","vbaData")
MAX_SLIDES=8
MAX_LINES=8
MAX_TEXT=240

def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise PolicyError("Duplicate presentation request field")
        out[k]=v
    return out

def read_file(root,rel):
    if type(rel) is not str or not rel.lower().endswith(".pptx") or sensitive(rel):
        raise PolicyError("Choose a project-relative .pptx file")
    p=safe_path(root,rel)
    if re.search(r"(?i)(secret|credential|password|token|api[_-]?key)",p.name):
        raise PolicyError("Sensitive filename denied")
    info=p.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=MAX_ZIP:
        raise PolicyError("Presentation file or size refused")
    with p.open("rb") as f:
        opened=os.fstat(f.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1 or
              (opened.st_dev,opened.st_ino)!=(info.st_dev,info.st_ino) or safe_path(root,rel)!=p):
            raise PolicyError("Presentation file changed")
        raw=f.read(MAX_ZIP+1);after=os.fstat(f.fileno())
    if len(raw)!=opened.st_size or len(raw)>MAX_ZIP or (after.st_size,after.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns):
        raise PolicyError("Presentation file changed or exceeds limit")
    return raw

def part(z,name):
    try:return _xml(z,name)
    except PolicyError:raise PolicyError("Unsupported or invalid presentation XML") from None

def active_name(s):
    return any(x.casefold() in s.casefold() for x in ACTIVE)

def relationships(z,name):
    root=part(z,name)
    if root.tag!=REL+"Relationships":raise PolicyError("Invalid presentation relationships")
    result={}
    for e in root:
        rid=e.get("Id")
        if (e.tag!=REL+"Relationship" or not rid or rid in result or
                not e.get("Target") or e.get("TargetMode","Internal")!="Internal" or
                active_name(e.get("Type",""))):
            raise PolicyError("External, active or invalid presentation relationships refused")
        result[rid]=e
    return result

def package(z,continue_):
    infos=z.infolist()
    if not 1<=len(infos)<=MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:
        raise PolicyError("Presentation archive limits exceeded")
    names=set()
    for i in infos:
        if not continue_():raise PolicyError("Presentation preview stopped")
        name=i.filename;fold=name.casefold()
        if (not name or name.startswith("/") or "\\" in name or ":" in name or
                any(x in ("",".","..") for x in name.rstrip("/").split("/")) or fold in names or
                stat.S_ISLNK(i.external_attr>>16) or i.flag_bits&1 or
                i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or
                i.file_size>MAX_MEMBER or i.file_size>200*max(1,i.compress_size) or active_name(fold)):
            raise PolicyError("Unsupported, active or oversized presentation member")
        names.add(fold)
    content=part(z,"[Content_Types].xml")
    if content.tag!=CT+"Types":raise PolicyError("Invalid presentation content types")
    overrides={}
    for e in content:
        kind=e.get("ContentType","")
        if active_name(kind):raise PolicyError("Active presentation content refused")
        if e.tag==CT+"Override":
            path=e.get("PartName")
            if not path or path in overrides:raise PolicyError("Invalid content type override")
            overrides[path]=kind
    if overrides.get("/ppt/presentation.xml")!=MAIN:raise PolicyError("Only ordinary .pptx presentations supported")
    for i in infos:
        if not continue_():raise PolicyError("Presentation preview stopped")
        if i.filename.lower().endswith(".rels"):relationships(z,i.filename)
    main=[e for e in relationships(z,"_rels/.rels").values() if e.get("Type")==O+"/officeDocument"]
    if len(main)!=1 or main[0].get("Target") not in ("ppt/presentation.xml","/ppt/presentation.xml"):
        raise PolicyError("Unexpected main presentation relationship")
    return overrides

def ordered_slides(z,overrides):
    doc=part(z,"ppt/presentation.xml")
    listing=doc.find(P+"sldIdLst")
    if doc.tag!=P+"presentation" or listing is None:raise PolicyError("Unsupported presentation slide list")
    links=relationships(z,"ppt/_rels/presentation.xml.rels")
    if len(listing)>128:raise PolicyError("Presentation slide count exceeds limit")
    ids=set();rids=set();paths=set();ordered=[]
    for e in listing:
        sid=e.get("id");rid=e.get(RID)
        if e.tag!=P+"sldId" or not sid or sid in ids or not rid or rid in rids or rid not in links:
            raise PolicyError("Ambiguous presentation slide list")
        ids.add(sid);rids.add(rid);rel=links[rid];target=rel.get("Target","")
        # Accept only ordinary slide part paths, no URI resolution/external content.
        if rel.get("Type")!=O+"/slide" or not re.fullmatch(r"(?:slides/|/ppt/slides/)slide[1-9][0-9]{0,5}\.xml",target):
            raise PolicyError("Unsupported slide relationship")
        path=target[1:] if target.startswith("/") else "ppt/"+target
        if path in paths or overrides.get("/"+path)!=SLIDE or path not in z.namelist():
            raise PolicyError("Missing or ambiguous slide part")
        paths.add(path);ordered.append(path)
    return ordered

def shape_lines(shape):
    if shape.tag!=P+"sp":return []
    prop=shape.find(P+"nvSpPr/"+P+"cNvPr")
    if prop is None or prop.get("hidden","0") not in ("0","false"):return []
    # Only direct ordinary shape text; grouped shapes, tables, drawings, fields,
    # hyperlinks, alternate content and explicit hidden/no-fill runs omitted.
    body=shape.find(P+"txBody")
    if body is None or any(e.tag in (A+"fld",A+"hlinkClick",A+"hlinkMouseOver") for e in body.iter()):return []
    out=[]
    for paragraph in body.findall(A+"p"):
        if any(n.tag not in (A+"pPr",A+"r",A+"br",A+"endParaRPr") for n in paragraph):continue
        chunks=[];valid=True
        for r in paragraph:
            if r.tag==A+"br":chunks.append(" ");continue
            if r.tag!=A+"r":continue
            if any(n.tag not in (A+"rPr",A+"t") for n in r) or any(n.tag==A+"noFill" for n in r.iter()):
                valid=False;break
            texts=r.findall(A+"t")
            if len(texts)!=1:valid=False;break
            chunks.append(texts[0].text or "")
        if not valid:continue
        value=" ".join("".join(chunks).split())
        if sensitive(value):raise PolicyError("Potential sensitive presentation content denied")
        if value:out.append(value[:MAX_TEXT]+(" [truncated]" if len(value)>MAX_TEXT else ""))
        if len(out)>=MAX_LINES:break
    return out

def preview_pptx(root,arg,*,should_continue=lambda:True):
    try:req=json.loads(arg,object_pairs_hook=unique)
    except (ValueError,RecursionError):raise PolicyError('Use /pptx {"file":"slides.pptx"}') from None
    if type(req) is not dict or set(req)!={"file"}:raise PolicyError('Use /pptx {"file":"slides.pptx"}')
    if not should_continue():raise PolicyError("Presentation preview stopped")
    try:
        raw=read_file(root,req["file"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            overrides=package(z,should_continue)
            ordered=ordered_slides(z,overrides);out=[];count=0;omitted=0
            for index,path in enumerate(ordered,1):
                if not should_continue():raise PolicyError("Presentation preview stopped")
                slide=part(z,path)
                if slide.tag!=P+"sld":raise PolicyError("Unsupported slide document")
                show=slide.get("show","1")
                if show in ("0","false"):omitted+=1;continue
                if show not in ("1","true"):raise PolicyError("Unknown slide visibility")
                if count>=MAX_SLIDES:continue
                count+=1;tree=slide.find(P+"cSld/"+P+"spTree")
                if tree is None:raise PolicyError("Unsupported slide shape tree")
                lines=[]
                for shape in tree:
                    if not should_continue():raise PolicyError("Presentation preview stopped")
                    lines.extend(shape_lines(shape))
                    if len(lines)>=MAX_LINES:break
                out.append(f"Slide {index}:\n"+"\n".join(lines[:MAX_LINES] or ["(No supported direct shape text)"]))
            if not should_continue():raise PolicyError("Presentation preview stopped")
            result=(f"Stored ordinary slide shape text (not PowerPoint rendering; visual visibility/layout not verified). "
                    f"{count} previewed, {omitted} explicitly hidden slides omitted, {len(ordered)} total. "
                    "Up to 8 slides, 8 lines each, 240 characters per line. Notes, masters, comments, groups, tables, media, fields and unsupported shapes are not previewed.\n"
                    +"\n".join(out or ["No supported slides found."]))
            if sensitive(result):raise PolicyError("Potential sensitive presentation content denied")
            return result
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,OSError) as e:
        if isinstance(e,PolicyError):raise
        raise PolicyError("Invalid or unsupported presentation archive") from None
