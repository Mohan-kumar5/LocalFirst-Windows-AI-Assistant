"""Selected SIWC inference lease candidate, injected HTTPS only; no live route."""
from localfirst_siwc_response import read_bounded_response
from localfirst_siwc_catalog_response import CATALOG_CAP,CatalogResponseError,catalog_framing,read_catalog_wire,decode_catalog_wire
from dataclasses import dataclass,field
import json,re,ssl,socket,threading,time
from localfirst_siwc_identity import _json_object,IdentityError,_dependencies,verify_access_binding
from localfirst_siwc_issuer import ExactIssuerMetadataTransport
from localfirst_siwc_vault import VaultError
from localfirst_policy import sensitive
from localfirst_siwc_usage import _ProtectedUsagePause

HOST='api.openai.com'
_CATALOG='/v1/models'
_RESPONSES='/v1/responses'
MAX_BODY=32768
MAX_RESPONSE=262144
_MAX_TEXT=8000

@dataclass(frozen=True)
class _Request:
    path:str
    token:str=field(repr=False)
    body:bytes|None=field(default=None,repr=False)

@dataclass(frozen=True)
class _Result:
    status:int
    content_type:str
    body:bytes=field(repr=False)

@dataclass(frozen=True)
class _Ticket:
    generation:int
    slot:int
    client:str=field(repr=False)
    revision:str=field(repr=False)
    model:str
    prompt:str=field(repr=False)
    expires:float

class DispatchError(ValueError):pass

@dataclass
class _Diagnostic:
    # Fixed values set internally only. Never store raw error, URL, headers,
    # response, model, prompt, client, slot, revision or token.
    operation:str
    phase:str='selection'
    http_status:int|None=None
    active_check:str='not_checked'
    reservation:str='not_attempted'
    request_boundary:bool=False
    response_body_complete:bool=False
    usage_commit:str='not_attempted'
    outcome:str='not_completed'
    refusal:str='none'
    def snapshot(self):
        return dict(operation=self.operation,phase=self.phase,http_status=self.http_status,
            active_check=self.active_check,reservation=self.reservation,
            request_boundary=self.request_boundary,response_body_complete=self.response_body_complete,
            usage_commit=self.usage_commit,outcome=self.outcome,refusal=self.refusal)


def _slug(s):
    return type(s) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}',s) is not None

def _prompt(s):
    if (type(s) is not str or not s.strip() or len(s)>_MAX_TEXT or any(0xD800<=ord(c)<=0xDFFF for c in s)
            or sensitive(s)):raise DispatchError('Bounded reviewed prompt required')
    return s

