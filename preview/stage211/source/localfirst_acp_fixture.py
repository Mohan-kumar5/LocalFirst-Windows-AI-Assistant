"""Offline, deliberately incomplete ACP v1 client fixture; never starts an agent.

Only fixed synthetic text and a fictional cwd can leave this state machine.
No subprocess, filesystem, credentials, provider calls, or generic transport.
A real ACP agent has its own tools; denying callbacks alone is NOT a sandbox.
"""
import json
import re

MAX_LINE=16384
MAX_EVENTS=64
MAX_TEXT=4096
FIXTURE_CWD="/seyvi-fictional-empty-workspace"
FIXTURE_TEXT="Synthetic check: what is 17 times 23?"
SAFE_ID=re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
STOP_REASONS={"end_turn","max_tokens","max_turn_requests","refusal","cancelled"}

class ACPError(ValueError):
    pass

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ACPError("Duplicate JSON field")
        result[k]=v
    return result

def invalid_constant(_):
    raise ACPError("Non-finite JSON constant")

def encode(message):
    return json.dumps(message,ensure_ascii=True,allow_nan=False,separators=(",",":")).encode()+b"\n"

def decode(line):
    if type(line) is not bytes or not 1<len(line)<=MAX_LINE or not line.endswith(b"\n") or b"\n" in line[:-1]:
        raise ACPError("Invalid single JSON line")
    try:
        m=json.loads(line.decode("utf-8"),object_pairs_hook=unique,parse_constant=invalid_constant)
    except (UnicodeError,ValueError,RecursionError) as ex:
        raise ACPError("Malformed JSON line") from ex
    if type(m) is not dict or m.get("jsonrpc")!="2.0":
        raise ACPError("Invalid RPC envelope")
    return m

def req(i,method,params):
    d={"jsonrpc":"2.0","method":method,"params":params}
    if i is not None:d["id"]=i
    return encode(d)

def response(i,*,result=None,error=None):
    return encode({"jsonrpc":"2.0","id":i,**({"result":result} if error is None else {"error":error})})

def valid_id(v):
    return type(v) is str and SAFE_ID.fullmatch(v) is not None

class OfflineACPFixture:
    """One synthetic turn; explicit review and cancel, never reusable for live I/O."""
    def __init__(self):
        self.state="new"
        self.session_id=None
        self._text=""
        self._message_id=None
        self._events=0
        self._seen_request_ids=set()
        self.stop_reason=None

    @property
    def text(self):
        return self._text if self.state=="complete" else ""

    def _fail(self):
        self.state="failed"
        self._text=""
        self.stop_reason=None
        raise ACPError("Fixture protocol rejected")

    def start(self):
        if self.state!="new":self._fail()
        self.state="initializing"
        return req(0,"initialize",{"protocolVersion":1,"clientCapabilities":{},
              "clientInfo":{"name":"seyvi-offline-fixture","version":"0.1.0"}})

    def send_reviewed(self,reviewed=False):
        if self.state!="ready" or reviewed is not True:self._fail()
        self.state="prompting"
        return req(2,"session/prompt",{"sessionId":self.session_id,
                      "prompt":[{"type":"text","text":FIXTURE_TEXT}]})

    def cancel(self):
        if self.state=="cancelling":return []
        if self.state!="prompting":self._fail()
        self.state="cancelling"
        self._text=""
        return [req(None,"session/cancel",{"sessionId":self.session_id})]

    def receive(self,line):
        if self.state in ("new","failed","complete","cancelled","refused","auth_required"):
            self._fail()
        self._events+=1
        if self._events>MAX_EVENTS:self._fail()
        try:
            return self._receive(decode(line))
        except (ACPError,UnicodeError,TypeError,ValueError,KeyError,RecursionError):
            self._fail()

    def _receive(self,m):
        if "method" in m:
            if set(m)-{"jsonrpc","method","params","id"}:self._fail()
            return self._notification(m)
        expected={"initializing":0,"opening":1,"prompting":2,"cancelling":2}.get(self.state)
        if expected is None or type(m.get("id")) is not int or m["id"]!=expected:self._fail()
        if set(m)=={"jsonrpc","id","error"}:
            err=m["error"]
            if type(err) is dict and type(err.get("code")) is int and err["code"]==-32000 and self.state in ("initializing","opening"):
                self.state="auth_required"
                return []
            self._fail()
        if set(m)!={"jsonrpc","id","result"} or type(m["result"]) is not dict:self._fail()
        result=m["result"]
        if self.state=="initializing":
            if type(result.get("protocolVersion")) is not int or result["protocolVersion"]!=1:self._fail()
            if "agentCapabilities" in result and type(result["agentCapabilities"]) is not dict:self._fail()
            self.state="opening"
            return [req(1,"session/new",{"cwd":FIXTURE_CWD,"mcpServers":[]})]
        if self.state=="opening":
            if not valid_id(result.get("sessionId")):self._fail()
            self.session_id=result["sessionId"]
            self.state="ready"
            return []
        reason=result.get("stopReason")
        if type(reason) is not str or reason not in STOP_REASONS:self._fail()
        if self.state=="cancelling" and reason!="cancelled":self._fail()
        self.stop_reason=reason
        if reason=="end_turn" and self._text:
            self.state="complete"
        else:
            self._text=""
            self.state="cancelled" if reason=="cancelled" else "refused"
        return []

    def _notification(self,m):
        method=m["method"]
        if type(method) is not str or self.state not in ("prompting","cancelling"):self._fail()
        if "id" in m:
            i=m["id"]
            if not (type(i) is int and 0<=i<=2**31-1 or valid_id(i)) or i in self._seen_request_ids:self._fail()
            self._seen_request_ids.add(i)
            # Never select an allow option, even if a name claims it is safe.
            if method=="session/request_permission":
                out=[response(i,result={"outcome":{"outcome":"cancelled"}})]
            else:
                out=[response(i,error={"code":-32601,"message":"Fixture does not expose tools"})]
            return out+self.cancel()
        if method!="session/update" or type(m.get("params")) is not dict:self._fail()
        p=m["params"]
        if p.get("sessionId")!=self.session_id or type(p.get("update")) is not dict:self._fail()
        u=p["update"]
        kind=u.get("sessionUpdate")
        if self.state=="cancelling":return []
        if kind!="agent_message_chunk":
            # Any tool or other unsupported update cancels this text-only fixture.
            return self.cancel()
        content=u.get("content")
        if type(content) is not dict or set(content)!={"type","text"} or content["type"]!="text" or type(content["text"]) is not str:self._fail()
        chunk=content["text"]
        chunk.encode("utf-8")
        mid=u.get("messageId")
        if mid is not None and not valid_id(mid):self._fail()
        if self._text and mid!=self._message_id:self._fail()
        self._message_id=mid
        if len(self._text)+len(chunk)>MAX_TEXT:self._fail()
        self._text+=chunk
        return []
