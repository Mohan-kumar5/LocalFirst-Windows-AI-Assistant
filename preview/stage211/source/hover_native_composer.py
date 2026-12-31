"""Opt-in Windows floating Hover text composer; real authenticated local chat.
Run manually after starting the selected server:
    python -B hover_native_composer.py --port 18766
    python -B hover_native_composer.py --port 8765
Explicit Screen button opens Hover's owned view-only companion; no capture starts automatically.
No OS control, account login or shared browser transcript.
Optional explicit local microphone dictation, never auto-send.
This window retains bounded RAM-only context; backend task ledger is shared.
"""
from __future__ import annotations
import argparse
import base64
import secrets
from dataclasses import dataclass
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import queue
import re
import socket
import sys
import threading
import time
import webbrowser
from localfirst_core import fast_app_request
from localfirst_policy import sensitive
from hover_native_mic import record_pcm,MicError,MicReleaseUnconfirmed

PORTS=(18766,18768,8765)
DESTINATIONS=("http://127.0.0.1:11434","http://127.0.0.1:11435")
LOCAL_ROUTE="local Ollama (operator-confirmed offline)"
TEXT_ONLY_PREFIX=("Answer the following typed question in text only. Do not perform, propose "
                  "or claim any computer action, tool call or file access.\n\nQuestion:\n")
MAX_PROMPT,MAX_ANSWER,MAX_LINE,MAX_BYTES,MAX_EVENTS=6000,48000,1_000_000,2_500_000,2050
CHAT_SECONDS=145
REASONS={"length":"Reply limit reached","timeout":"Time limit reached",
         "transport_interrupted":"Connection interrupted","missing_final":"Provider did not confirm completion",
         "unknown":"Provider did not confirm completion"}

class ComposerError(RuntimeError):pass
class Cancelled(ComposerError):pass
class ComposerMicReleaseUnconfirmed(ComposerError):pass
MIC_WARNING="MIC RELEASE UNCONFIRMED · close floating control"
SCREEN_WARNING="SCREEN CLEANUP UNCONFIRMED · close viewer manually; no new viewer"

# Reject direct commands/actions before network use. The fixed wire prefix
# independently prevents backend fast command dispatch for unknown phrasing.
ACTION_PREFIX=re.compile(
 r"(?i)^\s*(?:(?:please|kindly|can you|could you|would you|will you)\s+)*"
 r"(?:open|launch|click|tap|scroll|press|type|run|execute|install|download|"
 r"delete|remove|rename|move|upload|submit|send|buy|purchase|pay|"
 r"start\s+(?:app|screen|recording|capture|microphone)|"
 r"(?:write|save|create|edit|change)\s+(?:(?:a|an|the|my|this|new)\s+)*(?:file|note|document|setting|password))\b")

def typed_question(value):
    if type(value) is not str or not value.strip() or len(value)>MAX_PROMPT:
        raise ComposerError(f"Enter a typed question up to {MAX_PROMPT} characters.")
    if any((ord(c)<32 and c not in "\r\n\t") or ord(c)==127 for c in value):
        raise ComposerError("Remove control characters from the question.")
    q=value.strip()
    if q.startswith("/") or any(re.match(r"^\s*/[A-Za-z]+(?:\s|$)",line) for line in q.splitlines()):
        raise ComposerError("Slash commands are not available in this floating text composer.")
    if fast_app_request(q) is not None or ACTION_PREFIX.match(q):
        raise ComposerError("Text questions only, not computer actions. Ask for an explanation instead.")
    if sensitive(q):raise ComposerError("Potential credential detected. Remove secrets before sending.")
    return q

@dataclass(frozen=True)
class Ready:
    projects:tuple
    available:bool
    stopped:bool
    model:str
    destination:str
    reason:str
    speech_available:bool=False

@dataclass(frozen=True)
class Answer:
    text:str
    complete:bool
    incomplete:bool=False
    finish_reason:str|None=None
    model:str=""
    task_state:str=""
    model_identity:str|None=None

class Cancel:
    """Cancel own wait/transport, not the shared server or upstream provider."""
    def __init__(self):
        self.event=threading.Event();self.lock=threading.Lock();self.sock=None
    def check(self):
        if self.event.is_set():raise Cancelled("Stopped waiting; provider may still continue.")
    def attach(self,sock):
        with self.lock:self.sock=sock;cancelled=self.event.is_set()
        if cancelled:self._shutdown(sock);self.check()
    def detach(self,sock):
        with self.lock:
            if self.sock is sock:self.sock=None
    @staticmethod
    def _shutdown(sock):
        if sock is not None:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
    def stop(self):
        if self.event.is_set():return
        self.event.set()
        with self.lock:sock=self.sock
        if sock is not None:threading.Thread(target=self._shutdown,args=(sock,),daemon=True).start()

