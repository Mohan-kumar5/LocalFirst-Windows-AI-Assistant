"""Assistant orchestration. Model output is never interpreted as executable instructions."""
from dataclasses import asdict
from pathlib import Path
import os
import base64,hashlib
import re
import secrets
import subprocess
import threading
import time
from urllib.parse import quote_plus
from localfirst_policy import PolicyError, ApprovalStore, calculate, note_filename, sensitive, write_new_note, verify_new_note
from localfirst_workspace import Registry
from hover_code_map import build_code_map
from hover_code_preview import CodePreviewStore
from hover_excerpt_review import prepare_excerpt_review
from hover_ocr_question import prepare_ocr_question
from hover_ocr_harmonics import calculate_reviewed_harmonics,review_payload
from hover_apf_compare import summarize_apf_comparison
from hover_voltage_events import summarize_voltage_events
from hover_voltage_sequence import summarize_voltage_sequences
from hover_threephase_power import summarize_threephase_power
from hover_haar_transients import summarize_haar_transients
from hover_dc_energy import summarize_dc_energy
from localfirst_models import LoopbackModels,ModelError
from hover_continuation import build_continuation
from localfirst_web import fetch_source
from localfirst_speech import LocalSpeech,SpeechError
from localfirst_jobs import execute_plan,summarize_csv,summarize_current_thd,summarize_waveform_power,summarize_waveform_harmonics
from localfirst_simulation import simulate_rc
from localfirst_agents import AgentRegistry
from localfirst_plugins import PluginRegistry,BY_ID
from localfirst_xlsx import preview_xlsx
from localfirst_docx import preview_docx
from localfirst_pptx import preview_pptx
from localfirst_pdf import preview_pdf
from localfirst_github import PublicGitHub,AuthorizedGitHub
from localfirst_crossref import PublicCrossref,doi
from hover_task_state import TaskLedger
from localfirst_units import natural_conversion,convert_units
from localfirst_power import calculate_power3

HELP="Offline tools: /csv-dcenergy {\"file\":\"energy.csv\"} (signed sampled V/I energy and time-weighted power), /csv-haar {\"file\":\"current.csv\",\"baseline_samples\":8,\"sigma_multiplier\":6,\"minimum_detail_a\":0.1} (sampled sliding Haar current change candidates), /csv-powerabc {\"file\":\"power.csv\",\"fundamental_hz\":50} (synchronized four-wire ABC power and inferred neutral RMS), /csv-sequences {\"file\":\"phases.csv\",\"fundamental_hz\":50} (fundamental ABC voltage symmetrical components), /csv-waveevents {\"file\":\"events.csv\",\"fundamental_hz\":50,\"periods_per_window\":1,\"nominal_voltage_v\":100,\"lower_ratio\":0.9,\"upper_ratio\":1.1} (sampled voltage RMS events), /csv-apfcompare {\"file\":\"apf-prospective-public.csv\",\"expected_sha256\":\"<exact hash>\"} (paired APF simulation comparison), /docx {\"file\":\"report.docx\"} (plain body preview), /pptx {\"file\":\"slides.pptx\"} (stored slide shape text), /pdf {\"file\":\"report.pdf\"} (optional POSIX-only text preview), /xlsx {\"file\":\"report.xlsx\",\"sheet\":1} (read-only visible cell preview), /simulate rc {explicit SI parameters} (ideal RC step response, numerical verification), /verify [{\"check\":\"calc\",\"expression\":\"7*8\",\"equals\":56}], /csv-summary {\"file\":\"samples.csv\",\"column\":\"voltage\"} (read-only sampled statistics and RMS), /csv-wavepower {\"file\":\"waveform.csv\"} (Offline synchronized V/I RMS, P, VA and signed sample PF), /csv-waveharmonics {\"file\":\"waveform.csv\",\"fundamental_hz\":50,\"orders\":[5,7]} (Offline integer-period waveform harmonic RMS and limited THD), /csv-thd {\"file\":\"harmonics.csv\",\"orders\":[5,7]} (explicit RMS current harmonic orders, limited-order THD; or before_file,after_file,orders comparison), /verify also supports csv_rows, csv_metric (sum, mean, min, max), and csv_compare (mean_abs_error, max_abs_error, mean_signed_error of two aligned columns) on scoped CSV files, json_scalar and json_count on scoped JSON files using JSON pointers, /calc 2*(3+4), /convert 2.5 kW to W (same unit family; exact local conversion), /power3 {explicit line-line RMS voltage, line RMS current, PF and sign} (balanced sinusoidal load), /find project query, /code-map Python symbol or question (read-only signatures; no execution), /code-snapshot {file,start,end} (selected .py/.m/.v/.sv/.c/.cpp/.cc/.cxx/.h/.hpp lines + raw digest, no writes), /code-preview {file,snapshot,sha256,search,replace} (one exact unique line edit preview, no write/execute), /code-review (use exact draft from a fresh code snapshot; local model explanation only), /read relative/file.md, /note title | text (approval), /open notepad or /open calculator (approval), /web search terms (browser link), /source official documentation URL, /github owner/repo (sends only public repository name to GitHub; no account), /doi public-doi (sends only the entered DOI and network metadata to Crossref; bibliographic metadata only, no model), /ask question (local citations or local model). Select Local model or Free gateway for conversational AI. Free gateway sends only the typed message after explicit consent. You may also type or review a transcript of open calculator or open notepad, then Send; the exact action still requires approval."
APP_NAMES={'notepad':'notepad.exe','calculator':'calc.exe'}

# Deliberate full-utterance aliases, not a flexible action parser. They are
# matched only when the user explicitly submits the chat composer (including a
# reviewed final transcript). No background/partial speech dispatch.
FAST_APP_PHRASES = {
    phrase: app for app in APP_NAMES for phrase in (
        f"open {app}", f"launch {app}", f"please open {app}",
        f"open {app} please", f"{app} open pannunga",
        f"{app} open பண்ணுங்க", f"{app} திற",
    )
}
FAST_APP_PHRASES.update({"கால்குலேட்டரை திற":"calculator","நோட்பேடை திற":"notepad"})