class _InjectedResponsesHTTPS:
    """Exact public path request candidate; no default/live connection factory."""
    def __init__(self,*,connection_factory,clock=time.monotonic):
        if not callable(connection_factory):raise DispatchError('Injected transport required')
        self._factory=connection_factory;self._clock=clock
    def send(self,req,active,*,diagnostic=None):
        trace=diagnostic if type(diagnostic) is _Diagnostic else _Diagnostic("transport")
        trace.phase="transport_validation"
        if (type(req) is not _Request or req.path not in (_CATALOG,_RESPONSES) or type(req.token) is not str
                or not re.fullmatch(r'[!-~]{1,65536}',req.token) or not callable(active)
                or (req.path==_CATALOG and req.body is not None)
                or (req.path==_RESPONSES and (type(req.body) is not bytes or not 0<len(req.body)<=MAX_BODY))):
            raise DispatchError('Exact SIWC request refused')
        if req.body is not None:
            d=_json_object(req.body,MAX_BODY)
            if (set(d)!={'model','input','store','stream'} or not _slug(d['model']) or d['store'] is not False or d['stream'] is not True
                    or type(d['input']) is not list or len(d['input'])!=1 or type(d['input'][0]) is not dict
                    or set(d['input'][0])!={'role','content'} or d['input'][0]['role']!='user'):
                raise DispatchError('Only reviewed single-text inference permitted')
            _prompt(d['input'][0]['content'])
        deadline=self._clock()+30;conn=None;peer=None;timer=None;r=None;expired=threading.Event()
        def remaining():
            left=deadline-self._clock()
            if expired.is_set() or left<=0:
                trace.refusal='deadline_expired';raise DispatchError('Dispatch deadline expired')
            if not active():
                trace.refusal='active_check_refused';raise DispatchError('Dispatch stopped')
            return left
        def abort():
            expired.set()
            try:
                s=peer or (conn.sock if conn is not None else None)
                if s is not None:s.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        try:
            trace.phase="tls_context"
            ctx=ssl.create_default_context()
            if not ctx.check_hostname or ctx.verify_mode!=ssl.CERT_REQUIRED:raise DispatchError('TLS unavailable')
            trace.phase="pre_connect_reread"
            timeout=remaining()
            trace.phase="connection_factory"
            conn=self._factory(HOST,443,timeout=timeout,context=ctx)
            trace.phase="tls_connect"
            timer=threading.Timer(remaining(),abort);timer.daemon=True;timer.start();conn.connect();peer=conn.sock
            if peer is None:raise DispatchError('TLS socket unavailable')
            trace.phase="pre_request_recheck"
            peer.settimeout(remaining());conn.auto_open=0
            headers={'Authorization':'Bearer '+req.token,'Accept':'application/json' if req.path==_CATALOG else 'text/event-stream',
                     'Accept-Encoding':'gzip, identity' if req.path==_CATALOG else 'identity','Connection':'close'}
            if req.body is not None:headers['Content-Type']='application/json'
            # Mark immediately before first request call, not proof of delivery.
            remaining()
            trace.phase="request_boundary";trace.request_boundary=True
            conn.request('GET' if req.body is None else 'POST',req.path,body=req.body,headers=headers)
            trace.phase="response_headers"
            peer.settimeout(remaining());r=conn.getresponse()
            if type(r.status) is int and 100<=r.status<=599:trace.http_status=r.status
            remaining()
            if trace.http_status is None or 300<=r.status<400:raise DispatchError('HTTP response refused')
            trace.phase="response_framing"
            if req.path==_CATALOG:
                framing=catalog_framing(r)
                trace.phase="bounded_body"
                wire=read_catalog_wire(r,peer,remaining,framing)
                trace.phase="catalog_decode"
                b=decode_catalog_wire(wire,framing,remaining)
                trace.phase="response_complete";trace.response_body_complete=True
                return _Result(r.status,framing.media_type,b)
            # Inference retains exactly the prior limit, encoding policy and
            # parser. Issuer/token transports are outside this change.
            lengths=r.headers.get_all('Content-Length') or []
            transfer=r.headers.get_all('Transfer-Encoding') or []
            if transfer and (transfer!=['chunked'] or lengths):raise DispatchError('Ambiguous response framing')
            if lengths and (len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,9}',lengths[0]) or int(lengths[0])>MAX_RESPONSE):
                raise DispatchError('Response size refused')
            enc=r.headers.get_all('Content-Encoding') or []
            if enc and enc!=['identity']:raise DispatchError('Response encoding refused')
            ct=r.headers.get_all('Content-Type') or []
            if len(ct)>1:raise DispatchError('Ambiguous response media')
            trace.phase="bounded_body"
            b=read_bounded_response(r,peer,remaining,MAX_RESPONSE,lengths,DispatchError,'Response size refused','Response incomplete')
            trace.phase="response_complete";trace.response_body_complete=True
            return _Result(r.status,ct[0].split(';',1)[0].strip().lower() if ct else '',bytes(b))
        except CatalogResponseError as exc:
            trace.refusal=exc.reason;raise DispatchError('Catalog response refused') from None
        except (DispatchError,IdentityError):raise
        except Exception:
            if req.path==_CATALOG and trace.phase=='bounded_body' and trace.refusal=='none':
                remaining();trace.refusal='catalog_body_read_failed'
            raise DispatchError('SIWC dispatch transport uncertain') from None
        finally:
            if timer:timer.cancel()
            if r is not None:
                try:r.close()
                except Exception:pass
            if conn is not None:
                try:conn.close()
                except Exception:pass

def _catalog(result):
    if result.content_type!='application/json':raise CatalogResponseError('catalog_media_invalid')
    try:d=_json_object(result.body,CATALOG_CAP)
    except IdentityError:raise CatalogResponseError('catalog_json_refused') from None
    rows=d.get('models')
    if type(rows) is not list or len(rows)>512:raise CatalogResponseError('catalog_schema_refused')
    slugs=[]
    for row in rows:
        if type(row) is not dict:raise CatalogResponseError('catalog_schema_refused')
        if row.get('visibility')!='list':continue
        if not _slug(row.get('slug')) or row['slug'] in slugs:raise CatalogResponseError('catalog_schema_refused')
        slugs.append(row['slug'])
    return tuple(slugs)

