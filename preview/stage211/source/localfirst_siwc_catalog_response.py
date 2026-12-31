"""Strict bounded catalog-only HTTP/1.1 response decoding.

No connection, URL, credential, account, retry or usage authority. Existing
issuer/token/inference readers and limits are not changed. Implements bounded
Content-Length, close-delimited EOF, chunked transfer and single gzip content
coding; rejects ambiguity and incomplete transfer framing. No diagnostic raw
headers, body, trailer fields or underlying exception text.
"""
import http.client
import re
import zlib
from dataclasses import dataclass
from localfirst_siwc_response import read_bounded_response

CATALOG_CAP=1_048_576
MAX_CHUNKS=8192
MAX_LINE=2048
MAX_OVERHEAD=131072
MAX_TRAILERS=32
MAX_TRAILER_BYTES=8192

CATALOG_REFUSALS=frozenset({
    'catalog_header_invalid','catalog_length_duplicate','catalog_length_invalid','catalog_length_over_cap',
    'catalog_transfer_duplicate','catalog_transfer_unsupported','catalog_framing_conflict',
    'catalog_encoding_duplicate','catalog_encoding_unsupported','catalog_media_duplicate','catalog_media_invalid',
    'catalog_chunk_reader_unavailable','catalog_chunk_size_invalid','catalog_chunk_extension_invalid',
    'catalog_chunk_count_over_cap','catalog_chunk_delimiter_invalid','catalog_chunk_truncated',
    'catalog_framing_over_cap','catalog_trailer_invalid','catalog_trailer_forbidden','catalog_trailer_over_cap',
    'catalog_body_over_cap','catalog_body_truncated','catalog_body_read_failed','catalog_body_unconfirmed',
    'catalog_gzip_invalid','catalog_gzip_truncated','catalog_gzip_decoded_over_cap','catalog_gzip_trailing_data',
    'catalog_json_refused','catalog_schema_refused',
})

class CatalogResponseError(ValueError):
    def __init__(self,reason):
        self.reason=reason if reason in CATALOG_REFUSALS else 'catalog_header_invalid'
        # Only fixed coarse text; never the raw input.
        super().__init__('Catalog response refused.')

def _refuse(reason):
    raise CatalogResponseError(reason)

@dataclass(frozen=True)
class CatalogFraming:
    length:int|None
    chunked:bool
    coding:str
    media_type:str