def fast_app_request(prompt):
    """Return a fixed allowlist key, never a command line or authorization."""
    if type(prompt) is not str or not 1 <= len(prompt) <= 100:
        return None
    # No newlines, tabs, hidden controls, questions, punctuation chains,
    # negations, quoted commands, unknown targets or arbitrary app paths.
    text=prompt.strip(" ").casefold()
    if text.endswith("."):text=text[:-1].rstrip(" ")
    return FAST_APP_PHRASES.get(text)


def fast_arithmetic(prompt):
    """Recognize only unambiguous, bounded math; never infer an executable tool.
    Calculation still passes through the existing safe AST evaluator.
    """
    text=prompt.strip()
    if len(text)>180 or text.startswith('/'):return None
    prefix=re.match(r"(?i)^(?:calculate|compute|what is|what's)\s+",text)
    has_equals=text.endswith('=')
    if prefix:text=text[prefix.end():]
    text=text.rstrip(' ?=').strip()
    number=r"[-+]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
    words=re.fullmatch(rf"({number})\s+(plus|minus|times|multiplied by|divided by)\s+({number})",text,re.I)
    if words:
        op={'plus':'+','minus':'-','times':'*','multiplied by':'*','divided by':'/'}[words[2].lower()]
        return '('+words[1]+')'+op+'('+words[3]+')'
    if not prefix and not has_equals:return None
    text=text.translate(str.maketrans({'×':'*','÷':'/','−':'-'}))
    if re.fullmatch(r"[0-9+*/(). %\-]+",text) and re.search(r"[+*/%\-]",text):return text
    return None