def _parse_stream(result):
    if result.content_type!='text/event-stream':raise DispatchError('Expected event stream')
    # Bounded complete SSE response only; no partial text is released.
    chunks=[];complete=False;size=0;events=0;data=[]
    try:lines=result.body.decode('utf-8').splitlines()
    except UnicodeError:raise DispatchError('Invalid stream encoding') from None
    for line in lines:
        if len(line)>65536:raise DispatchError('Stream event size refused')
        if line.startswith('data:'):data.append(line[5:].lstrip(' '))
        elif line=='' and data:
            events+=1
            if events>2048:raise DispatchError('Too many stream events')
            d=_json_object('\n'.join(data).encode(),65536);data=[];kind=d.get('type')
            if complete:raise DispatchError('Unexpected data after completion')
            if kind=='response.output_text.delta':
                x=d.get('delta')
                if type(x) is not str:raise DispatchError('Invalid text delta')
                size+=len(x)
                if size>24000:raise DispatchError('Stream text too large')
                chunks.append(x)
            elif kind=='response.completed':
                if type(d.get('response')) is not dict or d['response'].get('status')!='completed':raise DispatchError('Invalid terminal completion')
                complete=True
            elif kind in ('response.failed','response.incomplete','error'):
                code=(d.get('response') or {}).get('error') if type(d.get('response')) is dict else d.get('error')
                if type(code) is dict and code.get('code')=='subscription_sharing_usage_limit_exceeded':return 'paused_limit',''
                if type(code) is dict and code.get('code')=='subscription_sharing_usage_unavailable':return 'paused_unavailable',''
                return 'provider_incomplete',''
            elif isinstance(kind,str) and ('tool_call' in kind or 'function_call' in kind or (kind=='response.output_item.added' and type(d.get('item')) is dict and d['item'].get('type') not in ('message','reasoning'))):raise DispatchError('Tools unsupported')
    if not complete or data or not ''.join(chunks).strip():return 'provider_incomplete',''
    return 'completed_fixture',''.join(chunks)