class TokenMeta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.tokens=[]
    def handle_starttag(self,tag,attrs):
        if tag=="meta":
            values=dict(attrs)
            if values.get("name")=="localfirst-token":
                if len(values)!=len(attrs):raise ComposerError("Ambiguous Hover session metadata.")
                self.tokens.append(values.get("content"))
    def token(self):
        if len(self.tokens)!=1 or not isinstance(self.tokens[0],str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",self.tokens[0]):
            raise ComposerError("Selected endpoint did not provide one valid Hover session.")
        return self.tokens[0]

def strict_json(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError("duplicate key")
            out[k]=v
        return out
    def bad(_):raise ValueError("non-finite")
    try:return json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad)
    except (ValueError,UnicodeError,RecursionError):raise ComposerError("Invalid local response; no result accepted.") from None

def parse_status(data):
    if not isinstance(data,dict) or type(data.get("stopped")) is not bool:
        raise ComposerError("Invalid Hover readiness response.")
    projects,models=data.get("projects"),data.get("models")
    if (not isinstance(projects,list) or len(projects)>30 or
        any(not isinstance(x,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}",x) for x in projects) or
        len(set(projects))!=len(projects) or not isinstance(models,dict)):
        raise ComposerError("Invalid project/model readiness response.")
    name,dest=models.get("local_model"),models.get("local_destination")
    name_ok=isinstance(name,str) and bool(re.fullmatch(r"[A-Za-z0-9_.:/-]{1,140}",name)) and "cloud" not in name.casefold()
    exact_dest=dest in DESTINATIONS
    available=(models.get("local_available") is True and models.get("local_configured") is True
               and name_ok and exact_dest and not data["stopped"])
    reason=("Shared server emergency stop is active." if data["stopped"] else
            "Ready for local text chat." if available else
            "No confirmed local model. Configure in Hover, then Refresh.")
    speech=data.get("speech");speech_available=isinstance(speech,dict) and speech.get("available") is True and not data["stopped"]
    return Ready(tuple(projects),available,data["stopped"],name if name_ok else "",dest if exact_dest else "",reason,speech_available)

def read_chat_stream(reader,cancel,expected_model,on_delta,deadline=None):
    deadline=time.monotonic()+CHAT_SECONDS if deadline is None else deadline
    chunks=[];size=chars=frames=0;final=None
    while True:
        cancel.check()
        if time.monotonic()>deadline:raise ComposerError("Local wait exceeded deadline; no complete answer.")
        raw=reader.readline(MAX_LINE+1);cancel.check()
        if time.monotonic()>deadline:raise ComposerError("Local wait exceeded deadline; no complete answer.")
        if not raw:break
        size+=len(raw);frames+=1
        if len(raw)>MAX_LINE or size>MAX_BYTES or frames>MAX_EVENTS:raise ComposerError("Local stream exceeded its limit.")
        if not raw.endswith(b"\n"):raise ComposerError("Local stream ended with incomplete event.")
        if not raw.strip():continue
        if final is not None:raise ComposerError("Unexpected data after final reply.")
        item=strict_json(raw)
        if not isinstance(item,dict):raise ComposerError("Invalid local stream event.")
        if item.get("type")=="delta":
            delta=item.get("text")
            if set(item)!={"type","text"} or not isinstance(delta,str) or not delta:
                raise ComposerError("Invalid local stream delta.")
            chars+=len(delta)
            if chars>MAX_ANSWER:raise ComposerError("Local answer exceeded text limit.")
            chunks.append(delta);on_delta(delta)
        elif item.get("type")=="final" and set(item)=={"type","result"}:
            final=item["result"]
            if not isinstance(final,dict):raise ComposerError("Invalid final local result.")
        else:raise ComposerError("Unexpected local stream event.")
    cancel.check()
    if final is None:raise ComposerError("Local stream ended before final result.")
    if type(final.get("ok")) is not bool or not isinstance(final.get("text"),str) or len(final["text"])>MAX_ANSWER:
        raise ComposerError("Invalid final local result.")
    if any(k in final for k in ("proposal","links","citations","verification","postcondition","tool_calls")):
        raise ComposerError("Unexpected non-chat result refused; no approval or action sent.")
    if "incomplete" in final and type(final["incomplete"]) is not bool:raise ComposerError("Invalid incomplete flag.")
    incomplete=final.get("incomplete") is True
    identity=final.get("model_identity")
    if "model_identity" in final and identity not in ("response_tag_matched","not_reported"):
        raise ComposerError("Unexpected local response model identity status.")
    if final["ok"] or incomplete:
        text="".join(chunks)
        if not text.strip() or final["text"]!=text or final.get("route")!=LOCAL_ROUTE or final.get("model")!=expected_model:
            raise ComposerError("Final text or local model identity did not match the visible stream.")
    if incomplete and (final["ok"] or type(final.get("finish_reason")) is not str or final["finish_reason"] not in REASONS):
        raise ComposerError("Invalid incomplete result.")
    task=final.get("task");state=""
    if isinstance(task,dict) and task.get("state") in ("done","failed","cancelled","unverified"):
        if not incomplete or task["state"]!="done":state=task["state"]
    return Answer(final["text"],final["ok"],incomplete,final.get("finish_reason") if incomplete else None,
                  expected_model if final["ok"] or incomplete else "",state,identity)

class LoopbackClient:
    # Tests subclass the allowlist for their own ephemeral synthetic server.
    # Production class and CLI accept only the two explicit Hover ports.
    allowed_ports=PORTS
    def __init__(self,port):
        if type(port) is not int or port not in self.allowed_ports:raise ComposerError("Choose a permitted Hover loopback port.")
        self.port=port;self.origin=f"http://127.0.0.1:{port}"
    def _request(self,method,path,cancel,*,token=None,body=None,stream=False):
        if (method,path) not in {("GET","/"),("GET","/api/status"),("POST","/api/chat-stream"),("POST","/api/transcribe"),("POST","/api/cancel-speech"),("POST","/api/native-calculator-preview"),("POST","/api/native-calculator-launch"),("POST","/api/native-calculator-status"),("POST","/api/native-calculator-cancel")}:
            raise ComposerError("Endpoint not available to this composer.")
        cancel.check()
        if path!="/" and (not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token)):
            raise ComposerError("Authenticated Hover session required.")
        if method=="POST":
            record=strict_json(body) if isinstance(body,bytes) else None
            if path=="/api/transcribe":
                if not isinstance(record,dict) or set(record)!={"wav","lang","allow_local","request_id"} or record["allow_local"] is not True or record["lang"] not in ("auto","en-IN","ta-IN") or not re.fullmatch(r"[a-f0-9]{32}",str(record["request_id"])) or not isinstance(record["wav"],str) or len(record["wav"])>350000:
                    raise ComposerError("Exact local microphone request required.")
            elif path.startswith("/api/native-calculator-"):
                valid_token=lambda v:isinstance(v,str) and re.fullmatch(r"[a-f0-9]{32}",v)
                if path.endswith("-preview"):
                    valid=isinstance(record,dict) and set(record)=={"project","action"} and isinstance(record["project"],str) and record["action"]=="screen.view"
                elif path.endswith("-launch"):
                    valid=isinstance(record,dict) and set(record)=={"task","challenge","confirm"} and valid_token(record["task"]) and valid_token(record["challenge"]) and record["confirm"] is True
                else:
                    valid=isinstance(record,dict) and set(record)=={"task","project"} and valid_token(record["task"]) and isinstance(record["project"],str)
                if not valid:raise ComposerError("Exact own selected-window viewer request required.")
            elif path=="/api/cancel-speech":
                if not isinstance(record,dict) or set(record)!={"request_id"} or not re.fullmatch(r"[a-f0-9]{32}",str(record["request_id"])):
                    raise ComposerError("Exact own speech cancellation required.")
            elif (not isinstance(record,dict) or set(record)!={"project","prompt","mode","allow_remote","history"}
                or record["mode"]!="local" or record["allow_remote"] is not False
                or not isinstance(record["prompt"],str) or not record["prompt"].startswith(TEXT_ONLY_PREFIX)
                or not isinstance(record["history"],list) or len(record["history"])>8):
                raise ComposerError("Only local text chat requests are permitted.")
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=CHAT_SECONDS if stream else 65 if path=="/api/transcribe" else 8)
        sock=None
        try:
            conn.connect();sock=conn.sock;cancel.attach(sock)
            headers={"Accept":"application/x-ndjson" if stream else "application/json, text/html",
                     "Cache-Control":"no-store","Connection":"close"}
            if token:headers["X-LocalFirst-Token"]=token
            if method=="POST":headers.update({"Origin":self.origin,"Content-Type":"application/json"})
            conn.request(method,path,body=body,headers=headers)
            res=conn.getresponse()
            if res.status!=200:
                res.close();raise ComposerError(f"Hover endpoint returned HTTP {res.status}; no automatic retry.")
            return conn,sock,res
        except BaseException:
            cancel.detach(sock);conn.close();raise
    def _read(self,path,cancel,token=None):
        conn,sock,res=self._request("GET",path,cancel,token=token)
        try:
            expected="text/html" if path=="/" else "application/json"
            if res.getheader("Content-Type","").split(";")[0].strip().lower()!=expected:
                raise ComposerError("Unexpected local response type.")
            raw=res.read(MAX_BYTES+1);cancel.check()
            if len(raw)>MAX_BYTES:raise ComposerError("Readiness response exceeded size limit.")
            return raw
        finally:res.close();conn.close();cancel.detach(sock)
    def authenticate(self,cancel):
        parser=TokenMeta()
        try:parser.feed(self._read("/",cancel).decode("utf-8"));parser.close()
        except UnicodeError:raise ComposerError("Hover HTML was not valid UTF-8.") from None
        token=parser.token()
        return token,parse_status(strict_json(self._read("/api/status",cancel,token)))
    def readiness(self,cancel):return self.authenticate(cancel)[1]
    def chat(self,question,project,expected,history,cancel,on_delta):
        question=typed_question(question);cancel.check()
        token,status=self.authenticate(cancel)
        if (not status.available or not expected.available or project not in status.projects
            or status.model!=expected.model or status.destination!=expected.destination):
            raise ComposerError("Readiness, project or model changed. Refresh and review before sending.")
        safe_history=[]
        for turn in list(history)[-4:]:
            if not isinstance(turn,(tuple,list)) or len(turn)!=2 or any(type(v) is not str or sensitive(v) for v in turn):continue
            safe_history.extend([{"role":"user","content":turn[0][:2000]},{"role":"assistant","content":turn[1][:2000]}])
        body=json.dumps({"project":project,"prompt":TEXT_ONLY_PREFIX+question,"mode":"local",
                         "allow_remote":False,"history":safe_history},ensure_ascii=False).encode()
        deadline=time.monotonic()+CHAT_SECONDS
        conn,sock,res=self._request("POST","/api/chat-stream",cancel,token=token,body=body,stream=True)
        # Absolute transport watchdog, local socket only. Never global Stop.
        watchdog=threading.Timer(max(0.01,deadline-time.monotonic()),Cancel._shutdown,args=(sock,))
        watchdog.daemon=True;watchdog.start()
        try:
            if res.getheader("Content-Type","").split(";")[0].strip().lower()!="application/x-ndjson":
                raise ComposerError("Local streaming response was not NDJSON.")
            return read_chat_stream(res,cancel,expected.model,on_delta,deadline)
        finally:watchdog.cancel();res.close();conn.close();cancel.detach(sock)
    def _speech_post(self,path,record,token,cancel):
        conn,sock,res=self._request("POST",path,cancel,token=token,body=json.dumps(record).encode())
        try:
            if res.getheader("Content-Type","").split(";")[0].strip().lower()!="application/json":raise ComposerError("Invalid speech result.")
            raw=res.read(32001);cancel.check()
            if len(raw)>32000:raise ComposerError("Speech result too large.")
            return strict_json(raw)
        finally:res.close();conn.close();cancel.detach(sock)
    def dictation(self,finish,cancel,emit,lang,recorder=record_pcm):
        token,status=self.authenticate(cancel)
        if not status.speech_available:raise ComposerError("Local Whisper unavailable; microphone not started.")
        try:wav=recorder(finish,cancel,lambda:emit("mic_live"))
        except MicReleaseUnconfirmed:raise ComposerMicReleaseUnconfirmed(MIC_WARNING) from None
        except MicError as exc:raise ComposerError(str(exc)) from None
        cancel.check();emit("mic_transcribing")
        token,status=self.authenticate(cancel)
        if not status.speech_available:raise ComposerError("Local Whisper unavailable; recording discarded.")
        request_id=secrets.token_hex(16)
        try:
            result=self._speech_post("/api/transcribe",{"wav":base64.b64encode(wav).decode("ascii"),"lang":lang,"allow_local":True,"request_id":request_id},token,cancel)
            if not isinstance(result,dict) or result.get("ok") is not True or result.get("route")!="local Whisper dictation" or not isinstance(result.get("text"),str) or not result["text"].strip() or len(result["text"])>6000 or sensitive(result["text"]):
                raise ComposerError("Local transcription unavailable or unsafe. No question sent.")
            return result["text"]
        finally:
            if cancel.event.is_set():
                try:self._speech_post("/api/cancel-speech",{"request_id":request_id},token,Cancel())
                except Exception:pass
    def screen_post(self,operation,record,token):
        if operation not in ("preview","launch","status","cancel"):raise ComposerError("Selected-window operation unavailable.")
        return self._speech_post("/api/native-calculator-"+operation,record,token,Cancel())
    def open_browser(self,opener=None):
        # Only an explicit UI button invokes this method.
        return bool((opener or webbrowser.open)(self.origin+"/",new=1,autoraise=True))

