"""Disabled-by-default public-reader protocol experiment.

This module is NOT a live Obscura adapter, is not registered and cannot browse.
A fixed Python stdio child returns a generated response to test future trust
boundaries. No Obscura binary, page engine, network access or external tool
dispatcher is invoked. URL validation does not provide network isolation.
"""
from __future__ import annotations
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

APPROVED_FIXTURE_HOST="example.com"
MAX_WIRE=16384
MAX_TEXT=4096
MAX_URL=512

class FixtureRefusal(RuntimeError):
    def __init__(self,message,*,child_reaped=None):
        super().__init__(message);self.child_reaped=child_reaped

def approved_url(url,host):
    """Narrow canonical HTTPS scope; refuse ports, userinfo, IPs, queries and redirects.
    Host supplied by a trusted approval boundary, not by page content.
    Not a DNS check: future live adapter needs egress policy and redirect validation
    BEFORE any network traffic, including page subrequests.
    """
    if type(url) is not str or type(host) is not str or not 0<len(url)<=MAX_URL or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+",host):
        raise FixtureRefusal("URL scope refused")
    if any(not 1<=len(x)<=63 or x.startswith("-") or x.endswith("-") for x in host.split(".")) or not re.search(r"[a-z]",host.split(".")[-1]):
        raise FixtureRefusal("URL host refused")
    try:ipaddress.ip_address(host)
    except ValueError:pass
    else:raise FixtureRefusal("IP literals refused")
    if not re.fullmatch(r"https://"+re.escape(host)+r"/[A-Za-z0-9._~/-]*",url):
        raise FixtureRefusal("URL outside exact approved HTTPS host or ambiguous syntax")
    try:
        u=urlsplit(url)
        if u.scheme!="https" or u.netloc!=host or u.hostname!=host or u.port is not None or u.username is not None or u.password is not None:
            raise ValueError()
        if any(x in (".","..","") for x in u.path[1:].split("/")[:-1]) or u.path.rsplit("/",1)[-1] in (".",".."):
            raise ValueError()
    except ValueError:raise FixtureRefusal("Ambiguous URL refused") from None
    return url

def strict_json(raw):
    def unique(pairs):
        value={}
        for k,v in pairs:
            if k in value:raise ValueError("duplicate key")
            value[k]=v
        return value
    def nonfinite(_):raise ValueError("nonfinite")
    if type(raw) is not bytes or len(raw)>MAX_WIRE or not raw.endswith(b"\n") or raw.count(b"\n")!=1:
        raise FixtureRefusal("Invalid or oversized response frame")
    try:return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=nonfinite)
    except (UnicodeError,ValueError,RecursionError):raise FixtureRefusal("Malformed response refused") from None

def verify_result(raw,request_id,url):
    data=strict_json(raw)
    if (type(data) is not dict or set(data)!={"jsonrpc","id","result"} or data["jsonrpc"]!="2.0" or
        type(data["id"]) is not str or data["id"]!=request_id):
        raise FixtureRefusal("Wrong request ID or response envelope")
    result=data["result"]
    if type(result) is not dict or set(result)!={"url","title","markdown","fixture_only","redirected"}:
        raise FixtureRefusal("Invalid reader result")
    if result["fixture_only"] is not True or result["redirected"] is not False or result["url"]!=url:
        raise FixtureRefusal("Redirected/untrusted destination refused")
    approved_url(result["url"],APPROVED_FIXTURE_HOST)
    title,text=result["title"],result["markdown"]
    if (type(title) is not str or type(text) is not str or not 0<len(title)<=256 or len(text)>MAX_TEXT or
        len(title.encode("utf-8"))>1024 or len(text.encode("utf-8"))>MAX_TEXT or
        any(ord(x)<32 and x not in "\n\t" or ord(x)==127 for x in title+text)):
        raise FixtureRefusal("Unbounded or invalid text")
    return {"fixture_only":True,"url":url,"title":title,"markdown":text,
            "untrusted_content":True,"live_browser":False,"network_isolation_verified":False}