class _SelectedDispatchCandidate:
    """No live constructor/transport. Same native per-slot lease as renewal and signout."""
    def __init__(self,vault,*,confirmed,transport,usage_pause,issuer,clock=time.monotonic,wall_clock=time.time):
        if confirmed is not True or not isinstance(transport,_InjectedResponsesHTTPS) or not isinstance(issuer,ExactIssuerMetadataTransport) or not isinstance(usage_pause,_ProtectedUsagePause) or usage_pause._host!=getattr(vault,'_host',None):raise DispatchError('Injected selected transport and protected usage pause required')
        provider_store=getattr(vault,'_store',None);usage_store=usage_pause._store
        if hasattr(provider_store,'folder') and (getattr(usage_store,'folder',None)!=provider_store.folder
                or getattr(usage_store,'filename',None)!='siwc-usage.bin'):
            raise DispatchError('Protected usage store must share account installation root')
        self._vault=vault;self._transport=transport;self._usage=usage_pause;self._issuer=issuer;self._clock=clock;self._wall=wall_clock
        self._lock=threading.RLock();self._selection=None;self._catalog=();self._generation=0;self._ticket=None;self._busy=False;self._paused=False;self._last_diagnostic=None
    def select(self,slot,client,revision,*,confirmed):
        if (confirmed is not True or type(slot) is not int or not 1<=slot<=5 or type(client) is not str
                or not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{1,240}',client) or type(revision) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{43}',revision)):
            raise DispatchError('Explicit selected registration required')
        with self._lock:self._generation+=1;self._selection=(slot,client,revision);self._ticket=None;self._catalog=()
    def cancel(self):
        with self._lock:self._generation+=1;self._selection=None;self._ticket=None;self._catalog=()
    def _current(self,selection):
        slot,client,rev=selection
        r=self._vault.load_selected(slot)
        if (r is None or r.client_id!=client or r.revision!=rev or not r.plan_scope_granted
                or not {'resource.invoke','chatgpt.tokens.use.direct'}.issubset(r.tokens.granted_scope.split())
                or r.tokens.access_expires_at<=int(self._wall()) or not r.tokens.access_token):
            raise DispatchError('Selected protected account unavailable')
        return r
    def _ready(self):
        try:return self._usage.status().state=='ready'
        except Exception:return False
    def diagnostic(self):
        # Immutable copied fixed metadata only; no raw exception or credential.
        with self._lock:return None if self._last_diagnostic is None else dict(self._last_diagnostic)
    def _run(self,selection,generation,path,body):
        trace=_Diagnostic('catalog' if path==_CATALOG else 'inference')
        def active():return self._generation==generation and self._selection==selection and not self._paused
        attempted=False
        def done(status,payload=None):
            trace.outcome=status
            return status,payload
        def commit(revision,target):
            trace.phase='usage_commit';trace.usage_commit='attempted'
            self._usage.finish(revision,target)
            trace.usage_commit='confirmed'
        try:
            # Provider-wide lease precedes slot lease. Both lock acquisitions
            # diagnosed separately; no raw OS error strings.
            trace.phase='provider_usage_lease'
            with self._usage.lease():
                trace.phase='selected_slot_lease'
                with self._vault.refresh_lease(selection[0]):
                    trace.phase='selected_record'
                    with self._lock:
                        if not active():
                            trace.active_check='stale_or_cancelled'
                            return done('stale_or_cancelled')
                        trace.phase='usage_readiness'
                        if not self._ready():return done('usage_paused')
                        trace.phase='selected_record'
                        record=self._current(selection)
                    def still_current():
                        if not active():
                            trace.active_check='stale_or_cancelled';return False
                        try:self._current(selection)
                        except Exception:
                            trace.active_check='protected_reread_refused';return False
                        if not active():
                            trace.active_check='stale_or_cancelled';return False
                        trace.active_check='confirmed';return True
                    trace.phase='reviewed_dependencies';_dependencies()
                    trace.phase='issuer_metadata';raw=self._issuer.fetch()
                    trace.phase='signed_access_binding'
                    expiry=verify_access_binding(record.tokens.access_token,raw,client_id=record.client_id,
                        subject=record.subject,granted_scope=record.tokens.granted_scope,
                        saved_at=record.tokens.saved_at,expires_at=record.tokens.access_expires_at,now=int(self._wall()))
                    if expiry!=record.tokens.access_expires_at:raise DispatchError('Protected expiry binding refused; reauthorize')
                    trace.phase='pre_reservation_reread'
                    if not still_current():return done('stale_or_cancelled')
                    # Reservation writes may fail between CAS and readback.
                    # Attempted is not confirmed. No implicit reset either way.
                    trace.phase='usage_reservation';trace.reservation='attempted'
                    attempted=True
                    usage_revision=self._usage.begin()
                    trace.reservation='confirmed'
                    response=self._transport.send(_Request(path,record.tokens.access_token,body),still_current,diagnostic=trace)
                    parsed=None
                    if response.status==200 and path==_RESPONSES:
                        trace.phase='response_parser';parsed=_parse_stream(response)
                    with self._lock:
                        paused='limit' if response.status==429 or parsed is not None and parsed[0]=='paused_limit' else (
                            'unavailable' if response.status==503 or parsed is not None and parsed[0]=='paused_unavailable' else None)
                        if paused:
                            commit(usage_revision,paused)
                            self._paused=True;self._catalog=();self._ticket=None
                            return done('paused_limit' if paused=='limit' else 'paused_unavailable')
                        trace.phase='post_response_reread'
                        if not still_current():return done('stale_or_cancelled' if not active() else 'dispatch_refused')
                        if response.status!=200:
                            commit(usage_revision,'uncertain')
                            self._paused=True;return done('provider_refused')
                        if path==_CATALOG:
                            trace.phase='catalog_parser';catalog=_catalog(response)
                            commit(usage_revision,'ready')
                            self._catalog=catalog;return done('catalog_fixture',self._catalog)
                        if parsed[0]=='completed_fixture':commit(usage_revision,'ready')
                        else:
                            commit(usage_revision,'uncertain');self._paused=True
                        return done(*parsed)
        except Exception as exc:
            with self._lock:
                stale=not active()
                if trace.refusal=='none':trace.refusal=exc.reason if type(exc) is CatalogResponseError else 'phase_refused'
                if attempted:self._paused=True;self._catalog=();self._ticket=None
            return done('stale_or_cancelled' if stale else 'dispatch_refused')
        finally:
            with self._lock:
                self._last_diagnostic=trace.snapshot();self._busy=False
    def catalog(self,*,confirmed):
        with self._lock:
            if confirmed is not True or self._selection is None or self._busy or self._paused:return 'dispatch_refused',None
            self._busy=True;selection=self._selection;generation=self._generation;self._catalog=();self._ticket=None
        return self._run(selection,generation,_CATALOG,None)
    def prepare(self,model,prompt,*,confirmed,plan_permission_confirmed):
        with self._lock:self._last_diagnostic=_Diagnostic('inference',phase='prompt_preparation',outcome='dispatch_refused').snapshot()
        p=_prompt(prompt)
        with self._lock:
            if confirmed is not True or plan_permission_confirmed is not True or self._busy or self._paused or not self._selection or model not in self._catalog or not self._ready():
                raise DispatchError('Explicit selected model and plan permission required')
            self._ticket=_Ticket(self._generation,*self._selection,model,p,self._clock()+60)
            return self._ticket
    def dispatch(self,ticket,*,confirmed):
        with self._lock:
            if (confirmed is not True or self._busy or self._paused or ticket is None or ticket is not self._ticket
                    or self._clock()>=ticket.expires or ticket.generation!=self._generation):
                return 'dispatch_refused',None
            self._ticket=None;self._busy=True
            selection=(ticket.slot,ticket.client,ticket.revision)
            body=json.dumps({'model':ticket.model,'input':[{'role':'user','content':ticket.prompt}],'store':False,'stream':True},ensure_ascii=False).encode()
        return self._run(selection,ticket.generation,_RESPONSES,body)
