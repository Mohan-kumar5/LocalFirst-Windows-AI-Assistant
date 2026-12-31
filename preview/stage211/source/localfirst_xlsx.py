"""Strict bounded read-only OOXML spreadsheet preview, standard library only.
No extraction to disk, formulas, cached formula values, macros, external
links, model calls or network. Conservative subset rather than Excel engine.
"""
import io
import json
import os
import re
import stat
import zipfile
from xml.etree import ElementTree as ET
from pathlib import Path
from localfirst_policy import PolicyError,safe_path,sensitive

NS="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL="{http://schemas.openxmlformats.org/package/2006/relationships}"
RID="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
CT="{http://schemas.openxmlformats.org/package/2006/content-types}"
MAX_ZIP=2_000_000
MAX_TOTAL=8_000_000
MAX_MEMBER=1_000_000
MAX_FILES=256
MAX_ROWS=10
MAX_COLS=12

def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise PolicyError("Duplicate spreadsheet request field")
        d[k]=v
    return d

def _file(root,rel):
    if type(rel) is not str or not rel.lower().endswith(".xlsx") or sensitive(rel):
        raise PolicyError("Choose a project-relative .xlsx file")
    p=safe_path(root,rel)
    if re.search(r"(?i)(secret|credential|password|token|api[_-]?key)",p.name):
        raise PolicyError("Sensitive filename denied")
    info=p.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=MAX_ZIP:
        raise PolicyError("Spreadsheet file or size refused")
    with p.open("rb") as f:
        opened=os.fstat(f.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1 or
            (opened.st_dev,opened.st_ino)!=(info.st_dev,info.st_ino) or safe_path(root,rel)!=p):
            raise PolicyError("Spreadsheet file changed")
        raw=f.read(MAX_ZIP+1)
        after=os.fstat(f.fileno())
    if len(raw)!=opened.st_size or len(raw)>MAX_ZIP or (after.st_size,after.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns):
        raise PolicyError("Spreadsheet file changed or exceeds limit")
    return raw

def _xml(z,name):
    try:
        raw=z.read(name)
        if len(raw)>MAX_MEMBER:raise PolicyError("Spreadsheet XML too large")
        text=raw.decode("utf-8-sig")
        if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise PolicyError("Unsupported spreadsheet XML")
        node=ET.fromstring(text)
        if sum(1 for _ in node.iter())>25000:raise PolicyError("Spreadsheet XML too complex")
        return node
    except (ET.ParseError,UnicodeError,KeyError,zipfile.BadZipFile,RuntimeError,ValueError) as exc:
        if isinstance(exc,PolicyError):raise
        raise PolicyError("Invalid spreadsheet package") from None

def _check_package(z,available):
    infos=z.infolist()
    if not 1<=len(infos)<=MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:
        raise PolicyError("Spreadsheet archive limits exceeded")
    names=set()
    for i in infos:
        if not available():raise PolicyError("Spreadsheet preview stopped")
        name=i.filename;fold=name.casefold();parts=name.rstrip("/").split("/")
        mode=i.external_attr>>16
        if (not name or name.startswith("/") or "\\" in name or ":" in name or any(p in ("",".","..") for p in parts)
            or fold in names or stat.S_ISLNK(mode) or i.flag_bits&1 or i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
            or i.file_size>MAX_MEMBER or i.file_size>200*max(1,i.compress_size)):
            raise PolicyError("Unsupported or oversized spreadsheet member")
        names.add(fold)
        if any(x in fold for x in ("vbaproject","macrosheet","externallink","connections.xml","activex","embeddings/","oleobject","customui/","querytable")):
            raise PolicyError("Active or external workbook content refused")
    content=_xml(z,"[Content_Types].xml")
    if content.tag!=CT+"Types":raise PolicyError("Unsupported workbook content types")
    for e in content:
        kind=e.get("ContentType","").casefold()
        if any(x in kind for x in ("macroenabled","vbaproject","macrosheet","activex","oleobject","externallink","querytable")):
            raise PolicyError("Active or external workbook content refused")
    if not any(e.get("PartName")=="/xl/workbook.xml" and e.get("ContentType")=="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml" for e in content):
        raise PolicyError("Only ordinary .xlsx workbooks supported")
    for i in infos:
        if not available():raise PolicyError("Spreadsheet preview stopped")
        if i.filename.lower().endswith(".rels"):
            root=_xml(z,i.filename)
            if root.tag!=REL+"Relationships":raise PolicyError("Unsupported relationship document")
            for e in root:
                if e.tag!=REL+"Relationship" or e.get("TargetMode","Internal")!="Internal":
                    raise PolicyError("External workbook links refused")

def _sheet_path(z,requested):
    doc=_xml(z,"xl/workbook.xml")
    sheets=doc.find(NS+"sheets")
    if doc.tag!=NS+"workbook" or sheets is None or not 1<=len(sheets)<=64:
        raise PolicyError("Unsupported workbook sheet list")
    visible=[s for s in sheets if s.tag==NS+"sheet" and s.get("state","visible")=="visible"]
    if not 1<=requested<=len(visible):raise PolicyError("Choose an available visible sheet number")
    sheet=visible[requested-1];name=sheet.get("name","");rid=sheet.get(RID)
    if not name or len(name)>80 or sensitive(name) or not rid:raise PolicyError("Unsupported sheet identity")
    rels=_xml(z,"xl/_rels/workbook.xml.rels")
    matches=[e for e in rels if e.get("Id")==rid]
    if len(matches)!=1 or matches[0].get("Type")!="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet":
        raise PolicyError("Selected sheet is not an ordinary worksheet")
    target=matches[0].get("Target","")
    if target.startswith("/xl/"):path=target[1:]
    elif target.startswith("worksheets/"):path="xl/"+target
    else:raise PolicyError("Unexpected worksheet location")
    if not re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml",path):raise PolicyError("Unexpected worksheet location")
    return name,path,len(visible)

def _column(ref):
    m=re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})",ref)
    if not m:raise PolicyError("Unsupported cell reference")
    n=0
    for c in m.group(1):n=n*26+ord(c)-64
    if n>16384 or int(m.group(2))>1048576:raise PolicyError("Cell reference out of bounds")
    return n,int(m.group(2))

