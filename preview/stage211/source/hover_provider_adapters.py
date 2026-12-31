"""Text-only official API adapter foundation; live native credential store disabled.

No browser endpoint, login, network call by default, provider fallback, logging,
tools or persistent conversation data. Explicit per-request approval is required.
"""
from dataclasses import dataclass,field
from threading import RLock
from typing import Protocol
import re
import json
import ssl
import http.client
import time

MODELS={
    "claude":frozenset(("claude-fable-5-2","claude-opus-5-6","claude-sonnet-5-6","claude-haiku-5-5")),
    "gemini":frozenset(("gemini-4-carbon","gemini-4-neon","gemini-helium")),
}
HOST={"claude":"api.anthropic.com","gemini":"generativelanguage.googleapis.com"}
CLAUDE_VERSION="2026-10-21"
MAX_TEXT=8000
MAX_HISTORY=8
MAX_BODY=65536
MAX_RESPONSE=262144
MAX_OUTPUT=1024
TIMEOUT=35.0

class ProviderError(ValueError):pass

@dataclass(frozen=True)
class Profile:
    provider:str
    slot:int
    model:str
    binding:str
    revision:int
    def __post_init__(self):
        if (type(self.provider) is not str or self.provider not in MODELS or type(self.slot) is not int or not 1<=self.slot<=5 or
            type(self.model) is not str or self.model not in MODELS[self.provider] or type(self.binding) is not str or
            not re.fullmatch(r"[0-9a-f]{32}",self.binding) or type(self.revision) is not int or self.revision<=0):
            raise ProviderError("Unknown provider slot, model or credential binding.")
    @property
    def destination(self):return "https://"+HOST[self.provider]
    @property
    def cost(self):return "API usage may incur charges; separate from consumer subscription. No free tier or price guaranteed."

@dataclass(frozen=True)
class Credential:
    provider:str
    slot:int
    binding:str
    revision:int
    key:str=field(repr=False)

@dataclass(frozen=True)
class Ticket:
    generation:int
    profile:Profile
    prompt:str=field(repr=False)
    context:tuple=field(repr=False)
    expires:float=0

@dataclass(frozen=True)
class Request:
    provider:str
    host:str
    path:str
    headers:tuple=field(repr=False)
    body:bytes=field(repr=False)

@dataclass(frozen=True)
class Reply:
    status:str
    text:str=field(default="",repr=False)
    provider:str=""
    slot:int=0
    model:str=""

class CredentialResolver(Protocol):
    def __call__(self, profile: Profile) -> Credential: ...

def open_native_provider_store() -> CredentialResolver:
    # Do not fall back to env, browser, plaintext or another account.
    raise ProviderError("Native protected provider credential store is not enabled.")

def _text(value):
    if type(value) is not str or not 1<=len(value)<=MAX_TEXT or not value.strip() or any(0xD800<=ord(c)<=0xDFFF for c in value):
        raise ProviderError("Expected bounded text.")
    return value

def _key(credential,profile):
    if (type(credential) is not Credential or (credential.provider,credential.slot,credential.binding,credential.revision)!=
        (profile.provider,profile.slot,profile.binding,profile.revision) or type(credential.key) is not str or
        not re.fullmatch(r"[A-Za-z0-9_.~+/-]{16,512}",credential.key)):
        raise ProviderError("Selected credential unavailable or binding changed.")
    return credential.key

