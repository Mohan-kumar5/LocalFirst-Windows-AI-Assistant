"""Strict bounded line locations from local OCR data (never from a model)."""
import hashlib
import math
from hover_local_ocr import OCRError

MAX_LINES=64
MAX_LINE_TEXT=256
TSV_HEADER="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def validate_lines(lines,width,height):
    """Return canonical integer pixel bounds or refuse the entire layout."""
    if type(width) is not int or type(height) is not int or not 1<=width<=960 or not 1<=height<=960:
        raise OCRError('Invalid OCR image bounds.')
    if type(lines) is not list or len(lines)>MAX_LINES:
        raise OCRError('OCR line layout exceeds bounds.')
    result=[]
    for item in lines:
        if type(item) is not dict or set(item)!={'text','box'}:
            raise OCRError('Invalid OCR line.')
        text,box=item['text'],item['box']
        if (type(text) is not str or not text.strip() or len(text)>MAX_LINE_TEXT or
            any(ord(c)<32 or ord(c)==127 for c in text) or type(box) is not list or len(box)!=4):
            raise OCRError('Invalid OCR line text or bounds.')
        if any(type(n) not in (float,int) or not -960<=n<=960 or not math.isfinite(n) for n in box):
            raise OCRError('Invalid OCR geometry.')
        l,t,r,b=box
        if not 0<=l<r<=width or not 0<=t<b<=height:
            raise OCRError('OCR geometry lies outside image.')
        result.append({'text':text,'box':[math.floor(l),math.floor(t),math.ceil(r),math.ceil(b)]})
    return result


def parse_tsv(text,width,height):
    """Tesseract level 5 word rows grouped by original page/block/paragraph/line."""
    if type(text) is not str or len(text.encode('utf-8'))>64000:
        raise OCRError('OCR layout output exceeds limit.')
    rows=text.splitlines()
    if not rows or rows[0]!=TSV_HEADER or len(rows)>1600:
        raise OCRError('Invalid OCR TSV.')
    groups={}
    for row in rows[1:]:
        fields=row.split('\t',11)
        if len(fields)!=12 or fields[0] not in {'1','2','3','4','5'}:
            raise OCRError('Invalid OCR TSV row.')
        if fields[0]!='5':continue
        try:
            nums=[int(n) for n in fields[1:10]]
            page,block,para,line,word,x,y,w,h=nums
            if not (page==1 and all(1<=v<=1600 for v in (block,para,line,word))):
                raise ValueError()
            text=fields[11].strip()
            if not text:continue
            # Validate individual recognized word before taking the line union.
            v=validate_lines([{'text':text,'box':[x,y,x+w,y+h]}],width,height)[0]
        except (ValueError,OCRError) as exc:raise OCRError('Invalid OCR word geometry.') from exc
        key=(page,block,para,line)
        if key not in groups:groups[key]=[]
        if len(groups[key])>=128:raise OCRError('OCR line exceeds word limit.')
        if groups[key] and word<=groups[key][-1][0]:raise OCRError('Invalid OCR word order.')
        groups[key].append((word,v))
    lines=[]
    for words in groups.values():
        b=[v['box'] for _,v in words]
        lines.append({'text':' '.join(v['text'] for _,v in words),'box':[min(x[0] for x in b),min(x[1] for x in b),max(x[2] for x in b),max(x[3] for x in b)]})
    lines=validate_lines(lines,width,height)
    result='\n'.join(x['text'] for x in lines)
    if len(result.encode('utf-8'))>16000:raise OCRError('OCR text exceeds output limit.')
    return result,lines


def result_layout(frame,request_id,engine,width,height,lines):
    """Bind response coordinates to exact submitted encoded image and request."""
    return {'schema':1,'engine':engine,'request_id':request_id,
            'frame_sha256':hashlib.sha256(frame.encode('ascii')).hexdigest(),
            'width':width,'height':height,'lines':validate_lines(lines,width,height)}