_TOKEN=re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_MEDIA=re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+/[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_HEX=re.compile(rb"[0-9A-Fa-f]{1,16}")

# These can change response interpretation or authorization; never accept
# them after the body. Other syntactically valid bounded trailers discarded,
# not merged into headers and not surfaced.
_FORBIDDEN_TRAILERS=frozenset({
    b'transfer-encoding',b'content-length',b'content-encoding',b'content-type',
    b'content-range',b'trailer',b'host',b'authorization',b'proxy-authorization',
    b'www-authenticate',b'proxy-authenticate',b'cookie',b'set-cookie',b'location',
    b'connection',b'upgrade',b'retry-after',b'cache-control',
})

def _one(headers,name,duplicate):
    values=headers.get_all(name) or []
    if len(values)>1:_refuse(duplicate)
    if not values:return None
    raw=values[0]
    if (type(raw) is not str or len(raw)>4096 or
        any(ord(c)<32 and c!='\t' or ord(c)==127 or ord(c)>255 for c in raw)):
        _refuse('catalog_header_invalid')
    return raw.strip(' \t')

def catalog_framing(response):
    try:
        headers=response.headers
        if getattr(headers,'defects',[]):_refuse('catalog_header_invalid')
        length=_one(headers,'Content-Length','catalog_length_duplicate')
        transfer=_one(headers,'Transfer-Encoding','catalog_transfer_duplicate')
        coding=_one(headers,'Content-Encoding','catalog_encoding_duplicate')
        media=_one(headers,'Content-Type','catalog_media_duplicate')
        if transfer is not None:
            if length is not None:_refuse('catalog_framing_conflict')
            if transfer.lower()!='chunked':_refuse('catalog_transfer_unsupported')
            if isinstance(response,http.client.HTTPResponse) and response.version!=11:_refuse('catalog_transfer_unsupported')
            if getattr(response,'status',200) in (204,304) or 100<=getattr(response,'status',200)<200:
                _refuse('catalog_transfer_unsupported')
        if length is not None:
            if not re.fullmatch(r'[0-9]{1,9}',length):_refuse('catalog_length_invalid')
            n=int(length)
            if n>CATALOG_CAP:_refuse('catalog_length_over_cap')
        else:n=None
        encoding='identity' if coding is None else coding.lower()
        if encoding not in ('identity','gzip'):_refuse('catalog_encoding_unsupported')
        kind='' if media is None else media.split(';',1)[0].strip(' \t').lower()
        if media is not None and not _MEDIA.fullmatch(kind):_refuse('catalog_media_invalid')
        return CatalogFraming(n,transfer is not None,encoding,kind)
    except CatalogResponseError:raise
    except Exception:_refuse('catalog_header_invalid')

def _ows(line,pos):
    while pos<len(line) and line[pos] in (9,32):pos+=1
    return pos

def _extension_tail(line,pos):
    # RFC 9112 chunk-ext with bounded line length; linear scan of token and
    # quoted-string values, no backtracking or interpreting metadata.
    while pos<len(line):
        pos=_ows(line,pos)
        if pos>=len(line) or line[pos]!=59:_refuse('catalog_chunk_extension_invalid')
        pos=_ows(line,pos+1)
        name=_TOKEN.match(line,pos)
        if not name:_refuse('catalog_chunk_extension_invalid')
        end=name.end();pos=_ows(line,end)
        if pos==len(line):
            if pos!=end:_refuse('catalog_chunk_extension_invalid')
            return
        if line[pos]!=61:continue
        pos=_ows(line,pos+1)
        if pos>=len(line):_refuse('catalog_chunk_extension_invalid')
        if line[pos]!=34:
            val=_TOKEN.match(line,pos)
            if not val:_refuse('catalog_chunk_extension_invalid')
            pos=val.end()
            continue
        pos+=1;closed=False
        while pos<len(line):
            c=line[pos];pos+=1
            if c==34:closed=True;break
            if c==92:
                if pos>=len(line):_refuse('catalog_chunk_extension_invalid')
                c=line[pos];pos+=1
            if c!=9 and (c<32 or c==127):_refuse('catalog_chunk_extension_invalid')
        if not closed:_refuse('catalog_chunk_extension_invalid')

def _chunk_size(line):
    m=_HEX.match(line)
    if not m:_refuse('catalog_chunk_size_invalid')
    pos=m.end()
    if pos<len(line) and line[pos] in b'0123456789abcdefABCDEF':_refuse('catalog_chunk_size_invalid')
    _extension_tail(line,pos)
    return int(m.group(),16)

def _read_chunked(response,peer,remaining):
    # HTTPResponse.begin parses headers and leaves raw buffered stream at body.
    # CPython read1 may tolerate a missing final trailer delimiter. Here catalog
    # reads exact CRLF/chunk sizes/trailer terminator, with no connection reuse.
    # Native http.client has the raw fp even when it failed to recognize valid
    # trailing OWS on the Transfer-Encoding field.
    if not isinstance(response,http.client.HTTPResponse) or response.fp is None or not callable(getattr(response.fp,'read1',None)):
        _refuse('catalog_chunk_reader_unavailable')
    fp=response.fp;body=bytearray();overhead=0;chunks=0
    def budget_io(fn,n):
        # remaining() exceptions must propagate unchanged (stop/deadline).
        timeout=remaining()
        try:
            peer.settimeout(timeout)
            part=fn(n)
        except Exception:
            # Timer/Stop may have interrupted the socket. Preserve an actual
            # deadline or stale selection refusal rather than a generic read error.
            remaining();_refuse('catalog_body_read_failed')
        remaining()
        if type(part) is not bytes or len(part)>n:_refuse('catalog_body_read_failed')
        return part
    def line():
        nonlocal overhead
        raw=budget_io(fp.readline,MAX_LINE+1)
        if len(raw)>MAX_LINE:_refuse('catalog_framing_over_cap')
        overhead+=len(raw)
        if overhead>MAX_OVERHEAD:_refuse('catalog_framing_over_cap')
        if not raw:_refuse('catalog_chunk_truncated')
        if not raw.endswith(b'\r\n'):_refuse('catalog_chunk_delimiter_invalid' if raw.endswith(b'\n') else 'catalog_chunk_truncated')
        return raw[:-2]
    def exact(n):
        out=bytearray()
        while len(out)<n:
            part=budget_io(fp.read1,min(8192,n-len(out)))
            if not part:_refuse('catalog_chunk_truncated')
            out.extend(part)
        return bytes(out)
    while True:
        chunks+=1
        if chunks>MAX_CHUNKS:_refuse('catalog_chunk_count_over_cap')
        size=_chunk_size(line())
        if not size:break
        if size>CATALOG_CAP-len(body):_refuse('catalog_body_over_cap')
        body.extend(exact(size))
        if exact(2)!=b'\r\n':_refuse('catalog_chunk_delimiter_invalid')
        overhead+=2
        if overhead>MAX_OVERHEAD:_refuse('catalog_framing_over_cap')
    trailer_bytes=0;names=set()
    while True:
        tail=line();trailer_bytes+=len(tail)+2
        if trailer_bytes>MAX_TRAILER_BYTES:_refuse('catalog_trailer_over_cap')
        if not tail:break
        if len(names)>=MAX_TRAILERS:_refuse('catalog_trailer_over_cap')
        name,sep,value=tail.partition(b':')
        if not sep or not _TOKEN.fullmatch(name) or any(c!=9 and (c<32 or c==127) for c in value):_refuse('catalog_trailer_invalid')
        name=name.lower()
        if name in _FORBIDDEN_TRAILERS:_refuse('catalog_trailer_forbidden')
        if name in names:_refuse('catalog_trailer_invalid')
        names.add(name)
    remaining()
    return bytes(body)

def read_catalog_wire(response,peer,remaining,framing):
    if framing.chunked:return _read_chunked(response,peer,remaining)
    # Keep previous verified close-delimited/length handling for catalog,
    # bounded separately. Content-Length itself defines exact body length.
    raw=read_bounded_response(response,peer,remaining,CATALOG_CAP,
        [str(framing.length)] if framing.length is not None else [],
        CatalogResponseError,'catalog_body_over_cap','catalog_body_truncated')
    if not response.isclosed():_refuse('catalog_body_unconfirmed')
    return raw

def decode_catalog_wire(raw,framing,remaining):
    if type(framing) is not CatalogFraming or framing.coding not in ('identity','gzip'):_refuse('catalog_encoding_unsupported')
    if type(raw) is not bytes or len(raw)>CATALOG_CAP:_refuse('catalog_body_over_cap')
    remaining()
    if framing.coding=='identity':return raw
    # http.client does not decode Content-Encoding. Bound both on-wire
    # compressed representation and decoded output. Do not call unbounded
    # gzip.decompress/flush; require CRC-verified EOF and no trailing member.
    try:
        decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
        decoded=decoder.decompress(raw,CATALOG_CAP+1)
    except Exception:_refuse('catalog_gzip_invalid')
    remaining()
    if len(decoded)>CATALOG_CAP or decoder.unconsumed_tail:_refuse('catalog_gzip_decoded_over_cap')
    if not decoder.eof:_refuse('catalog_gzip_truncated')
    if decoder.unused_data:_refuse('catalog_gzip_trailing_data')
    return decoded
