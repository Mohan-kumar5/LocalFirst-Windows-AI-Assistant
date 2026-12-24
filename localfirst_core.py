"""Assistant orchestration. Model output is never interpreted as executable instructions."""
from dataclasses import asdict
from pathlib import Path
import os
import re
import subprocess
import threading
import time
from urllib.parse import quote_plus
from localfirst_policy import PolicyError, ApprovalStore, calculate, note_filename, sensitive, write_new_note
from localfirst_workspace import Registry
from localfirst_models import LoopbackModels,ModelError
from localfirst_web import fetch_source

HELP="Offline tools: /calc 2*(3+4), /find project query, /read relative/file.md, /note title | text (approval), /open notepad or /open calculator (approval), /web search terms (browser link), /source official documentation URL, /ask question (local citations or local model). Select Local model or Free gateway for conversational AI. Free gateway sends only the typed message after explicit consent."
APP_NAMES={'notepad':'notepad.exe','calculator':'calc.exe'}

def open_app(app):
    if app not in APP_NAMES:raise PolicyError("Application not allowed")
    if os.name!='nt':raise PolicyError("Windows application launch unavailable")
    system=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/APP_NAMES[app]
    if not system.is_file():raise PolicyError("Application not installed")
    subprocess.Popen([str(system)],shell=False,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return f"Launched {app}."

class LocalFirst:
    def __init__(self,workspace_root,models=None,launcher=open_app):
        self.registry=Registry(workspace_root)
        self.models=models or LoopbackModels()
        self.approvals=ApprovalStore()
        self.launcher=launcher
        self.audit=[]
        self.audit_lock=threading.Lock()
        self.generation=0
    def record(self,kind,route,ms,ok):
        # Intentionally no message, file contents, secrets, URLs or user identifiers.
        with self.audit_lock:
            self.audit.append({'kind':kind,'route':route,'latency_ms':round(ms,2),'ok':ok,'time':round(time.time())})
            self.audit=self.audit[-100:]
    def status(self):
        return {'projects':self.registry.projects(),'models':self.models.status(),'stopped':self.approvals.stopped,'audit':list(self.audit[-10:])}
    def stop(self):
        self.approvals.stop();self.generation+=1
        return {'ok':True,'stopped':True}
    def resume(self):
        self.approvals.resume()
        return {'ok':True,'stopped':False}
    def _result(self,text,route,t,*,citations=None,proposal=None,links=None,ok=True,model=None,tokens=None):
        ms=(time.perf_counter()-t)*1000
        result={'ok':ok,'text':text,'route':route,'latency_ms':round(ms,2)}
        if citations is not None:result['citations']=citations
        if proposal is not None:result['proposal']={'id':proposal.id,'digest':proposal.digest,'action':proposal.action,'payload':proposal.payload}
        if links is not None:result['links']=links
        if model:result['model']=model
        if tokens is not None:result['completion_tokens']=tokens
        self.record('chat',route,ms,ok)
        return result
    def chat(self,project,prompt,mode='offline',allow_remote=False,history=None):
        t=time.perf_counter(); gen=self.generation
        route='offline'
        try:
            if self.approvals.stopped:raise PolicyError("Emergency stop active. Resume first.")
            if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>8000:raise PolicyError("Enter a prompt up to 8000 characters")
            if mode not in ('offline','local','gateway','auto'):raise PolicyError("Invalid model mode")
            if sensitive(prompt):raise PolicyError("Potential secret detected; remove credentials before using the assistant")
            ws=self.registry.get(project)
            cmd,_,arg=prompt.strip().partition(' ')
            if not cmd.startswith('/'):
                if re.match(r'(?i)^(?:calculate|compute)\s+',prompt.strip()):
                    cmd='/calc';arg=re.sub(r'(?i)^(?:calculate|compute)\s+','',prompt.strip())
                elif prompt.strip().endswith('=') and re.fullmatch(r'[0-9+*/(). %\-]+=',prompt.strip()):
                    cmd='/calc';arg=prompt.strip()[:-1]
            cmd=cmd.casefold()
            if cmd=='/help':return self._result(HELP,route,t)
            if cmd=='/calc':return self._result(str(calculate(arg)), 'local calculator',t)
            if cmd=='/find' or cmd=='/ask':
                hits=ws.search(arg)
                evidence=[h.as_dict() for h in hits]
                if cmd=='/ask' and (mode=='local' or (mode=='auto' and self.models.status().get('local_available'))) and hits:
                    reply=self.models.complete(arg,'local',context='\n\n'.join(f'{h.path}:{h.start}-{h.end}\n{h.text}' for h in hits))
                    if gen!=self.generation or self.approvals.stopped:raise PolicyError("Request stopped; response discarded")
                    return self._result(reply.text,reply.route,t,citations=evidence,model=reply.model,tokens=reply.tokens)
                return self._result("Matching local excerpts (not a generated answer):" if hits else "No matching project text.",'local retrieval',t,citations=evidence)
            if cmd=='/read':
                body=ws.read(arg.strip())
                return self._result(body[:5000]+('\n[truncated]' if len(body)>5000 else ''),'local file read',t,citations=[{'path':arg.strip(),'lines':'document excerpt'}])
            if cmd=='/note':
                title,sep,body=arg.partition('|')
                if not sep:raise PolicyError("Use /note title | content")
                title=title.strip();body=body.strip();note_filename(title)
                if not body or len(body)>8000 or sensitive(body):raise PolicyError("Invalid note body")
                p=self.approvals.propose(project,'new_note',{'title':title,'body':body})
                return self._result("Review this exact new note. Nothing has been written.",'approval required',t,proposal=p)
            if cmd=='/open':
                app=arg.strip().casefold()
                if app not in APP_NAMES:raise PolicyError("Allowed apps: notepad, calculator")
                p=self.approvals.propose(project,'open_app',{'app':app})
                return self._result(f"Review opening {app}. No app has been launched.",'approval required',t,proposal=p)
            if cmd=='/source':
                source=fetch_source(arg.strip())
                return self._result(source['title']+'\n\n'+source['excerpt'],'explicit public documentation read',t,links=[{'label':'Read original source','url':source['url']}])
            if cmd=='/web':
                if not arg.strip() or len(arg)>300:raise PolicyError("Use /web followed by a public search query")
                query=quote_plus(arg)
                links=[{'label':'Open Google search','url':'https://www.google.com/search?q='+query},
                       {'label':'Open DuckDuckGo search','url':'https://duckduckgo.com/?q='+query}]
                return self._result("Search links prepared locally. Clicking a link sends your query to that search service; no web retrieval has occurred yet.",'browser search handoff',t,links=links)
            if cmd.startswith('/'):raise PolicyError("Unknown command. Use /help.")
            if mode=='auto':
                status=self.models.status()
                # Complex requests may choose the authorized free gateway ONLY with
                # per-message consent. Local documents never enter the gateway.
                complex_task=bool(re.search(r'(?i)\b(reason|debug|code|proof|calculate|compare|analyze|analyse|design|plan)\b',prompt))
                if allow_remote and status.get('gateway_configured') and (complex_task or not status.get('local_available')):
                    mode='gateway'
                else:
                    mode='local' if status.get('local_available') else 'offline'
            if mode=='offline':return self._result("No generative model was used. "+HELP,'offline tools only',t)
            if mode=='gateway':
                if not allow_remote:raise PolicyError("Choose the per-message remote consent checkbox")
                reply=self.models.complete(prompt,mode,allow_remote=True)
            else:
                hist=[]
                if history is not None:
                    if not isinstance(history,list):raise PolicyError("Invalid chat history")
                    for item in history[-8:]:
                        if not isinstance(item,dict) or item.get('role') not in ('user','assistant') or not isinstance(item.get('content'),str):raise PolicyError("Invalid history item")
                        if sensitive(item['content']):raise PolicyError("Potential secret in history")
                        hist.append({'role':item['role'],'content':item['content'][:2000]})
                reply=self.models.complete(prompt,'local',history=hist)
            if gen!=self.generation or self.approvals.stopped:raise PolicyError("Request stopped; response discarded")
            return self._result(reply.text,reply.route,t,model=reply.model,tokens=reply.tokens)
        except (PolicyError,ModelError,OSError) as e:
            # Errors from OS may include private paths; use generic text for OSError.
            return self._result(str(e) if not isinstance(e,OSError) else "Local operation could not be completed",route,t,ok=False)
    def approve(self,project,ident,digest,approve):
        t=time.perf_counter()
        try:
            if type(approve) is not bool:raise PolicyError("Explicit approval or denial required")
            with self.approvals.lock:
                p=self.approvals.take(ident,project,approve,digest)
                if p is None:return self._result("Action denied. Nothing changed.",'denied',t)
                if self.approvals.stopped:raise PolicyError("Emergency stop active")
                if p.action=='new_note':
                    path=write_new_note(self.registry.get(project).root,p.payload['title'],p.payload['body'])
                    return self._result("Created new note: "+path,'approved file write',t)
                if p.action=='open_app':
                    return self._result(self.launcher(p.payload['app']),'approved app launch',t)
                raise PolicyError("Unknown action")
        except (PolicyError,OSError) as e:return self._result(str(e) if not isinstance(e,OSError) else "Action failed; no existing file was overwritten",'approval refused',t,ok=False)
    def vision(self,frame,prompt,allow_local):
        t=time.perf_counter();gen=self.generation
        try:
            if self.approvals.stopped or allow_local is not True:raise PolicyError("Explicit local screen analysis consent required")
            reply=self.models.vision(frame,prompt)
            if gen!=self.generation or self.approvals.stopped:raise PolicyError("Stopped; screen analysis discarded")
            return self._result(reply.text,reply.route,t,model=reply.model,tokens=reply.tokens)
        except (PolicyError,ModelError) as e:return self._result(str(e),'local vision blocked',t,ok=False)