class ScreenController:
    """Own view-only companion task. No frames, titles or model output handled here."""
    def __init__(self,client):
        self.client=client;self.worker=None;self.stop_event=None;self.events=queue.SimpleQueue()
        self.status="Screen off · select Screen to open viewer";self.running=False;self.quarantined=False
    def start(self,project):
        if self.running or self.quarantined or not isinstance(project,str) or not project:return False
        self.running=True;self.stop_event=threading.Event();stop=self.stop_event
        self.status="Opening selected-window viewer · capture OFF"
        def emit(text):self.events.put(("status",text))
        def work():
            token=None;task=None;launch_attempted=False
            try:
                token,ready=self.client.authenticate(Cancel())
                if stop.is_set():return
                if ready.stopped or project not in ready.projects:emit("Screen unavailable · resume or select project");return
                p=self.client.screen_post("preview",{"project":project,"action":"screen.view"},token)
                if not isinstance(p,dict) or p.get("ok") is not True or p.get("launch_enabled") is not True:
                    emit("Screen unavailable · "+str(p.get("text","Native prerequisites unconfirmed"))[:180]);return
                task=p.get("task");challenge=p.get("challenge")
                if not all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{32}",x) for x in (task,challenge)):raise ComposerError("Invalid viewer preview.")
                if stop.is_set():return
                launch_attempted=True
                r=self.client.screen_post("launch",{"task":task,"challenge":challenge,"confirm":True},token)
                if not isinstance(r,dict) or r.get("ok") is not True:
                    emit("Screen launch refused or unconfirmed · no retry");return
                emit("Viewer requested · select a window and Start")
                while not stop.is_set():
                    s=self.client.screen_post("status",{"project":project,"task":task},token)
                    if not isinstance(s,dict) or s.get("ok") is not True or s.get("action")!="screen.view" or s.get("state")!="launched":
                        emit("Screen viewer closed or expired · capture unconfirmed");return
                    label={"off":"Viewer reports capture OFF · select window and Start",
                           "waiting":"Viewer reports waiting for fresh frame",
                           "live":"SCREEN LIVE · native viewer self-report",
                           "unconfirmed":"Screen state unconfirmed · check viewer"}.get(s.get("screen"),"Screen state invalid · check viewer")
                    emit(label)
                    stop.wait(.7)
            except Exception:emit("Screen connection lost · capture unconfirmed; no automatic retry")
            finally:
                cleanup_confirmed=False
                if task and token:
                    try:
                        r=self.client.screen_post("cancel",{"project":project,"task":task},token)
                        cleanup_confirmed=(type(r) is dict and r.get("ok") is True and
                                           r.get("server_verified") is False and r.get("process_cleanup_confirmed") is True)
                    except Exception:pass
                if launch_attempted and not cleanup_confirmed:
                    # A lost/invalid reply or unconfirmed process cleanup can
                    # leave an independently running viewer. Surface a typed
                    # event even after Stop and never reopen in this controller.
                    self.events.put(("screen_cleanup_uncertain",None))
                elif launch_attempted and cleanup_confirmed:
                    emit("Screen stop · owned process exited; capture release unverified")
                elif stop.is_set():
                    emit("Screen stop · no viewer launch requested")
                self.events.put(("settled",None))
        self.worker=threading.Thread(target=work,daemon=True);self.worker.start();return True
    def stop(self):
        if not self.running:return False
        self.status="Screen stop requested…";self.stop_event.set();return True
    def poll(self):
        changed=False
        for _ in range(32):
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            changed=True
            if kind=="settled":self.running=False;self.worker=None
            elif kind=="screen_cleanup_uncertain":self.quarantined=True;self.status=SCREEN_WARNING
            elif not self.quarantined and (not self.stop_event.is_set() or value.startswith("Screen stop")):self.status=value
        return changed