def open_app(app):
    if app not in APP_NAMES:raise PolicyError("Application not allowed")
    if os.name!='nt':raise PolicyError("Windows application launch unavailable")
    system=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/APP_NAMES[app]
    if not system.is_file():raise PolicyError("Application not installed")
    subprocess.Popen([str(system)],shell=False,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return f"Launch request submitted for {app}; window not independently verified."

class LocalFirst:
    def __init__(self,workspace_root,models=None,launcher=open_app,speech=None):
        from hover_local_ocr import LocalOCR
        self.ocr=LocalOCR();self.ocr_requests={};self.ocr_cancelled={};self.ocr_request_lock=__import__("threading").Lock();self.ocr_receipt=None
        self.registry=Registry(workspace_root)
        self.models=models or LoopbackModels()
        self.approvals=ApprovalStore()
        self.agents=AgentRegistry()
        from hover_slot_labels import SlotLabels
        self.slot_labels=SlotLabels(workspace_root)
        self.plugins=PluginRegistry()
        self.github=PublicGitHub()
        self.crossref=PublicCrossref()
        self.authorized_github=AuthorizedGitHub()
        self.launcher=launcher
        self.speech=speech or LocalSpeech()
        self.audit=[]
        self.audit_lock=threading.Lock()
        self.generation=0
        self.tasks=TaskLedger()
        self.code_previews=CodePreviewStore()
        self.continuation=None;self.chat_epoch=0
    def record(self,kind,route,ms,ok):
        # Intentionally no message, file contents, secrets, URLs or user identifiers.
        with self.audit_lock:
            self.audit.append({'kind':kind,'route':route,'latency_ms':round(ms,2),'ok':ok,'time':round(time.time())})
            self.audit=self.audit[-100:]
    def status(self):
        with self.approvals.lock:
            if self.continuation and time.monotonic()>self.continuation['expires']:self.continuation=None
        models=self.models.status();stopped=self.approvals.stopped
        return {'projects':self.registry.projects(),'models':models,'stopped':stopped,'speech':self.speech.status(),'ocr_available':self.ocr.ready() and not stopped,'ocr_layout_available':getattr(self.ocr,'layout_supported',False) is True and self.ocr.ready() and not stopped,'ocr_engine':self.ocr.engine_name if type(getattr(self.ocr,'engine_name',None)) is str else 'unavailable','audit':list(self.audit[-10:]),'agents':self.plugins.agent_snapshot(self.agents.snapshot(models,windows=os.name=='nt',stopped=stopped)),
                'plugins':self.plugins.snapshot(windows=os.name=='nt',stopped=stopped),'tasks':self.tasks.snapshot()}
    def check_gateway(self):
        if self.approvals.stopped:return {"ok":False,"text":"Emergency stop active; no connection check performed."}
        try:
            result=self.models.check_gateway()
            if self.approvals.stopped:return {"ok":False,"text":"Connection check interrupted."}
            return result
        except (ModelError,AttributeError) as exc:
            return {"ok":False,"text":str(exc) if isinstance(exc,ModelError) else "Connection check unavailable."}
    def github_account_preview(self,repo,consent):
        if type(repo) is not str or consent is not True or len(repo)>140:
            return {"ok":False,"text":"Select one repository and explicitly authorize this read."}
        generation=self.generation
        def active():return generation==self.generation and not self.approvals.stopped and self.plugins.current(lease)
        try:
            lease=self.plugins.acquire("/github")
            if not active():raise PolicyError("Preview stopped.")
            result=self.authorized_github.fetch(repo,should_continue=active)
            if not active():raise PolicyError("Preview stopped; result discarded.")
            return {"ok":True,"text":result}
        except PolicyError as exc:return {"ok":False,"text":str(exc)}
    def local_slot_labels(self):
        try:return {"ok":True,**self.slot_labels.read()}
        except (PolicyError,OSError):return {"ok":False,"text":"Local labels unavailable; no account state changed."}
    def rename_slot_label(self,provider,slot,label,revision):
        with self.approvals.lock:
            if self.approvals.stopped:return {"ok":False,"text":"Stop active; no label changed."}
            try:return {"ok":True,**self.slot_labels.rename(provider,slot,label,revision)}
            except (PolicyError,OSError):return {"ok":False,"text":"Local label edit refused or result unconfirmed. Reload before retrying; no account route changed."}
    def agent_preferences(self,preferences,profiles):
        if self.approvals.stopped:return {'ok':False,'text':'Emergency stop active; no preferences changed.'}
        try:return self.agents.configure(preferences,profiles)
        except PolicyError as exc:return {'ok':False,'text':str(exc)}
    def plugin_preferences(self,id,enabled,revision):
        try:
            # Same lock as proposal creation/approval to make revocation
            # atomic with respect to new approval-based effects.
            with self.approvals.lock:
                if self.approvals.stopped:raise PolicyError("Emergency stop active; no plugins changed")
                changed=self.plugins.configure(id,enabled,revision)
                if changed and not enabled:
                    self.approvals.revoke_actions(BY_ID[id].actions)
                    self.tasks.revoke_actions(BY_ID[id].actions)
                    if id=="documents":self.code_previews.clear()
                    if id=="verification":
                        with self.ocr_request_lock:self.ocr_receipt=None
                return {"ok":True,"text":"Session plugin setting updated; existing permission checks remain.",
                        "plugins":self.plugins.snapshot(windows=os.name=="nt")}
        except PolicyError as exc:return {"ok":False,"text":str(exc)}
    def stop(self):
        with self.approvals.lock:
            self.approvals.stop();self.generation+=1;self.tasks.cancel_all();self.code_previews.clear();self.continuation=None
            with self.ocr_request_lock:self.ocr_receipt=None
        self.speech.cancel()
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
    def _reply_result(self,reply,t,*,citations=None):
        # Only trusted adapter metadata, never generated text, determines
        # whether a model response ended normally or remains incomplete.
        result=self._result(reply.text,reply.route,t,citations=citations,ok=not reply.incomplete,model=reply.model,tokens=reply.tokens)
        if getattr(reply,'model_identity',None) in ('response_tag_matched','not_reported','gateway_alias_only'):
            result['model_identity']=reply.model_identity
        if reply.finish_reason is not None:result['finish_reason']=reply.finish_reason
        if reply.generation_settings is not None:result['generation_settings']=reply.generation_settings
        if reply.incomplete:
            result['incomplete']=True
        return result
    def chat(self,project,prompt,mode='offline',allow_remote=False,history=None,*,on_delta=None,continuation=None,auth_scope=None):
        # Start under the same lock as stop/approval and carry its generation
        # into dispatch; a stop/resume between intake and execution cannot
        # authorize an old task. No raw prompt/history is kept in the ledger.
        with self.approvals.lock:
            gen=self.generation
            ticket=self.continuation;self.continuation=None;self.chat_epoch+=1;epoch=self.chat_epoch
            if continuation is not None:
                if (not isinstance(continuation,str) or not ticket or continuation!=ticket['id'] or ticket['project']!=project or ticket['generation']!=gen or self.approvals.stopped or mode!='local' or allow_remote or history or prompt!='Continue previous incomplete answer' or not callable(on_delta)):
                    return self._result('Continuation expired or invalid. No model request sent.','continuation refused',time.perf_counter(),ok=False)
            task_id=self.tasks.start(mode)
            if task_id is None:return self._result("Too many active tasks; finish or stop them first.",'task limit',time.perf_counter(),ok=False)
        interrupted=False
        dispatched={}
        def capture_local_context(history):
            dispatched.update(history=[dict(x) for x in history],model=getattr(self.models,"local_model",None),destination=getattr(self.models,"local_base",None))
        def tracked_delta(text):
            nonlocal interrupted
            try:on_delta(text)
            except Exception:
                interrupted=True
                raise
        try:
            if continuation is None:
                result=self._chat(project,prompt,mode,allow_remote,history,on_delta=tracked_delta if callable(on_delta) else on_delta,generation=gen,context_capture=capture_local_context,auth_scope=auth_scope)
            else:
                result=self._continue_local(ticket,gen,epoch,tracked_delta)
        except Exception:
            if interrupted:self.tasks.cancel(task_id,"stream interrupted")
            else:self.tasks.finish(task_id,{"ok":False,"route":"processing failed"})
            raise
        with self.approvals.lock:
            if gen!=self.generation or self.approvals.stopped:
                result=self._result("Request stopped; stale result discarded.",'cancelled',time.perf_counter(),ok=False)
                task=self.tasks.cancel(task_id,"emergency stop")
            elif result.get('proposal'):
                proposal=result['proposal']
                # Internal pending record only; actual authorization remains in
                # ApprovalStore.take, never in the task ledger.
                saved=self.approvals.pending_metadata(proposal['id'],project)
                if saved is None:
                    result=self._result("Approval no longer available.",'approval refused',time.perf_counter(),ok=False)
                    task=self.tasks.finish(task_id,result)
                else:task=self.tasks.wait(task_id,*saved)
            else:task=self.tasks.finish(task_id,result)
            if task:result['task']=task
            if (continuation is None and epoch==self.chat_epoch and gen==self.generation and not self.approvals.stopped
                    and result.get('incomplete') is True and result.get('route')=='local Ollama (operator-confirmed offline)'
                    and mode in ('auto','local') and not allow_remote and callable(on_delta) and dispatched
                    and result.get('model_identity')!='not_reported'
                    and result.get('model')==dispatched['model']==getattr(self.models,'local_model',None)
                    and dispatched['destination']==getattr(self.models,'local_base',None)
                    and dispatched['destination'] in ('http://127.0.0.1:11434','http://127.0.0.1:11435')
                    and getattr(self.models,'offline_confirmed',False)):
                plan=build_continuation(dispatched['model'],prompt,result.get('text'),dispatched['history'])
                if plan is not None:
                    token=secrets.token_hex(24)
                    self.continuation={'id':token,'project':project,'generation':gen,'model':dispatched['model'],
                        'destination':dispatched['destination'],'plan':plan,'expires':time.monotonic()+600}
                    result['continuation_id']=token
                    result['continuation_context']={**plan['metadata'],'phase':'available'}
            return result
    def _continue_local(self,ticket,gen,epoch,on_delta):
        t=time.perf_counter()
        def active():return epoch==self.chat_epoch and gen==self.generation and not self.approvals.stopped and getattr(self.models,'local_model',None)==ticket['model'] and getattr(self.models,'local_base',None)==ticket['destination'] and getattr(self.models,'offline_confirmed',False)
        try:
            self.registry.get(ticket['project'])
            if not active() or time.monotonic()>ticket['expires'] or not self.models.status().get('local_available'):
                raise PolicyError('Continuation expired or local model unavailable. No model request sent.')
            plan=ticket['plan']
            def delta(text):
                if not active():raise PolicyError('Continuation stopped; response discarded')
                on_delta(text)
            reply=self.models.complete_local_stream(plan['followup'],history=plan['history'],
                continuation=True,on_delta=delta,should_continue=active)
            if not active():raise PolicyError('Continuation stopped; response discarded')
            result=self._reply_result(reply,t)
            # A stop only confirms this generated part ended, not that all
            # original requirements were fulfilled. The prior partial remains.
            result['continuation_context']={**plan['metadata'],'phase':'part_returned',
                'part_end':'incomplete' if reply.incomplete else ('stop' if reply.finish_reason=='stop' else 'unconfirmed')}
            return result
        except (PolicyError,ModelError,OSError) as exc:return self._result(str(exc) if not isinstance(exc,OSError) else 'Local continuation unavailable','continuation refused',t,ok=False)
    def _chat(self,project,prompt,mode='offline',allow_remote=False,history=None,*,on_delta=None,generation,context_capture=None,auth_scope=None):
        t=time.perf_counter(); gen=generation
        route='offline';lease=None
        def active():return gen==self.generation and not self.approvals.stopped and self.plugins.current(lease)
        def local_reply(text,**kwargs):
            if on_delta is None:return self.models.complete(text,'local',**kwargs)
            if not callable(on_delta):raise PolicyError("Invalid stream consumer")
            # Same local route, consent, prompt/history and workspace validation as
            # normal chat. Never stream hidden reasoning, remote or tool actions.
            def delta(part):
                if not active():raise PolicyError("Request stopped; response discarded")
                on_delta(part)
            return self.models.complete_local_stream(text,on_delta=delta,should_continue=active,**kwargs)
        try:
            if self.approvals.stopped or gen!=self.generation:raise PolicyError("Emergency stop active or task cancelled. Resume and submit a new request.")
            if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>8000:raise PolicyError("Enter a prompt up to 8000 characters")
            if mode not in ('offline','local','gateway','auto'):raise PolicyError("Invalid model mode")
            if sensitive(prompt):raise PolicyError("Potential secret detected; remove credentials before using the assistant")
            ws=self.registry.get(project)
            cmd,_,arg=prompt.strip().partition(' ')
            if not cmd.startswith('/'):
                conversion=natural_conversion(prompt)
                expression=fast_arithmetic(prompt)
                if conversion is not None:cmd='/convert';arg=conversion
                elif expression is not None:cmd='/calc';arg=expression
                else:
                    requested_app=fast_app_request(prompt)
                    if requested_app is not None:cmd='/open';arg=requested_app
            cmd=cmd.casefold()
            lease=self.plugins.acquire(cmd)
            if cmd=='/help':return self._result(HELP,route,t)
            if cmd=='/calc':
                evaluated=calculate(arg)
                if not active():raise PolicyError("Request stopped or plugin changed; results discarded")
                return self._result(str(evaluated), 'local calculator',t)
            if cmd=='/power3':
                result=calculate_power3(arg,should_continue=active)
                if not active():raise PolicyError('Power calculation stopped; results discarded')
                return self._result(result['text'],'local three-phase power calculation',t,ok=result['ok'])
            if cmd=='/convert':
                converted=convert_units(arg)
                if not active():raise PolicyError("Request stopped or plugin changed; results discarded")
                return self._result(converted,'local unit conversion',t)
            if cmd=='/docx':
                preview=preview_docx(ws.root,arg,should_continue=active)
                if not active():raise PolicyError('Document preview stopped; results discarded')
                return self._result(preview,'local Word body preview',t)
            if cmd=='/pdf':
                preview=preview_pdf(ws.root,arg,should_continue=active)
                if not active():raise PolicyError('PDF preview stopped; results discarded')
                return self._result(preview,'local PDF text preview',t)
            if cmd=='/pptx':
                preview=preview_pptx(ws.root,arg,should_continue=active)
                if not active():raise PolicyError('Presentation preview stopped; results discarded')
                return self._result(preview,'local PowerPoint text preview',t)
            if cmd=='/xlsx':
                preview=preview_xlsx(ws.root,arg,should_continue=active)
                if not active():raise PolicyError("Spreadsheet preview stopped; results discarded")
                return self._result(preview,'local workbook preview',t)
            if cmd=='/simulate':
                simulated=simulate_rc(arg,should_continue=active)
                if not active():raise PolicyError("Simulation stopped; results discarded")
                return self._result(simulated["text"],'local numerical RC simulation',t,ok=simulated["ok"])
            if cmd=='/ocr-thd':
                if mode!='offline' or allow_remote:raise PolicyError('Select Offline tools; no remote or model consent for reviewed harmonic arithmetic.')
                data=review_payload(arg)
                with self.ocr_request_lock:
                    receipt=self.ocr_receipt
                    if receipt and time.monotonic()>=receipt["expires"]:self.ocr_receipt=None;receipt=None
                    if (not receipt or auth_scope is None or receipt["auth"]!=auth_scope or receipt["project"]!=project or receipt["scope"]!=data["scope"] or receipt["receipt"]!=data["receipt"] or receipt["generation"]!=gen or time.monotonic()>=receipt["expires"] or self.approvals.stopped):raise PolicyError("OCR receipt expired, already used or outside this selected session/project. Read again.")
                    self.ocr_receipt=None
                result=calculate_reviewed_harmonics(data["source"],receipt)
                if not active():raise PolicyError('Harmonic calculation stopped; result discarded')
                return self._result(result,'local reviewed OCR harmonic arithmetic',t)
            if cmd=='/csv-dcenergy':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for sampled DC energy; no model or remote consent.")
                result=summarize_dc_energy(arg,ws,should_continue=active)
                if not active():raise PolicyError("DC energy calculation stopped; result discarded.")
                return self._result(result,'local sampled DC energy',t)
            if cmd=='/csv-haar':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for sampled Haar analysis; no model or remote consent.")
                result=summarize_haar_transients(arg,ws,should_continue=active)
                if not active():raise PolicyError("Haar analysis stopped; result discarded.")
                return self._result(result,'local sampled Haar transient analysis',t)
            if cmd=='/csv-powerabc':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for ABC power; no model or remote consent.")
                result=summarize_threephase_power(arg,ws,should_continue=active)
                if not active():raise PolicyError("ABC power analysis stopped; results discarded.")
                return self._result(result,'local synchronized ABC power',t)
            if cmd=='/csv-sequences':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for three-phase voltage sequences; no model or remote consent.")
                result=summarize_voltage_sequences(arg,ws,should_continue=active)
                if not active():raise PolicyError("Voltage sequence analysis stopped; results discarded.")
                return self._result(result,'local three-phase voltage sequence analysis',t)
            if cmd=='/csv-waveevents':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for voltage event analysis; no model or remote consent.")
                result=summarize_voltage_events(arg,ws,should_continue=active)
                if not active():raise PolicyError("Voltage event analysis stopped; results discarded.")
                return self._result(result,'local voltage RMS event analysis',t)
            if cmd=='/csv-apfcompare':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for APF comparison; no model or remote consent.")
                result=summarize_apf_comparison(arg,ws,should_continue=active)
                if not active():raise PolicyError("APF comparison stopped; results discarded.")
                return self._result(result,'local paired APF simulation comparison',t)
            if cmd=='/csv-waveharmonics':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for waveform harmonics; no model or remote consent.")
                result=summarize_waveform_harmonics(arg,ws,should_continue=active)
                if not active():raise PolicyError("Waveform harmonics stopped; result discarded.")
                return self._result(result,'local waveform harmonic projection',t)
            if cmd=='/csv-wavepower':
                if mode!='offline' or allow_remote:raise PolicyError("Select Offline tools for waveform power; no model or remote consent.")
                result=summarize_waveform_power(arg,ws,should_continue=active)
                if not active():raise PolicyError("Waveform calculation stopped; result discarded.")
                return self._result(result,'local synchronized waveform power',t)
            if cmd=='/csv-thd':
                result=summarize_current_thd(arg,ws,should_continue=active)
                if not active():raise PolicyError('THD calculation stopped; result discarded')
                return self._result(result,'local limited-order current THD',t)
            if cmd=='/csv-summary':
                result=summarize_csv(arg,ws,should_continue=active)
                if not active():raise PolicyError('CSV summary stopped; result discarded')
                return self._result(result,'local CSV sample summary',t)
            if cmd=='/verify':
                job=execute_plan(arg,ws,should_continue=active)
                if not active():raise PolicyError("Verification stopped or plugin changed; results discarded")
                result=self._result(job['text'],'local verified checks',t,ok=job['ok'])
                result['verification']={key:job[key] for key in ('complete','passed','total','checks')}
                return result
            if cmd=='/code-snapshot':
                result=self.code_previews.snapshot(ws,project,arg,should_continue=active,model=getattr(self.models,"local_model",None) if getattr(self.models,"offline_confirmed",False) else None,destination=getattr(self.models,"local_base",None))
                if not active():raise PolicyError('Code snapshot stopped; results discarded')
                return self._result(result,'local code snapshot',t)
            if cmd=='/ocrreview':
                model=getattr(self.models,'local_model',None);destination=getattr(self.models,'local_base',None)
                if mode!='local' or allow_remote or history or not callable(on_delta) or not model or destination not in ('http://127.0.0.1:11434','http://127.0.0.1:11435') or not getattr(self.models,'offline_confirmed',False):
                    raise PolicyError('OCR question requires the explicitly selected offline-confirmed streaming Local model, no remote consent or history.')
                request=prepare_ocr_question(arg,model=model,destination=destination)
                if not self.models.status().get('local_available'):raise PolicyError('Selected local model unavailable; no request sent.')
                def review_active():return active() and getattr(self.models,'local_model',None)==model and getattr(self.models,'local_base',None)==destination and getattr(self.models,'offline_confirmed',False)
                def delta(text):
                    if not review_active():raise PolicyError('OCR question stopped; response discarded.')
                    on_delta(text)
                if not review_active():raise PolicyError('OCR question cancelled; no request sent.')
                reply=self.models.complete_local_stream(request,history=[],on_delta=delta,should_continue=review_active)
                if not review_active() or reply.model!=model or reply.route!='local Ollama (operator-confirmed offline)':
                    raise PolicyError('OCR question stopped or destination changed; response discarded.')
                return self._reply_result(reply,t)
            if cmd=='/excerptreview':
                model=getattr(self.models,'local_model',None);destination=getattr(self.models,'local_base',None)
                if mode!='local' or allow_remote or history or not callable(on_delta) or not model or destination not in ('http://127.0.0.1:11434','http://127.0.0.1:11435') or not getattr(self.models,'offline_confirmed',False):
                    raise PolicyError('Excerpt question requires explicit streaming Local mode, no remote consent or history.')
                if not self.models.status().get('local_available'):raise PolicyError('Selected local model unavailable; no request sent.')
                def review_active():return active() and getattr(self.models,'local_model',None)==model and getattr(self.models,'local_base',None)==destination and getattr(self.models,'offline_confirmed',False)
                request,citation,recheck=prepare_excerpt_review(ws,arg,project=project,model=model,destination=destination,should_continue=review_active)
                def delta(text):
                    if not review_active():raise PolicyError('Excerpt review stopped; response discarded.')
                    on_delta(text)
                reply=self.models.complete_local_stream(request,history=[],on_delta=delta,should_continue=review_active)
                recheck()
                if not review_active():raise PolicyError('Excerpt review stopped; response discarded.')
                return self._reply_result(reply,t,citations=[citation])
            if cmd=='/code-review':
                model=getattr(self.models,'local_model',None);destination=getattr(self.models,'local_base',None)
                if mode!='local' or allow_remote or history or not callable(on_delta) or not model or destination not in ('http://127.0.0.1:11434','http://127.0.0.1:11435') or not getattr(self.models,'offline_confirmed',False):raise PolicyError('Code review requires explicit streaming Local model mode, no remote consent or history.')
                if not self.models.status().get('local_available'):raise PolicyError('Selected local model unavailable; no request sent.')
                def review_active():return active() and getattr(self.models,'local_model',None)==model and getattr(self.models,'local_base',None)==destination and getattr(self.models,'offline_confirmed',False)
                request,citation,recheck=self.code_previews.review(ws,project,arg,model=model,destination=destination,should_continue=review_active)
                def delta(text):
                    if not review_active():raise PolicyError('Code review stopped; response discarded.')
                    on_delta(text)
                reply=self.models.complete_local_stream(request,history=[],on_delta=delta,should_continue=review_active)
                recheck()
                if not review_active():raise PolicyError('Code review stopped; response discarded.')
                return self._reply_result(reply,t,citations=[citation])
            if cmd=='/code-preview':
                result=self.code_previews.preview(ws,project,arg,should_continue=active)
                if not active():raise PolicyError('Code preview stopped; results discarded')
                return self._result(result,'local code edit preview',t)
            if cmd=='/code-map':
                mapped=build_code_map(ws,arg,should_continue=active)
                if not active():raise PolicyError('Code map stopped; results discarded')
                return self._result(mapped,'local Python code map',t)
            if cmd=='/find' or cmd=='/ask':
                hits=ws.search(arg)
                if not active():raise PolicyError("Request stopped or plugin changed; results discarded")
                evidence=[h.as_dict() for h in hits]
                if cmd=='/ask' and (mode=='local' or (mode=='auto' and self.models.status().get('local_available'))) and hits:
                    reply=local_reply(arg,context='\n\n'.join(f'{h.path}:{h.start}-{h.end}\n{h.text}' for h in hits))
                    if not active():raise PolicyError("Request stopped or plugin changed; response discarded")
                    return self._reply_result(reply,t,citations=evidence)
                return self._result("Matching local excerpts (not a generated answer):" if hits else "No matching project text.",'local retrieval',t,citations=evidence)
            if cmd=='/read':
                body=ws.read(arg.strip())
                if not active():raise PolicyError("Request stopped or plugin changed; results discarded")
                return self._result(body[:5000]+('\n[truncated]' if len(body)>5000 else ''),'local file read',t,citations=[{'path':arg.strip(),'lines':'document excerpt'}])
            if cmd=='/note':
                title,sep,body=arg.partition('|')
                if not sep:raise PolicyError("Use /note title | content")
                title=title.strip();body=body.strip();note_filename(title)
                if not body or len(body)>8000 or sensitive(body):raise PolicyError("Invalid note body")
                with self.approvals.lock:
                    if not active():raise PolicyError("Request stopped or plugin changed")
                    p=self.approvals.propose(project,'new_note',{'title':title,'body':body})
                return self._result("Review this exact new note. Nothing has been written.",'approval required',t,proposal=p)
            if cmd=='/open':
                app=arg.strip().casefold()
                if app not in APP_NAMES:raise PolicyError("Allowed apps: notepad, calculator")
                with self.approvals.lock:
                    if not active():raise PolicyError("Request stopped or plugin changed")
                    p=self.approvals.propose(project,'open_app',{'app':app})
                return self._result(f"Review opening {app}. No app has been launched.",'approval required',t,proposal=p)
            if cmd=='/doi':
                requested=doi(arg)
                metadata=self.crossref.fetch(requested,should_continue=active)
                if not active():raise PolicyError("DOI lookup stopped; result discarded.")
                return self._result("Crossref bibliographic metadata retrieved. Publisher-deposited metadata may be incomplete; not full text, quality assessment or proof of article access.",'explicit public Crossref metadata',t,citations=[{'title':'Crossref public metadata','text':metadata}],links=[{'label':'Open DOI publisher landing page','url':'https://doi.org/'+requested}])
            if cmd=='/github':
                body=self.github.fetch(arg,should_continue=active)
                if not active():raise PolicyError('GitHub preview stopped; results discarded')
                return self._result(body,'explicit public GitHub metadata',t,links=[{'label':'Open public repository','url':'https://github.com/'+arg.strip()}])
            if cmd=='/source':
                source=fetch_source(arg.strip())
                if not active():raise PolicyError("Request stopped or plugin changed; results discarded")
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
                if allow_remote and status.get('gateway_configured') and status.get('gateway_ready',True) and (complex_task or not status.get('local_available')):
                    mode='gateway'
                else:
                    mode='local' if status.get('local_available') else 'offline'
                    if mode=='offline' and allow_remote and status.get('gateway_configured') and status.get('gateway_ready') is False:
                        return self._result('No model request sent. Free gateway is paused and no local chat model is ready. Wait or review configuration; /help lists available offline tools.','chat model unavailable',t,ok=False)
            if mode=='offline':
                return self._result(
                    "No conversational model is ready for this message. Select a ready Local model or explicitly authorize the Free gateway. /help lists offline tools; no model request was sent.",
                    'chat model unavailable',t,ok=False)
            if mode=='gateway':
                if not allow_remote:raise PolicyError("Choose the per-message remote consent checkbox")
                reply=self.models.complete(prompt,mode,allow_remote=True)
            else:
                # Application-side heuristic byte envelope, not a model tokenizer.
                # Keep exact newest question and newest whole contiguous pairs only.
                if len(prompt.encode('utf-8'))>2400:
                    raise PolicyError('Local chat question exceeds the 2400 UTF-8 byte context envelope. Shorten it explicitly; no model request sent.')
                supplied=[] if history is None else history
                if not isinstance(supplied,list) or len(supplied)>32 or len(supplied)%2:
                    raise PolicyError('Local history must contain complete user/assistant pairs (up to 16).')
                for i,item in enumerate(supplied):
                    if not isinstance(item,dict) or set(item)!= {'role','content'} or item['role']!=('user' if i%2==0 else 'assistant') or not isinstance(item['content'],str) or not item['content'].strip():raise PolicyError('Invalid history item or incomplete pair')
                    if sensitive(item['content']):raise PolicyError('Potential secret in history')
                    if i%2==0 and item['content'].lstrip().startswith('/'):raise PolicyError('Tool commands are not conversational history')
                used=len(prompt.encode('utf-8'));hist=[]
                for i in range(len(supplied)-2,max(-1,len(supplied)-9),-2):
                    pair=supplied[i:i+2];cost=sum(len(x['content'].encode('utf-8'))+32 for x in pair)
                    if used+cost>2400:break
                    hist=pair+hist;used+=cost
                if callable(context_capture) and callable(on_delta):context_capture(hist)
                reply=local_reply(prompt,history=hist)
            if not active():raise PolicyError("Request stopped or plugin changed; response discarded")
            result=self._reply_result(reply,t)
            if mode=='local':result['context_selection']={'included_pairs':len(hist)//2,'omitted_pairs':(len(supplied)-len(hist))//2,'budget_utf8_bytes':2400}
            return result
        except (PolicyError,ModelError,OSError) as e:
            # Errors from OS may include private paths; use generic text for OSError.
            return self._result(str(e) if not isinstance(e,OSError) else "Local operation could not be completed",route,t,ok=False)
    def approve(self,project,ident,digest,approve):
        claimed=[]
        # Hold the approval lock until action + independent readback ends.
        # Stop can block queued actions, not undo an already submitted OS call.
        with self.approvals.lock:
            result=self._approve(project,ident,digest,approve,claimed)
            if claimed and claimed[0]:
                task=self.tasks.finish(claimed[0],result)
                if task:result['task']=task
            return result
    def _approve(self,project,ident,digest,approve,claimed):
        t=time.perf_counter()
        try:
            if type(approve) is not bool:raise PolicyError("Explicit approval or denial required")
            with self.approvals.lock:
                p=self.approvals.take(ident,project,approve,digest)
                claimed.append(self.tasks.claim_approval(ident))
                if p is None:return self._result("Action denied. Nothing changed.",'denied',t)
                if self.approvals.stopped:raise PolicyError("Emergency stop active")
                self.plugins.require_action(p.action)
                if p.action=='new_note':
                    root=self.registry.get(project).root
                    title,body=p.payload['title'],p.payload['body']
                    try:
                        write_new_note(root,title,body)
                    except FileExistsError:
                        return self._result("Note already exists; no overwrite attempted.",'approval conflict',t,ok=False)
                    except OSError:
                        # Exclusive create can succeed before a later IO error.
                        return self._result("Note creation could not be confirmed. A file may exist; inspect it before making another request.",'approved file write uncertain',t,ok=False)
                    try:
                        evidence=verify_new_note(root,title,body)
                    except (PolicyError,OSError):
                        return self._result("Note may have been created, but exact readback could not confirm it. Inspect the note before making another request.",'approved file write uncertain',t,ok=False)
                    result=self._result("Created and verified new note: "+evidence['path']+" ("+str(evidence['bytes'])+" bytes; SHA-256 "+evidence['sha256']+")",'approved file write',t)
                    result['postcondition']=evidence
                    return result
                if p.action=='open_app':
                    app=p.payload['app']
                    if app not in APP_NAMES:raise PolicyError("Application not allowed")
                    try:
                        self.launcher(app)
                    except OSError:
                        # Process creation may have happened before an error.
                        # Never retry a consumed approval or infer a window.
                        return self._result("Launch outcome unconfirmed. Inspect your desktop before requesting again.",'approved app launch uncertain',t,ok=False)
                    return self._result(f"Launch request submitted for {app}; window not independently verified.",
                                        'approved app launch request',t)
                raise PolicyError("Unknown action")
        except (PolicyError,OSError) as e:return self._result(str(e) if not isinstance(e,OSError) else "Action failed; no existing file was overwritten",'approval refused',t,ok=False)
    def enable_windows_ocr(self,allow_local):
        from hover_windows_ocr import WindowsOCR
        t=time.perf_counter();gen=self.generation
        if allow_local is not True or self.approvals.stopped:
            return self._result('Explicit local Windows OCR enable consent required.','local OCR blocked',t,ok=False)
        with self.ocr_request_lock:
            if getattr(self.ocr,'cleanup_unconfirmed',False) is True:
                return self._result('Previous Windows OCR cleanup unconfirmed. Close this isolated app and review before another worker.','local OCR blocked',t,ok=False)
            if self.ocr_requests:return self._result('Local OCR is busy.','local OCR blocked',t,ok=False)
            self.ocr_requests['setup']=True;self.ocr_receipt=None
        def active():return gen==self.generation and not self.approvals.stopped
        try:
            engine=WindowsOCR()
            available=engine.probe(active)
            with self.approvals.lock:
                if not active():return self._result('Windows OCR setup stopped.','local OCR blocked',t,ok=False)
                # Explicitly selected engine, including unavailable state.
                # Never retain another engine as a hidden fallback.
                self.ocr=engine
            if not available:return self._result('Windows OCR unavailable or no installed supported language. No fallback.','local OCR blocked',t,ok=False)
            return self._result('Windows OCR enabled. Share one window and confirm a read separately.','local OCR readiness',t)
        finally:
            with self.ocr_request_lock:self.ocr_requests.pop('setup',None)

    def read_screen(self,frame,allow_local,request_id,include_layout=False,*,project=None,review_scope=None,auth_scope=None):
        from hover_local_ocr import OCRError
        import re
        t=time.perf_counter();gen=self.generation
        if allow_local is not True or type(include_layout) is not bool or not isinstance(request_id,str) or not re.fullmatch(r'[a-f0-9]{32}',request_id):
            return self._result('Explicit local OCR consent required.','local OCR blocked',t,ok=False)
        scoped=project is not None or review_scope is not None or auth_scope is not None
        if scoped:
            try:
                if type(review_scope) is not str or not re.fullmatch(r"[a-f0-9]{32}",review_scope) or type(auth_scope) is not str or not auth_scope:raise PolicyError("Invalid OCR receipt scope.")
                self.registry.get(project)
            except (PolicyError,TypeError):return self._result("Invalid OCR receipt scope.","local OCR blocked",t,ok=False)
        with self.ocr_request_lock:
            self.ocr_cancelled={k:v for k,v in self.ocr_cancelled.items() if v>time.monotonic()}
            if request_id in self.ocr_cancelled:return self._result('Local OCR request cancelled.','local OCR blocked',t,ok=False)
            if self.ocr_requests:return self._result('Local OCR is busy.','local OCR blocked',t,ok=False)
            self.ocr_requests[request_id]=True;self.ocr_receipt=None
        def active():
            with self.ocr_request_lock:return self.ocr_requests.get(request_id) is True and gen==self.generation and not self.approvals.stopped
        try:
            engine=self.ocr
            layout=None
            if include_layout:
                from hover_ocr_geometry import result_layout
                if getattr(engine,'layout_supported',False) is not True:
                    raise OCRError('Local OCR location information is unavailable; no fallback.')
                text,width,height,lines=engine.read_layout(frame,active)
                layout=result_layout(frame,request_id,engine.engine_name,width,height,lines)
            else:text=engine.read(frame,active)
            if not active() or engine is not self.ocr:raise OCRError('Stopped or engine changed; OCR discarded.')
            result=self._result(text or '(No text detected.)','local OCR; untrusted text',t)
            if layout is not None:result['ocr_layout']=layout
            if scoped and type(text) is str and len(text)<=1024 and re.match(r"^ORDER(?:[ \t]|$)",text.strip()):
                # Successful OCR already validated JPEG. Hash decoded bytes and
                # original UTF-8 text independently; retain no pixels or text.
                try:
                    raw=base64.b64decode(frame,validate=True)
                    from hover_windows_ocr import jpeg_dimensions
                    w,h=jpeg_dimensions(raw)
                    issued={"receipt":secrets.token_hex(16),"scope":review_scope,"frame_sha256":hashlib.sha256(raw).hexdigest(),"frame_fingerprint":f"{w}x{h}:"+hashlib.sha256(frame.encode("ascii")).hexdigest(),"original_sha256":hashlib.sha256(text.encode("utf-8")).hexdigest()}
                except Exception:raise OCRError("OCR provenance unavailable; read again.") from None
                with self.ocr_request_lock:
                    if self.ocr_requests.get(request_id) is not True or gen!=self.generation or self.approvals.stopped or engine is not self.ocr:raise OCRError("OCR receipt cancelled.")
                    self.ocr_receipt={**issued,"project":project,"auth":auth_scope,"generation":gen,"expires":time.monotonic()+120,"request_id":request_id}
                result["ocr_receipt"]=issued
            return result
        except OCRError as e:return self._result(str(e),'local OCR blocked',t,ok=False)
        finally:
            with self.ocr_request_lock:self.ocr_requests.pop(request_id,None)
    def cancel_read_screen(self,request_id):
        import re
        if isinstance(request_id,str) and re.fullmatch(r'[a-f0-9]{32}',request_id):
            with self.ocr_request_lock:
                if request_id in self.ocr_requests:self.ocr_requests[request_id]=False
                if self.ocr_receipt and self.ocr_receipt['request_id']==request_id:self.ocr_receipt=None
                self.ocr_cancelled[request_id]=time.monotonic()+10
                while len(self.ocr_cancelled)>32:self.ocr_cancelled.pop(next(iter(self.ocr_cancelled)))
        return {'ok':True,'text':'Local OCR cancellation requested.'}

    def vision(self,frame,prompt,allow_local):
        t=time.perf_counter();gen=self.generation
        try:
            if self.approvals.stopped or allow_local is not True:raise PolicyError("Explicit local screen analysis consent required")
            reply=self.models.vision(frame,prompt)
            if gen!=self.generation or self.approvals.stopped:raise PolicyError("Stopped; screen analysis discarded")
            result=self._result(reply.text,reply.route,t,model=reply.model,tokens=reply.tokens)
            if getattr(reply,'model_identity',None) in ('response_tag_matched','not_reported'):result['model_identity']=reply.model_identity
            return result
        except (PolicyError,ModelError) as e:return self._result(str(e),'local vision blocked',t,ok=False)




    def transcribe(self,encoded,lang,allow_local,*,request_id=None):
        t=time.perf_counter();gen=self.generation
        try:
            if self.approvals.stopped:raise SpeechError("Emergency stop active")
            result=self.speech.transcribe(encoded,lang,allow_local,should_continue=lambda:gen==self.generation and not self.approvals.stopped,request_id=request_id)
            if gen!=self.generation or self.approvals.stopped:raise SpeechError("Transcription stopped")
            self.record('speech','local Whisper dictation',result['latency_ms'],True)
            return result
        except SpeechError as e:
            return self._result(str(e),'local speech blocked',t,ok=False)

    def cancel_speech(self,request_id):
        try:
            self.speech.cancel_request(request_id)
            return {'ok':True}
        except SpeechError as e:return {'ok':False,'text':str(e)}
