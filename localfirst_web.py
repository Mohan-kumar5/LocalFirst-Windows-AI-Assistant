"""Explicit public documentation fetcher. No cookies, account access or redirects."""
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from localfirst_policy import PolicyError
import re

HOSTS={'docs.python.org','developer.mozilla.org','developer.chrome.com','docs.ollama.com','developers.openai.com','help.openai.com','docs.anthropic.com','learn.microsoft.com'}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise PolicyError("Redirect blocked. Enter the canonical official documentation URL.")
def check_url(url):
    if not isinstance(url,str) or len(url)>500:raise PolicyError("Invalid public documentation URL")
    u=urlsplit(url)
    try: port=u.port
    except ValueError:raise PolicyError("Invalid URL port")
    if u.scheme!='https' or u.hostname not in HOSTS or u.username or u.password or port not in (None,443) or u.query or u.fragment:
        raise PolicyError("Only HTTPS canonical URLs from the official documentation allowlist; no queries or credentials.")
    if '\\' in url or any(ord(c)<32 for c in url):raise PolicyError("Invalid URL")
    return url

class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[];self.skip=0;self.title='';self.in_title=False
    def handle_starttag(self,t,a):
        if t in ('script','style','noscript','form','svg','template','nav','footer'):self.skip+=1
        if t=='title':self.in_title=True
        if t in ('p','h1','h2','h3','li','pre','br','article'):self.parts.append('\n')
    def handle_endtag(self,t):
        if t in ('script','style','noscript','form','svg','template','nav','footer'):self.skip=max(0,self.skip-1)
        if t=='title':self.in_title=False
        if t in ('p','h1','h2','h3','li','pre','article'):self.parts.append('\n')
    def handle_data(self,d):
        if self.in_title:self.title+=d
        if not self.skip:self.parts.append(d)

def fetch_source(url):
    check_url(url)
    opener=build_opener(ProxyHandler({}),NoRedirect())
    try:
        with opener.open(Request(url,headers={'User-Agent':'LocalFirst Research Assistant/0.1 (explicit public documentation read)','Accept':'text/html,text/plain'}),timeout=10) as response:
            ct=response.headers.get_content_type()
            if ct not in ('text/html','text/plain'):raise PolicyError("Only HTML or plain text documentation supported")
            raw=response.read(1_000_001)
            if len(raw)>1_000_000:raise PolicyError("Public page exceeds size limit")
        text=raw.decode('utf-8',errors='replace')
    except HTTPError as e:raise PolicyError(f"Public documentation server returned HTTP {e.code}") from None
    except (URLError,OSError,TimeoutError):raise PolicyError("Public documentation source unavailable") from None
    if ct=='text/plain':return {'url':url,'title':url,'excerpt':text[:4000]}
    p=Extract();p.feed(text);excerpt=re.sub(r'\s+',' ',''.join(p.parts)).strip()[:4000]
    return {'url':url,'title':p.title.strip()[:160] or url,'excerpt':excerpt}