def _text(node):
    return "".join(t.text or "" for t in node.iter(NS+"t"))

def _clip(value):
    if sensitive(value):raise PolicyError("Potential sensitive spreadsheet content denied")
    return value if len(value)<=100 else value[:100]+" [truncated]"

def preview_xlsx(root,arg,*,should_continue=lambda:True):
    try:request=json.loads(arg,object_pairs_hook=_unique)
    except (ValueError,RecursionError):raise PolicyError('Use /xlsx {"file":"report.xlsx","sheet":1}') from None
    if type(request) is not dict or set(request)!={"file","sheet"} or type(request["sheet"]) is not int or not 1<=request["sheet"]<=64:
        raise PolicyError('Use /xlsx {"file":"report.xlsx","sheet":1} with visible sheet number')
    raw=_file(root,request["file"])
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            _check_package(z,should_continue)
            name,path,visible_count=_sheet_path(z,request["sheet"])
            doc=_xml(z,path)
            if doc.tag!=NS+"worksheet":raise PolicyError("Unsupported worksheet")
            hidden=set()
            for c in doc.findall(NS+"cols/"+NS+"col"):
                if c.get("hidden") in ("1","true"):
                    try:lo,hi=int(c.get("min","")),int(c.get("max",""))
                    except ValueError:raise PolicyError("Invalid hidden columns") from None
                    if not 1<=lo<=hi<=16384:raise PolicyError("Invalid hidden columns")
                    hidden.update(range(lo,min(hi,MAX_COLS)+1))
            shared=None;rows=[];last_row=0;formulas=0
            for row in doc.findall(NS+"sheetData/"+NS+"row"):
                if not should_continue():raise PolicyError("Spreadsheet preview stopped")
                if row.get("hidden") in ("1","true"):continue
                try:r=int(row.get("r",""))
                except ValueError:raise PolicyError("Invalid sheet row") from None
                if not last_row<r<=1048576:raise PolicyError("Invalid sheet row order")
                last_row=r;cells={}
                for cell in row.findall(NS+"c"):
                    col,reference_row=_column(cell.get("r",""))
                    if reference_row!=r:raise PolicyError("Invalid cell row reference")
                    if col>MAX_COLS or col in hidden:continue
                    if col in cells:raise PolicyError("Duplicate cell reference")
                    v=cell.findtext(NS+"v","");kind=cell.get("t","n")
                    if cell.find(NS+"f") is not None:
                        v="[formula not evaluated]";formulas+=1
                    elif kind=="s":
                        if shared is None:
                            shared_doc=_xml(z,"xl/sharedStrings.xml")
                            if shared_doc.tag!=NS+"sst":raise PolicyError("Invalid shared strings")
                            shared=[_text(si) for si in shared_doc.findall(NS+"si")]
                        if not re.fullmatch(r"[0-9]{1,7}",v) or int(v)>=len(shared):
                            raise PolicyError("Invalid shared string index")
                        v=shared[int(v)]
                    elif kind=="inlineStr":
                        inline=cell.find(NS+"is")
                        v=_text(inline) if inline is not None else ""
                    elif kind not in ("n","b","e","d","str"):raise PolicyError("Unsupported cell type")
                    cells[col]=_clip(v)
                if cells:
                    rows.append((r,cells))
                    if len(rows)>=MAX_ROWS:break
            if not should_continue():raise PolicyError("Spreadsheet preview stopped")
            lines=[f"Visible sheet {request['sheet']} of {visible_count}: "+_clip(name),
                   "Stored cell values only; no formatting, date conversion or formula evaluation.",
                   f"Preview: up to {MAX_ROWS} visible rows and columns A–L; hidden rows/columns omitted."]
            for r,cells in rows:
                lines.append(f"Row {r}: "+json.dumps({chr(64+c):v for c,v in sorted(cells.items())},ensure_ascii=False))
            lines.append(f"Formula cells withheld in preview: {formulas}.")
            result="\n".join(lines)
            if sensitive(result):raise PolicyError("Potential sensitive spreadsheet content denied")
            return result
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,OSError) as exc:
        if isinstance(exc,PolicyError):raise
        raise PolicyError("Invalid or unsupported spreadsheet archive") from None