@dataclass(frozen=True)
class Turn:
    question:str
    answer:str
    state:str

class ComposerState:
    """One daemon worker and bounded stream mailbox; Tk never waits for HTTP."""
    def __init__(self,client):
        self.client=client;self.ready=None;self.identity=None;self.project=""
        self.status="Not connected. Refresh readiness.";self.phase="idle"
        self.turns=[];self.partial="";self.question="";self.worker=None;self.cancel=None
        self.generation=0;self.events=queue.SimpleQueue();self.closed=False;self.mic_finish=None;self.transcript=None;self.mic_quarantined=False
    @property
    def running(self):return self.worker is not None
    @property
    def mic_inflight(self):
        return self.running and self.mic_finish is not None
    @property
    def can_send(self):
        return not self.closed and not self.running and self.ready is not None and self.ready.available and self.project in self.ready.projects
    @property
    def can_mic(self):
        return (not self.closed and not self.running and not self.mic_quarantined and
                self.ready is not None and self.ready.speech_available)
    def completed_history(self):
        return tuple((t.question,t.answer) for t in self.turns if t.state=="complete" and not sensitive(t.question) and not sensitive(t.answer))[-4:]
    def choose_project(self,project):
        if self.running or self.ready is None or project not in self.ready.projects:return False
        if project!=self.project:self.turns.clear();self.partial="";self.project=project
        return True
    def clear(self):
        if self.running:return False
        self.turns.clear();self.partial="";self.question="";return True
    def _start(self,phase,fn):
        if self.closed or self.running:return False
        self.generation+=1;ident=self.generation;cancel=Cancel();self.cancel=cancel;self.phase=phase
        def emit(kind,data=None):self.events.put((ident,kind,data))
        def work():
            try:
                value=fn(cancel,emit);cancel.check();emit("result",value)
            except Cancelled:pass
            except ComposerMicReleaseUnconfirmed:
                # Failure to release is not a normal error or a successful Stop.
                # Deliver it even after cancellation, before worker settlement.
                emit("mic_release_uncertain")
            except ComposerError as exc:
                if not cancel.event.is_set():emit("error",str(exc))
            except (OSError,http.client.HTTPException,ValueError,UnicodeError):
                if not cancel.event.is_set():emit("error","Local endpoint unavailable or invalid; no complete answer. Refresh before retrying.")
            except Exception:
                if not cancel.event.is_set():emit("error","Local composer request failed; no complete answer.")
            finally:emit("settled")
        self.worker=threading.Thread(target=work,daemon=True);self.worker.start();return True
    def refresh(self):
        if self.running or self.closed:return False
        self.status="Checking local readiness…";self.ready=None
        return self._start("checking",lambda cancel,emit:self.client.readiness(cancel))
    def send(self,value):
        if not self.can_send:return False
        try:question=typed_question(value)
        except ComposerError as exc:self.status=str(exc);return False
        self.question=question;self.partial="";expected,project,history=self.ready,self.project,self.completed_history()
        self.status="Working · waiting for local model…"
        return self._start("working",lambda cancel,emit:self.client.chat(question,project,expected,history,cancel,lambda part:emit("delta",part)))
    def begin_mic(self,lang):
        if not self.can_mic or lang not in ("auto","en-IN","ta-IN"):return False
        self.mic_finish=threading.Event();self.transcript=None;self.status="Checking local microphone…"
        return self._start("mic_check",lambda cancel,emit:self.client.dictation(self.mic_finish,cancel,emit,lang))
    def finish_mic(self):
        if self.phase!="mic_live" or self.mic_finish is None:return False
        self.mic_finish.set();self.phase="mic_finishing";self.status="Stopping microphone; local transcription next…";return True
    def stop_wait(self):
        if not self.running or self.phase not in ("working","checking","mic_check","mic_live","mic_finishing","mic_transcribing"):return False
        if self.phase=="working":self._remember(Turn(self.question,"Stopped waiting; provider may still continue.","cancelled"))
        mic=self.phase.startswith("mic_");self.partial="";self.question="";self.transcript=None;self.phase="cancelling";self.status="Stop requested; waiting for own local work to release." if mic else "Stopped waiting; provider may still continue." 
        self.cancel.stop();return True
    def _remember(self,turn):self.turns.append(turn);self.turns=self.turns[-8:]
    def poll(self):
        changed=False
        for _ in range(256):
            try:ident,kind,value=self.events.get_nowait()
            except queue.Empty:break
            if ident!=self.generation or self.closed:continue
            changed=True
            if kind=="settled":
                if self.phase=="cancelling" and self.status.startswith("Stop requested"):self.status="Local stop completed; no transcript sent to chat."
                self.worker=None;self.cancel=None;self.mic_finish=None;self.phase="idle";continue
            if kind=="mic_release_uncertain":
                self.mic_quarantined=True;self.transcript=None;self.ready=None
                self.status=MIC_WARNING;self.phase="finishing";continue
            if self.phase=="cancelling":continue
            if kind=="mic_live" and self.phase=="mic_check":self.phase="mic_live";self.status="MIC ON · Listening (8s max) · Finish to transcribe";continue
            if kind=="mic_transcribing" and self.phase in ("mic_live","mic_finishing","mic_check"):self.phase="mic_transcribing";self.status="Mic stopped · local transcription…";continue
            if kind=="result" and self.phase in ("mic_finishing","mic_transcribing") and isinstance(value,str):self.transcript=value;self.status="Transcript ready · review before Send";self.phase="finishing";continue
            if kind=="delta" and self.phase=="working":
                self.partial+=value;self.status="Working · receiving local reply…"
            elif kind=="result" and self.phase=="checking" and isinstance(value,Ready):
                self.ready=value;identity=(value.model,value.destination)
                if self.identity is not None and self.identity!=identity:self.turns.clear()
                self.identity=identity
                if self.project not in value.projects:
                    self.turns.clear();self.project=value.projects[0] if len(value.projects)==1 else ""
                self.status=value.reason if self.project else value.reason+" Choose a project.";self.phase="finishing"
            elif kind=="result" and self.phase=="working" and isinstance(value,Answer):
                if value.incomplete:state="incomplete";self.status="Incomplete answer · "+REASONS[value.finish_reason]
                elif value.complete and value.model_identity=="not_reported":
                    state="unverified_model";self.status="Reply received · model tag not reported; not used as automatic context."
                elif value.complete:
                    state="complete";self.status="Reply complete · response tag matched; weights and facts unverified." if value.model_identity=="response_tag_matched" else "Reply complete · local model (not independently fact-checked)."
                else:state="failed";self.status="Request failed · no complete answer."
                self._remember(Turn(self.question,value.text,state));self.partial="";self.question="";self.phase="finishing"
            elif kind=="error":
                if self.phase=="working":self._remember(Turn(self.question,value,"failed"))
                self.partial="";self.question="";self.ready=None;self.status=value;self.phase="finishing"
        return changed
    def display_text(self):
        labels={"complete":"Hover · local reply","unverified_model":"Hover · requested model tag not reported (not used as chat context)","incomplete":"Hover · incomplete (not used as chat context)",
                "failed":"Hover · request failed","cancelled":"Hover · stopped waiting"}
        blocks=[]
        for i,t in enumerate(self.turns):
            answer=t.answer
            if i<len(self.turns)-1 and len(answer)>8000:answer=answer[:8000]+"\n[Earlier reply shortened in this window.]"
            blocks.append("You\n"+t.question+"\n\n"+labels[t.state]+"\n"+answer)
        if self.question:blocks.append("You\n"+self.question+"\n\nHover · receiving (not final)\n"+self.partial)
        return ("\n\n"+"─"*28+"\n\n").join(blocks) if blocks else "Ask a typed question. This is a separate local text conversation."
    def close(self):
        self.closed=True
        if self.cancel:self.cancel.stop()
        self.turns.clear();self.partial="";self.question="";self.transcript=None