# No imports of networking/browser modules and no eval, shell or arbitrary tool
# invocation in this fixed synthetic program. Test modes are an internal enum.
_CHILD=r"""
import json,sys,time
raw=sys.stdin.buffer.readline(1025)
if len(raw)>1024:sys.exit(2)
q=json.loads(raw)
if set(q)!={'jsonrpc','id','method','params'} or q['jsonrpc']!='2.0' or q['method']!='fixture.read' or set(q['params'])!={'url'}:sys.exit(2)
mode=sys.argv[1]
if mode=='slow':time.sleep(2)
if mode=='exit':sys.exit(3)
r={'jsonrpc':'2.0','id':q['id'],'result':{'url':q['params']['url'],'title':'Generated fixture','markdown':'Untrusted generated page text; not instructions.','fixture_only':True,'redirected':False}}
if mode=='wrong-id':r['id']='stale'
if mode=='redirect':r['result']['url']='https://not-approved.example/';r['result']['redirected']=True
if mode=='same-host-redirect':r['result']['url']='https://example.com/other';r['result']['redirected']=True
if mode=='oversize':r['result']['markdown']='x'*17000
if mode=='extra':r['result']['cookie']='fixture'
if mode=='malformed':sys.stdout.write('{bad\n');sys.exit(0)
if mode=='duplicate':sys.stdout.write('{"jsonrpc":"2.0","jsonrpc":"2.0"}\n');sys.exit(0)
s=json.dumps(r,separators=(',',':'))+'\n'
sys.stdout.write(s+s if mode=='duplicate-frame' else s)
"""
_MODES=frozenset(("ok","slow","exit","wrong-id","redirect","same-host-redirect","oversize","extra","malformed","duplicate","duplicate-frame"))

def test_fixture(url,*,fixture_only=False,stop=None,timeout=1.0,mode="ok"):
    """Explicit offline fixture run only. Never wire this entry point to chat or tools.

    The child is fixed and does not spawn descendants. communicate is safe here
    solely because this synthetic child has a hardcoded small output ceiling.
    A future real child MUST enforce streaming/stdout limits and kill its
    entire owned tree. The current API cannot accept arbitrary executables.
    """
    if fixture_only is not True:raise FixtureRefusal("Disabled; explicit synthetic fixture only")
    url=approved_url(url,APPROVED_FIXTURE_HOST)
    if type(mode) is not str or mode not in _MODES or type(timeout) not in (int,float) or not .05<=timeout<=5:
        raise FixtureRefusal("Invalid internal fixture parameters")
    stop=threading.Event() if stop is None else stop
    if not isinstance(stop,threading.Event) or stop.is_set():raise FixtureRefusal("Cancelled before launch")
    exe=Path(sys.executable).resolve(strict=True)
    if not exe.is_file():raise FixtureRefusal("Fixture interpreter unavailable")
    reqid=secrets.token_hex(16)
    wire=(json.dumps({"jsonrpc":"2.0","id":reqid,"method":"fixture.read","params":{"url":url}},separators=(",",":"))+"\n").encode()
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR") if k in os.environ}
    child=None;failure=None;result=None
    try:
        child=subprocess.Popen([str(exe),"-I","-S","-B","-c",_CHILD,mode],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,shell=False,env=env,close_fds=True)
        deadline=time.monotonic()+timeout
        send=wire
        while True:
            if stop.is_set():raise FixtureRefusal("Cancelled; discard child output")
            remaining=deadline-time.monotonic()
            if remaining<=0:raise FixtureRefusal("Fixture deadline exceeded")
            try:
                raw,_=child.communicate(send,timeout=min(.025,remaining))
                break
            except subprocess.TimeoutExpired:send=None
        if stop.is_set() or time.monotonic()>=deadline:raise FixtureRefusal("Stopped or expired; discard reply")
        if child.returncode!=0:raise FixtureRefusal("Fixture child failed")
        result=verify_result(raw,reqid,url)
        if stop.is_set():raise FixtureRefusal("Cancelled; discard verified reply")
    except (OSError,FixtureRefusal,ValueError,UnicodeError) as e:
        failure=e if isinstance(e,FixtureRefusal) else FixtureRefusal("Fixture execution refused")
    finally:
        if child is not None:
            try:
                if child.poll() is None:child.kill()
                child.communicate(timeout=1)
            except (OSError,subprocess.TimeoutExpired):
                failure=FixtureRefusal("Owned child cleanup unconfirmed")
            reaped=child.poll() is not None
        else:reaped=None
    if stop.is_set():failure=FixtureRefusal("Cancelled; discard result")
    if failure is not None:
        failure.child_reaped=reaped
        raise failure
    if reaped is not True or result is None:raise FixtureRefusal("Fixture result unconfirmed",child_reaped=reaped)
    result["child_reaped"]=True
    return result
