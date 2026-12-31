"""Single explicit public DOI metadata lookup; no API key, full text or models."""
import collections
import http.client
import json
import re
import ssl
import threading
import time
import unicodedata
from urllib.parse import quote
from localfirst_policy import PolicyError

HOST="api.crossref.org"
LIMIT=512*1024
HEADERS={"Accept":"application/json","Accept-Encoding":"identity",
         "User-Agent":"Hover-Public-DOI-Preview/1.0"}
# Deliberately a conservative ASCII subset, not a complete DOI syntax parser.
# Do not accept URLs, percent escapes, query strings, filenames or path traversal.
def doi(arg):
    if type(arg) is not str:
        raise PolicyError("Enter one public DOI, not a URL or search query.")
    s=arg.strip()
    if not re.fullmatch(r"10\.[0-9]{4,9}/[A-Za-z0-9][A-Za-z0-9._;+()/\-]{0,159}",s) or any(part in ("",".","..") for part in s.split("/")):
        raise PolicyError("Use /doi followed by one supported public DOI, not a URL or private text.")
    return s

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("Duplicate JSON field")
        result[k]=v
    return result

def bad_constant(_):raise ValueError("Invalid JSON number")

def bounded_text(value,limit):
    if type(value) is not str or not 0<len(value)<=limit:raise ValueError()
    if any(unicodedata.category(c).startswith("C") for c in value):raise ValueError()
    value=" ".join(value.split())
    if not value:raise ValueError()
    # Renderer receives this only in a plain citation block, never as markup.
    return value

def first_text(data,key,limit,required=False):
    value=data.get(key)
    if value is None or value==[]:
        if required:raise ValueError()
        return "Not reported"
    if type(value) is not list or len(value)>20:raise ValueError()
    return bounded_text(value[0],limit)

def parse_metadata(body,requested):
    if type(body) is not bytes or not 0<len(body)<=LIMIT:raise PolicyError("Crossref metadata exceeds preview limit or is empty.")
    try:
        d=json.loads(body.decode("utf-8"),object_pairs_hook=unique,parse_constant=bad_constant)
        if type(d) is not dict or d.get("status")!="ok" or d.get("message-type")!="work":raise ValueError()
        m=d.get("message")
        if type(m) is not dict or type(m.get("DOI")) is not str or doi(m["DOI"]).casefold()!=requested.casefold():raise ValueError()
        title=first_text(m,"title",800,True);venue=first_text(m,"container-title",300)
        kind=m.get("type","not reported")
        if type(kind) is not str or not re.fullmatch(r"[a-z -]{1,60}",kind):raise ValueError()
        year="Not reported"
        issued=m.get("issued")
        if issued is not None:
            if type(issued) is not dict:raise ValueError()
            parts=issued.get("date-parts")
            if type(parts) is not list or not 1<=len(parts)<=5 or type(parts[0]) is not list or not 1<=len(parts[0])<=3:raise ValueError()
            y=parts[0][0]
            if type(y) is not int or not 1<=y<=9999:raise ValueError()
            year=str(y)
        authors=m.get("author",[])
        if type(authors) is not list or len(authors)>10000:raise ValueError()
        names=[]
        for author in authors[:8]:
            if type(author) is not dict:raise ValueError()
            if "name" in author:names.append(bounded_text(author["name"],160))
            else:
                fields=[bounded_text(author[k],100) for k in ("given","family") if k in author]
                if fields:names.append(" ".join(fields))
        author_text="; ".join(names) or "Not reported"
        if len(authors)>8:author_text+=f" (first 8 of {len(authors)} listed authors)"
        # Do not expose abstracts, full-text links, injected instructions in
        # other fields, identifiers, affiliation/contact data or raw JSON.
        return f"DOI: {requested}\nTitle: {title}\nAuthors: {author_text}\nPublication year: {year}\nVenue: {venue}\nRecord type: {kind}"
    except (ValueError,TypeError,UnicodeError,RecursionError,PolicyError) as exc:
        raise PolicyError("Crossref response did not verify as the requested bibliographic record.") from None

class PublicCrossref:
    def __init__(self):
        self.lock=threading.Lock()
        self.requests=collections.deque()
        self.blocked_until=0.0
        self.blocked=False
    def fetch(self,arg,*,should_continue=lambda:True):
        requested=doi(arg)
        if not self.lock.acquire(blocking=False):raise PolicyError("A public DOI lookup is already running.")
        conn=None
        try:
            if not should_continue():raise PolicyError("DOI lookup stopped.")
            now=time.monotonic()
            while self.requests and now-self.requests[0]>=3600:self.requests.popleft()
            if self.blocked or now<self.blocked_until or len(self.requests)>=20:raise PolicyError("Crossref lookups paused; no retry or alternate route.")
            if self.requests and now-self.requests[-1]<5:raise PolicyError("Wait before another public DOI lookup.")
            self.requests.append(now)
            # Fixed TLS host; no auth, user email, cookies, environment proxies,
            # redirects, model context or user-configurable endpoint.
            conn=http.client.HTTPSConnection(HOST,timeout=8,context=ssl.create_default_context())
            if not should_continue():raise PolicyError("DOI lookup stopped.")
            conn.request("GET","/works/"+quote(requested,safe="/"),headers=HEADERS.copy())
            r=conn.getresponse()
            if r.status==403:
                self.blocked=True
                raise PolicyError("Crossref denied access; lookups paused for this session.")
            if r.status==429:
                retry=r.getheader("Retry-After","")
                delay=max(300,int(retry)) if re.fullmatch(r"[0-9]{1,12}",retry) else 300
                self.blocked_until=time.monotonic()+delay
                raise PolicyError("Crossref rate limited this request; paused, no retry.")
            if r.status!=200:raise PolicyError("DOI metadata unavailable; no redirect, sign-in or retry.")
            if not should_continue():raise PolicyError("DOI lookup stopped.")
            if r.getheader("Content-Type","").split(";")[0].strip().lower()!="application/json" or r.getheader("Content-Encoding","identity").strip().lower()!="identity":
                raise PolicyError("Unsupported Crossref response.")
            body=r.read(LIMIT+1)
            if not should_continue():raise PolicyError("DOI lookup stopped; result discarded.")
            return parse_metadata(body,requested)
        except (OSError,http.client.HTTPException,ssl.SSLError):
            raise PolicyError("Crossref connection unavailable; no retry.") from None
        finally:
            try:
                if conn is not None:conn.close()
            finally:self.lock.release()