@dataclass(frozen=True)
class WorkArea:
    left:int
    top:int
    right:int
    bottom:int
    def __post_init__(self):
        if self.right<=self.left or self.bottom<=self.top:raise ValueError("Invalid work area")
def panel_geometry(area,expanded,x=None,y=None):
    """Clamp in one Tk-coordinate space; primary-display prototype only."""
    want_w,want_h=(540,610) if expanded else (510,115)
    width,height=min(want_w,area.right-area.left),min(want_h,area.bottom-area.top)
    x=area.right-width-16 if x is None else x;y=area.top+16 if y is None else y
    return max(area.left,min(x,area.right-width)),max(area.top,min(y,area.bottom-height)),width,height

class FloatingComposer:
    """Real always-on-top Tk window; standard WM focus and keyboard access."""
    BG,PANEL,FG,MUTED,BLUE="#201c1d","#302b2b","#f1eeee","#c6bfc0","#2e6cce"
    def __init__(self,root,tk,ttk,state):
        self.root,self.tk,self.ttk,self.state=root,tk,ttk,state
        self.screen=ScreenController(state.client);self.close_pending=False;self.expanded=False;self.drag_origin=None;self.anchor=None;self.last_geometry=None;self.closed=False;self.last_display=None
        root.title("Hover · floating control");root.attributes("-topmost",True)
        # Keep the native Windows titlebar and Alt+Tab keyboard behavior.
        # No focus_force, global hotkeys or simulated OS input.
        root.resizable(False,False);root.configure(bg=self.BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",self.escape);root.bind("<Control-Return>",self.submit_key)
        for key,dx,dy in (("Left",-24,0),("Right",24,0),("Up",0,-24),("Down",0,24)):
            root.bind("<Alt-"+key+">",lambda e,x=dx,y=dy:self.move_by(x,y))
        header=tk.Frame(root,bg=self.PANEL,padx=6,pady=4);header.pack(fill="x")
        self.logo=None
        try:
            source=tk.PhotoImage(file=str(Path(__file__).with_name("hover-logo.png")))
            self.source_logo=source
            self.logo=source.subsample(max(1,source.width()//30),max(1,source.height()//30))
        except (OSError,tk.TclError):self.source_logo=None
        logo_opts={"image":self.logo} if self.logo is not None else {"text":"H"}
        logo=tk.Label(header,bg=self.PANEL,fg=self.FG,**logo_opts);logo.pack(side="left")
        self.handle=tk.Label(header,text="Hover · drag",fg=self.FG,bg=self.PANEL,font=("Segoe UI",10,"bold"),padx=3,cursor="fleur")
        self.handle.pack(side="left",fill="x",expand=True,anchor="w")
        for target in (self.handle,logo):
            target.bind("<ButtonPress-1>",self.press);target.bind("<B1-Motion>",self.drag);target.bind("<ButtonRelease-1>",self.release)
        self.mic_btn=self.button(header,"Mic",self.mic);self.mic_btn.pack(side="left",padx=1)
        self.screen_btn=self.button(header,"Screen",self.screen_click);self.screen_btn.pack(side="left",padx=1)
        self.toggle_btn=self.button(header,"Expand",self.toggle);self.toggle_btn.pack(side="left",padx=2)
        self.stop_btn=self.button(header,"Stop",self.stop,bg="#67363d");self.stop_btn.pack(side="left",padx=2)
        self.button(header,"Close",self.close).pack(side="left",padx=2)
        self.status=tk.Label(root,text="",bg=self.BG,fg=self.MUTED,anchor="w",padx=7,font=("Segoe UI",9),justify="left")
        self.status.pack(fill="x",pady=2)
        self.screen_label=tk.Label(root,text="",bg=self.BG,fg=self.FG,anchor="w",padx=7,font=("Segoe UI",9),justify="left")
        self.screen_label.pack(fill="x",pady=2)
        self.body=tk.Frame(root,bg=self.BG,padx=9,pady=4)
        self.model=tk.Label(self.body,fg=self.FG,bg=self.BG,anchor="w",justify="left",wraplength=500,font=("Segoe UI",10))
        self.model.pack(fill="x")
        self.label(self.body,"Local typed chat / optional dictation · no auto-send",self.MUTED).pack(anchor="w")
        microw=tk.Frame(self.body,bg=self.BG);microw.pack(fill="x")
        self.label(microw,"Dictation language:").pack(side="left")
        self.lang=tk.StringVar(value="auto");self.langbox=ttk.Combobox(microw,textvariable=self.lang,values=("auto","en-IN","ta-IN"),state="readonly",width=9);self.langbox.pack(side="left",padx=4)
        self.label(microw,"8s max; Finish then review",self.MUTED).pack(side="left")
        row=tk.Frame(self.body,bg=self.BG);row.pack(fill="x",pady=5)
        self.label(row,"Project:").pack(side="left")
        self.project_var=tk.StringVar(value="")
        self.project_box=ttk.Combobox(row,textvariable=self.project_var,state="readonly",width=16)
        self.project_box.pack(side="left",padx=5);self.project_box.bind("<<ComboboxSelected>>",self.choose_project)
        self.refresh_btn=self.button(row,"Refresh",self.refresh);self.refresh_btn.pack(side="left",padx=3)
        self.clear_btn=self.button(row,"Clear window",self.clear);self.clear_btn.pack(side="left",padx=3)
        self.label(self.body,"Window only · last 4 completed turns (2,000 chars/message)",self.MUTED).pack(anchor="w")
        frame=tk.Frame(self.body,bg=self.PANEL);frame.pack(fill="both",expand=True,pady=5)
        scroll=tk.Scrollbar(frame);scroll.pack(side="right",fill="y")
        self.answer=tk.Text(frame,height=10,wrap="word",bg=self.PANEL,fg=self.FG,padx=8,pady=6,
                            insertbackground=self.FG,bd=0,takefocus=True,font=("Segoe UI",10),yscrollcommand=scroll.set,state="disabled")
        self.answer.pack(side="left",fill="both",expand=True);scroll.configure(command=self.answer.yview)
        self.label(self.body,"Message (Ctrl+Enter to send)").pack(anchor="w")
        self.prompt=tk.Text(self.body,height=4,wrap="word",bg=self.PANEL,fg=self.FG,padx=8,pady=6,
                            insertbackground=self.FG,bd=1,font=("Segoe UI",11),takefocus=True)
        self.prompt.pack(fill="x",pady=(3,5))
        for widget in (self.answer,self.prompt):
            widget.bind("<Tab>",lambda e:self.traverse(e,False));widget.bind("<Shift-Tab>",lambda e:self.traverse(e,True))
        bottom=tk.Frame(self.body,bg=self.BG);bottom.pack(fill="x")
        self.button(bottom,"Open Hover",self.open_hover).pack(side="left")
        self.send_btn=self.button(bottom,"Send",self.send,bg=self.BLUE);self.send_btn.pack(side="right")
        self.render_geometry(initial=True);self.state.refresh();self.redraw();self.tick()
    def label(self,parent,text,color=None):
        return self.tk.Label(parent,text=text,bg=self.BG,fg=color or self.FG,anchor="w",font=("Segoe UI",9))
    def button(self,parent,text,command,bg=None):
        return self.tk.Button(parent,text=text,command=command,bg=bg or self.PANEL,fg=self.FG,
                              activebackground="#494444",activeforeground=self.FG,disabledforeground="#8d8787",
                              relief="flat",padx=5,pady=4,takefocus=True,highlightthickness=1,highlightcolor="#84a8e9",font=("Segoe UI",9))
    def workarea(self):
        # One Tk coordinate space; reserve bottom margin for system chrome.
        return WorkArea(0,0,self.root.winfo_screenwidth(),max(1,self.root.winfo_screenheight()-40))
    def render_geometry(self,initial=False):
        anchor=self.anchor if not initial and self.anchor is not None else (None,None)
        x,y,w,h=panel_geometry(self.workarea(),self.expanded,*anchor)
        if self.anchor is None:self.anchor=(x,y)
        self.last_geometry=(x,y);self.root.geometry(f"{w}x{h}+{x}+{y}");self.status.configure(wraplength=max(100,w-15));self.screen_label.configure(wraplength=max(100,w-15));self.model.configure(wraplength=max(100,w-22))
        self.toggle_btn.configure(text="Collapse" if self.expanded else "Expand")
        if self.expanded:self.body.pack(fill="both",expand=True)
        else:self.body.pack_forget()
    def toggle(self):
        actual=(self.root.winfo_x(),self.root.winfo_y())
        if self.last_geometry is not None and any(abs(a-b)>24 for a,b in zip(actual,self.last_geometry)):self.anchor=actual
        self.expanded=not self.expanded;self.render_geometry();self.redraw()
        if self.expanded:self.prompt.focus_set()
    def press(self,event):
        self.drag_origin=(event.x_root,event.y_root,self.root.winfo_x(),self.root.winfo_y())
    def drag(self,event):
        if self.drag_origin is not None:
            ox,oy,wx,wy=self.drag_origin
            x,y,w,h=panel_geometry(self.workarea(),self.expanded,wx+event.x_root-ox,wy+event.y_root-oy)
            self.anchor=(x,y);self.last_geometry=(x,y);self.root.geometry(f"{w}x{h}+{x}+{y}")
    def release(self,_):self.drag_origin=None
    def move_by(self,dx,dy):
        x,y,w,h=panel_geometry(self.workarea(),self.expanded,self.root.winfo_x()+dx,self.root.winfo_y()+dy)
        self.anchor=(x,y);self.last_geometry=(x,y);self.root.geometry(f"{w}x{h}+{x}+{y}");return "break"
    def traverse(self,event,reverse):
        (event.widget.tk_focusPrev() if reverse else event.widget.tk_focusNext()).focus_set();return "break"
    def submit_key(self,_):
        if self.expanded:self.send()
        return "break"
    def escape(self,_):
        if self.state.running or self.screen.running:self.stop()
        elif self.expanded:self.toggle()
        return "break"
    def choose_project(self,_):
        if not self.close_pending:self.state.choose_project(self.project_var.get())
        self.redraw()
    def clear(self):
        if not self.close_pending:self.state.clear()
        self.redraw()
    def refresh(self):
        if not self.close_pending:self.state.refresh()
        self.redraw()
    def send(self):
        if self.close_pending:return
        if self.state.send(self.prompt.get("1.0","end-1c")):self.prompt.delete("1.0","end")
        self.redraw()
    def mic(self):
        if self.close_pending:return
        if self.state.phase=="mic_live":self.state.finish_mic()
        elif not self.state.running:
            if self.prompt.get("1.0","end-1c"):
                self.state.status="Clear the current draft before recording."
            else:self.state.begin_mic(self.lang.get())
        self.redraw()
    def screen_click(self):
        if self.close_pending:return
        if self.screen.running:self.screen.stop()
        elif self.state.ready and not self.state.ready.stopped and self.state.project:self.screen.start(self.state.project)
        self.redraw()
    def stop(self):self.state.stop_wait();self.screen.stop();self.redraw()
    def open_hover(self):
        if self.close_pending:return
        try:
            if not self.state.client.open_browser():self.state.status="Could not open Hover; use its local browser address."
        except (OSError,webbrowser.Error):self.state.status="Could not open Hover; use its local browser address."
        self.redraw()
    def redraw(self):
        # Keep a compact one-line status; expansion shows the full details.
        text=self.state.status
        if not self.expanded:
            if self.state.phase=="working":text="Working · local reply"
            elif self.state.phase=="checking":text="Checking local readiness…"
            elif self.state.phase=="cancelling":text="Stop requested · waiting for release"
            elif self.state.phase.startswith("mic_") or text.startswith(("Transcript ready","Microphone","Eight-second","Mic stopped")):pass
            elif text.startswith("Incomplete"):text="Incomplete answer · expand for details"
            elif text.startswith("Reply complete"):text="Local reply complete"
            elif self.state.can_send:text="Ready · local model"
            else:text="Unavailable · expand for details"
        if self.close_pending:text="Closing · waiting for own capture/voice work to settle"
        if self.state.mic_quarantined:
            # Keep the warning visible even after refresh/chat/clear changes
            # ordinary status. Avoid implying the microphone is off.
            text=MIC_WARNING
        self.status.configure(text=text,fg="#ff858b" if self.state.mic_quarantined else self.MUTED)
        screen_uncertain=getattr(self.screen,"quarantined",False) is True
        self.screen_label.configure(text=SCREEN_WARNING if screen_uncertain else self.screen.status,fg="#ff858b" if screen_uncertain or self.screen.status.startswith("SCREEN LIVE") else self.FG)
        ready=self.state.ready
        self.model.configure(text=(f"Local model: {ready.model or 'Unavailable'} · {ready.destination or 'Not configured'}" if ready else "Local model: readiness unconfirmed"))
        self.project_box.configure(values=ready.projects if ready else (),state="disabled" if self.close_pending or self.state.running or self.screen.running else "readonly")
        if self.project_var.get()!=self.state.project:self.project_var.set(self.state.project)
        self.send_btn.configure(state="normal" if self.state.can_send and not self.close_pending else "disabled")
        self.stop_btn.configure(state="normal" if self.screen.running or (self.state.running and self.state.phase in ("working","checking","mic_check","mic_live","mic_finishing","mic_transcribing")) else "disabled")
        self.screen_btn.configure(text="Screen !" if screen_uncertain else "Stop view" if self.screen.running else "Screen",state="normal" if not screen_uncertain and (self.screen.running or (ready and not ready.stopped and self.state.project and not self.close_pending)) else "disabled",bg="#9b323d" if screen_uncertain or self.screen.status.startswith("SCREEN LIVE") else self.PANEL)
        self.mic_btn.configure(text="Mic !" if self.state.mic_quarantined else ("Finish" if self.state.phase=="mic_live" else "Mic"),state="normal" if not self.close_pending and not self.state.mic_quarantined and (self.state.phase=="mic_live" or self.state.can_mic) else "disabled",bg="#9b323d" if self.state.phase=="mic_live" or self.state.mic_quarantined else self.PANEL)
        self.langbox.configure(state="disabled" if self.close_pending or self.state.running else "readonly")
        self.refresh_btn.configure(state="disabled" if self.close_pending or self.state.running else "normal")
        self.clear_btn.configure(state="disabled" if self.close_pending or self.state.running else "normal")
        display=self.state.display_text()
        if display!=self.last_display:
            self.last_display=display;self.answer.configure(state="normal");self.answer.delete("1.0","end")
            self.answer.insert("1.0",display);self.answer.configure(state="disabled");self.answer.see("end")
    def tick(self):
        if self.closed:return
        screen_changed=self.screen.poll()
        state_changed=self.state.poll()
        if self.close_pending:
            # Poll both workers before deciding on teardown; the mic's
            # uncertainty event must not be lost if screen settles first.
            self.state.transcript=None
            if not self.screen.running and not self.state.mic_inflight:
                self.close_pending=False
                if not self.state.mic_quarantined and getattr(self.screen,"quarantined",False) is not True:
                    self._finish_close();return
                # Keep the failure visible; only a fresh explicit Close
                # disposes of the window. No claim of hardware release.
                self.redraw()
            elif screen_changed or state_changed:self.redraw()
        elif state_changed or screen_changed:
            if self.state.transcript is not None:
                transcript=self.state.transcript;self.state.transcript=None
                if not self.prompt.get("1.0","end-1c"):
                    self.prompt.insert("1.0",transcript)
                    if not self.expanded:self.toggle()
                else:self.state.status="Draft changed; transcript discarded. No message sent."
            self.redraw()
        self.root.after(70,self.tick)
    def _finish_close(self):
        if not self.closed:
            self.closed=True;self.state.close();self.root.destroy()
    def close(self):
        if self.closed or self.close_pending:return
        if self.screen.running or self.state.mic_inflight:
            self.close_pending=True;self.screen.stop();self.state.stop_wait()
            # A completed result may be queued but not yet settled. Cancel
            # its own worker and discard the draft even in finishing phase.
            if self.state.mic_inflight and self.state.cancel:self.state.cancel.stop()
            self.state.transcript=None;self.redraw();return
        self._finish_close()

# The launcher supplies a separate, per-child readiness token on its fixed CLI.
# No user data, HWND, geometry coordinates, prompt, model output or network message.
READY_PREFIX=b"HOVER_NATIVE_READY_V1 "
READY_SUFFIX=b" mapped-viewable-nontrivial\n"

def own_window_ready(root):
    """Tk's own mapping/geometry report, not independent screen verification."""
    try:
        return (bool(root.winfo_exists()) and bool(root.winfo_ismapped()) and
                bool(root.winfo_viewable()) and root.winfo_width()>1 and root.winfo_height()>1)
    except Exception:
        return False

def readiness_frame(token):
    if not isinstance(token,str) or not re.fullmatch(r"[0-9a-f]{32}",token):
        raise ValueError("Invalid own launch token")
    return READY_PREFIX+token.encode("ascii")+READY_SUFFIX

class ChildReadinessReporter:
    def __init__(self,root,token,*,write=os.write,close=os.close,clock=time.monotonic):
        self.root=root;self.frame=readiness_frame(token);self.write=write;self.close=close
        self.clock=clock;self.deadline=clock()+8.0;self.done=False
    def finish(self,ready=False):
        if self.done:return
        self.done=True
        try:
            if ready:self.write(1,self.frame)
        except OSError:pass
        finally:
            try:self.close(1)
            except OSError:pass
    def check(self):
        if self.done:return
        if self.clock()>=self.deadline:self.finish();return
        if own_window_ready(self.root):self.finish(True);return
        try:self.root.after(50,self.check)
        except Exception:self.finish()

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",required=True,type=int,choices=PORTS,help="Select an already running Hover loopback server")
    parser.add_argument("--ready-token",help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if args.ready_token is not None and not re.fullmatch(r"[0-9a-f]{32}",args.ready_token):
        parser.error("Invalid own launch token")
    if sys.platform!="win32":
        print("Native Hover composer is Windows-only; no desktop action performed.",file=sys.stderr);return 2
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError:
        print("Tkinter unavailable; use existing Hover browser chat.",file=sys.stderr);return 2
    reporter=None
    try:
        root=tk.Tk();FloatingComposer(root,tk,ttk,ComposerState(LoopbackClient(args.port)))
        if args.ready_token is not None:
            # Windows CRT otherwise translates LF to CRLF on a text-mode pipe.
            import msvcrt
            msvcrt.setmode(1,os.O_BINARY)
            reporter=ChildReadinessReporter(root,args.ready_token);root.after(50,reporter.check)
        root.mainloop()
    except (tk.TclError,OSError):
        print("Native composer could not initialize; no capture or control started.",file=sys.stderr);return 2
    finally:
        if reporter is not None:reporter.finish()
    return 0
if __name__=="__main__":raise SystemExit(main())