def _request(ticket,credential):
    p=ticket.profile;key=_key(credential,p)
    turns=ticket.context+(("user",_text(ticket.prompt)),)
    if len(turns)>MAX_HISTORY+1 or any(type(v) is not tuple or len(v)!=2 or v[0]!=("user" if i%2==0 else "assistant") for i,v in enumerate(turns)):
        raise ProviderError("Invalid scoped conversation.")
    for _,value in turns:
        _text(value)
        if key in value:raise ProviderError("Credential must never appear in prompt or context.")
    headers=[("Content-Type","application/json"),("Accept","application/json"),("Accept-Encoding","identity")]
    if p.provider=="claude":
        path="/v1/messages";headers.extend([("Authorization","Bearer "+key),("anthropic-version",CLAUDE_VERSION)])
        body={"model":p.model,"max_tokens":MAX_OUTPUT,"messages":[{"role":role,"content":value} for role,value in turns]}
    else:
        path="/v1beta/models/"+p.model+":generateContent";headers.append(("x-goog-api-key",key))
        body={"contents":[{"role":"user" if role=="user" else "model","parts":[{"text":value}]} for role,value in turns],
              "generationConfig":{"maxOutputTokens":MAX_OUTPUT,"candidateCount":1,"responseModalities":["TEXT"]}}
    raw=json.dumps(body,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    if len(raw)>MAX_BODY:raise ProviderError("Scoped request too large.")
    return Request(p.provider,HOST[p.provider],path,tuple(headers),raw)

def _parse(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError()
            out[k]=v
        return out
    def bad(_):raise ValueError()
    if type(raw) is not bytes or not 1<=len(raw)<=MAX_RESPONSE:raise ValueError()
    value=json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad)
    if type(value) is not dict:raise ValueError()
    return value

def _reply(profile,code,media,raw):
    def result(state,text=""):return Reply(state,text,profile.provider,profile.slot,profile.model)
    if type(code) is not int:return result("invalid-response")
    if code==429:return result("rate-limited")
    if code in (401,403):return result("unauthorized")
    if code in (402,):return result("billing-required")
    if code==404:return result("model-unavailable")
    if code!=200:return result("request-refused")
    if type(media) is not str or media.split(";",1)[0].strip().lower()!="application/json":return result("invalid-response")
    try:
        v=_parse(raw)
        if "error" in v:return result("request-refused")
        if profile.provider=="claude":
            if v.get("model")!=profile.model or v.get("type")!="message" or v.get("role")!="assistant":return result("model-unverified")
            if v.get("stop_reason")!="end_turn":return result("incomplete-or-refused")
            blocks=v.get("content")
            if type(blocks) is not list or not 1<=len(blocks)<=32:raise ValueError()
            if any(type(b) is not dict or b.get("type") not in ("text","thinking","redacted_thinking") for b in blocks):return result("unsupported-content")
            values=[_text(b.get("text")) for b in blocks if b.get("type")=="text"]
        else:
            if v.get("modelVersion")!=profile.model:return result("model-unverified")
            if v.get("promptFeedback",{}).get("blockReason"):return result("incomplete-or-refused")
            c=v.get("candidates")
            if type(c) is not list or len(c)!=1 or type(c[0]) is not dict:raise ValueError()
            if c[0].get("finishReason")!="STOP":return result("incomplete-or-refused")
            content=c[0].get("content")
            if type(content) is not dict or content.get("role")!="model":raise ValueError()
            blocks=content.get("parts")
            if type(blocks) is not list or not 1<=len(blocks)<=32:raise ValueError()
            if any(type(b) is not dict or not set(b)<= {"text","thought","thoughtSignature"} or "text" not in b or ("thought" in b and type(b["thought"]) is not bool) for b in blocks):return result("unsupported-content")
            values=[_text(b.get("text")) for b in blocks if b.get("thought") is not True]
        return result("complete",_text("".join(values)))
    except (ValueError,TypeError,AttributeError,UnicodeError,RecursionError):return result("invalid-response")

def _fixed_https(request,cancelled):
    """One TLS POST to exact reviewed host/path; no proxies, redirects or retry.
    No real call is made unless explicitly injected by a future gated native flow.
    Socket timeout is not a guarantee provider-side cancellation or no billing.
    """
    if type(request) is not Request or request.provider not in HOST or request.host!=HOST[request.provider]:raise ProviderError("Fixed route required.")
    paths={"/v1/messages"} if request.provider=="claude" else {"/v1beta/models/"+m+":generateContent" for m in MODELS["gemini"]}
    if request.path not in paths or not 0<len(request.body)<=MAX_BODY or cancelled():raise ProviderError("Request refused.")
    c=http.client.HTTPSConnection(request.host,443,timeout=TIMEOUT,context=ssl.create_default_context())
    started=time.monotonic()
    try:
        if cancelled():raise ProviderError("Request cancelled.")
        c.request("POST",request.path,body=request.body,headers=dict(request.headers))
        response=c.getresponse()
        code=response.status;media=response.getheader("Content-Type","")
        if code!=200:return code,media,b""
        if response.getheader("Content-Encoding","identity").lower()!="identity":raise ProviderError("Encoded response refused.")
        data=bytearray()
        while len(data)<=MAX_RESPONSE:
            if cancelled() or time.monotonic()-started>TIMEOUT:raise ProviderError("Request stopped or expired.")
            chunk=response.read1(min(8192,MAX_RESPONSE+1-len(data)))
            if not chunk:break
            data.extend(chunk)
        if len(data)>MAX_RESPONSE:raise ProviderError("Response limit exceeded.")
        return code,media,bytes(data)
    except Exception:raise ProviderError("Transport failed or stopped; provider usage may have occurred.") from None
    finally:c.close()

class ProviderSessions:
    """Instance-only per-binding/account/model history; input and approval stay private.
    Provider-wide rate limit latches; no slot rotation or automatic fallback.
    """
    def __init__(self,store: CredentialResolver,transport,clock=time.monotonic):
        self._store=store;self._transport=transport;self._clock=clock
        self._lock=RLock();self._profile=None;self._generation=0;self._review=None;self._running=None
        self._history={};self._limited=set()
    def _invalidate(self):
        self._generation+=1;self._review=None
    def select(self,profile):
        if type(profile) is not Profile:raise ProviderError("Explicit valid profile required.")
        with self._lock:
            if profile.provider in self._limited:raise ProviderError("Provider rate-limited; no account rotation.")
            self._invalidate()
            for old in list(self._history):
                if (old.provider,old.slot)==(profile.provider,profile.slot) and (old.binding,old.revision)!=(profile.binding,profile.revision):del self._history[old]
            self._profile=profile
    def stop(self):
        with self._lock:self._invalidate()
    def signout(self,provider,slot):
        with self._lock:
            self._invalidate()
            for p in list(self._history):
                if (p.provider,p.slot)==(provider,slot):del self._history[p]
            if self._profile and (self._profile.provider,self._profile.slot)==(provider,slot):self._profile=None
    def history(self):
        with self._lock:return self._history.get(self._profile,())
    def preview(self,prompt):
        prompt=_text(prompt)
        with self._lock:
            p=self._profile
            if p is None or p.provider in self._limited or self._running is not None:raise ProviderError("Select a ready profile; no parallel requests.")
            self._invalidate();ticket=Ticket(self._generation,p,prompt,self._history.get(p,()),self._clock()+60)
            self._review=ticket;return ticket
    def send(self,ticket,*,approved,cost_ack):
        with self._lock:
            if (ticket is not self._review or type(ticket) is not Ticket or approved is not True or cost_ack is not True or
                ticket.profile!=self._profile or ticket.generation!=self._generation or self._clock()>=ticket.expires or
                self._running is not None or ticket.profile.provider in self._limited):
                raise ProviderError("Exact current review and possible-charge approval required.")
            self._review=None;self._running=ticket
        def cancelled():
            with self._lock:return self._generation!=ticket.generation or self._running is not ticket
        p=ticket.profile;result=Reply("unavailable",provider=p.provider,slot=p.slot,model=p.model)
        try:
            credential=self._store(p)
            req=_request(ticket,credential)
            if cancelled():return Reply("cancelled",provider=p.provider,slot=p.slot,model=p.model)
            code,media,raw=self._transport(req,cancelled)
            result=_reply(p,code,media,raw)
            # Do not publish results from a replaced or removed binding. A late
            # rate limit still latches, regardless of current credential state.
            if result.status=="complete" and self._store(p)!=credential:
                result=Reply("credential-changed",provider=p.provider,slot=p.slot,model=p.model)
            if result.status=="complete" and credential.key in result.text:
                result=Reply("credential-redacted",provider=p.provider,slot=p.slot,model=p.model)
        except Exception:result=Reply("unavailable",provider=p.provider,slot=p.slot,model=p.model)
        finally:
            with self._lock:
                stale=cancelled()
                if self._running is ticket:self._running=None
                # A known late rate-limit may not be discarded to rotate slots.
                if result.status=="rate-limited":self._limited.add(p.provider)
                if stale:return Reply("cancelled",provider=p.provider,slot=p.slot,model=p.model)
                # Only the exact finished current request may enter history.
                if result.status=="complete":self._history[p]=(ticket.context+(("user",ticket.prompt),("assistant",result.text)))[-MAX_HISTORY:]
                self._invalidate()
        return result

def create_live_sessions():
    # Native DPAPI adapter and actual account authorization not yet validated.
    store=open_native_provider_store()
    return ProviderSessions(store,_fixed_https)
