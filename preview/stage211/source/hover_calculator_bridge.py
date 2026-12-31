"""One authenticated, explicit chat-to-native Calculator companion task.
No screenshot, HWND, raw capture, user text, model request or input from server.
The native report is not server-verified evidence. No arbitrary launch args.
"""
import hashlib,hmac,importlib.metadata,importlib.util,ntpath,os
from pathlib import Path
import re,secrets,subprocess,sys,sysconfig,threading,time
from hover_native_launch import _inventory,_stamp,_file,PORTS

TTL=150.0
PREVIEW_TTL=30.0
ACTION='calculator.press7'
VIEW='screen.view'
VIEW_STATES=('off','waiting','live')
PINNED={'seyvi_native_capture.py': 'd8b0395611778c8621b8f38cfc472a4705f6059a43ced3cabcdbf31f46b53395', 'hover_calculator_bridge_client.py': '092cefb06e63b06973382f4caa6efc8aeda622bd0dfe1d74043cbf51d7200e26', 'hover_calculator_action.py': 'bb881ad4830d29e7502551e32be97e291df1940f87ee957b70ce393ba1c1b1ed', 'hover_uia_calculator.py': '6840a34aac63cdf8c730fbbf48e0b8156ea5bd7cdba4a7013360ec2b658bc5c1', 'hover_capture_types.py': 'e60e45a509b3655ba75ac1e149190243d5accdf59fea77fc9f5b9265e0ed0d39', 'hover_screen_settle.py': '7cb68e14eade2473775102786d3f853dc9303eedb411c2c0d499b334bee0a121', 'hover_dpi_context.py': '351b7c68d356b0bbd4e5b1809ecc02bebcef43b4aeec2f45f99a87b6cf62aab1', 'hover_fresh_capture.py': '6944c86417537fdfd9c5529467b9c57ae68b8482e3c80e168d6737ced6a986d2'}
TOKEN=re.compile(r'[a-f0-9]{32}\Z')
EXPECTED_KEYS={'schema','action','state','dispatch_started','before_sequence','after_sequence','observed_display','evidence_source','server_verified'}
def valid_receipt(v):
    if (type(v) is not dict or set(v)!=EXPECTED_KEYS or
        v['schema']!='hover.calculator-action.v1' or v['action']!=ACTION or
        v['evidence_source']!='native-selected-window-local-report' or v['server_verified'] is not False or
        type(v['state']) is not str or type(v['dispatch_started']) is not bool):return False
    b,a=v['before_sequence'],v['after_sequence']
    seq=lambda x:type(x) is int and 0<x<=2**31-1
    if v['state']=='observed':return v['dispatch_started'] and seq(b) and seq(a) and a>b and v['observed_display']=='7'
    if v['state']=='uncertain':return v['dispatch_started'] and seq(b) and a is None and v['observed_display'] is None
    return v['state']=='refused' and not v['dispatch_started'] and (b is None or seq(b)) and a is None and v['observed_display'] is None

def dependency_site(executable):
    """Only installed interpreter-owned site package directory, no site hooks."""
    if importlib.metadata.version('windows-capture')!='2.0.1' or importlib.metadata.version('pywinauto')!='0.6.9':raise ValueError('Pinned capture/UIA unavailable.')
    for name in ('windows_capture','pywinauto','cv2','numpy','tkinter'):
        if importlib.util.find_spec(name) is None:raise ValueError('Existing reviewed dependencies unavailable.')
    site=Path(sysconfig.get_paths()['purelib'])
    base=executable.parent.parent if executable.parent.name.casefold()=='scripts' else executable.parent
    if not site.is_absolute() or site.resolve(strict=True)!=site or not site.is_relative_to(base):
        raise ValueError('Interpreter-owned dependencies unavailable.')
    _stamp(site.lstat(),regular=False)
    for name in ('windows_capture','pywinauto','cv2','numpy'):
        spec=importlib.util.find_spec(name)
        if not spec or not spec.origin or not Path(spec.origin).resolve(strict=True).is_relative_to(site):raise ValueError('Unexpected dependency location.')
    return site

class CalculatorBridge:
    def __init__(self,project,port,assistant,*,platform=None,executable=None,dependency=None,popen=None,clock=None,environ=None,allowed_ports=None,manifest_sha256=None):
        self.project=Path(project);self.manifest_sha256=manifest_sha256;self.port=port;self.assistant=assistant
        self.platform=sys.platform if platform is None else platform;self.exe=Path(sys.executable if executable is None else executable)
        self.dependency=dependency_site if dependency is None else dependency;self.popen=subprocess.Popen if popen is None else popen
        self.clock=time.monotonic if clock is None else clock;self.env=os.environ if environ is None else environ
        self.allowed_ports=PORTS if allowed_ports is None else tuple(allowed_ports)
        self.lock=threading.RLock();self.row=None;self.owned=None;self.timer=None;self.uncertain=False;self.closed=False;self.base=None
        if self.platform=='win32' and self.port in self.allowed_ports:
            try:
                if self.project.resolve(strict=True)!=self.project or self.exe.resolve(strict=True)!=self.exe or self.exe.suffix.casefold()!='.exe':raise ValueError()
                self.base=_inventory(self.project,self.manifest_sha256);self.exe_stamp=_stamp(self.exe.lstat())
                if any(_file(self.project/n)[1]!=digest for n,digest in PINNED.items()):raise ValueError()
            except Exception:self.base=None
    def _expire(self,row):
        with self.lock:
            if self.row is row and self.clock()>=row["deadline"]:self._retire()
    def _state(self,ok,text,**kw):return {'ok':ok,'text':text,'server_verified':False,**kw}
    def _valid_project(self,project):
        try:self.assistant.registry.get(project);return True
        except Exception:return False
    def _live(self,r):
        return (not self.closed and not self.assistant.approvals.stopped and r is self.row and
                r['generation']==self.assistant.generation and self.clock()<r['deadline'] and self._valid_project(r['project']))
    def _running(self):
        if self.owned is None:return False
        try:
            if self.owned.poll() is None:return True
            self.owned=None;return False
        except Exception:self.uncertain=True;return None
    def _cleanup(self):
        if self._running() is not True:return
        child=self.owned
        try:
            child.terminate()
            try:child.wait(timeout=1)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=1)
            if self._running() is not False:self.uncertain=True
        except Exception:self.uncertain=True
    def _retire(self):
        if self.row and self.row['state'] not in ('cancelled','expired','exited'):
            self.row['state']='expired' if self.clock()>=self.row['deadline'] else 'cancelled'
            self.row['challenge']=None;self.row['child']=None;self.row['receipt']=None
        self._cleanup()
        if self.timer is not None:self.timer.cancel();self.timer=None
    def _refresh(self):
        if self.row and not self._live(self.row):self._retire()
        if self.row and self.row['state'] in ('launched','claimed') and self._running() is not True:
            self.row['state']='exited';self.row['child']=None
    def _ready(self):
        if self.platform!='win32' or self.port not in self.allowed_ports:return False,'Windows companion requires a supported Hover port.'
        if self.closed or self.assistant.approvals.stopped:return False,'Shared Stop or server shutdown active.'
        if self.base is None or self.uncertain:return False,'Own project/interpreter or prior process outcome unconfirmed.'
        try:
            if _inventory(self.project,self.manifest_sha256)!=self.base or _stamp(self.exe.lstat())!=self.exe_stamp:return False,'Own source changed; review before launch.'
            self.dependency(self.exe)
        except Exception:return False,'Reviewed existing capture/UIA/CV dependencies unavailable; no download or install.'
        return True,'Ready to request fixed companion; no capture, input or model request yet.'
    def preview(self,data):
        with self.lock:
            self._refresh()
            if (type(data)is not dict or set(data)!={'project','action'} or data['action'] not in (ACTION,VIEW) or not isinstance(data['project'],str) or not self._valid_project(data['project'])):return self._state(False,'Exact selected project and fixed native action required.')
            if self._running() is not False or self.uncertain or (self.row and self.row['state'] in ('launched','claimed')):return self._state(False,'One owned companion at a time; no automatic retry.')
            if self.assistant.approvals.stopped:return self._state(False,'Shared Stop active.')
            ready,message=self._ready()
            self.row={'id':secrets.token_hex(16),'action':data['action'],'screen':'off','screen_at':None,'project':data['project'],'generation':self.assistant.generation,'state':'preview','deadline':self.clock()+PREVIEW_TTL,'challenge':secrets.token_hex(16) if ready else None,'child':None,'receipt':None,'claimed':False}
            return self._state(True,message,task=self.row['id'],challenge=self.row['challenge'],launch_enabled=ready,expires_ms=int(PREVIEW_TTL*1000))
    def launch(self,data,connected=lambda:True):
        with self.lock:
            self._refresh();r=self.row
            if (type(data)is not dict or set(data)!={'task','challenge','confirm'} or data['confirm'] is not True or not r or not self._live(r) or r['state']!='preview' or data['task']!=r['id'] or not isinstance(data['challenge'],str) or not isinstance(r['challenge'],str) or not hmac.compare_digest(data['challenge'],r['challenge'])):return self._state(False,'Fresh exact launch confirmation required.')
            r['challenge']=None
            ready,message=self._ready()
            if not ready or not connected() or self._running() is not False:return self._state(False,message if not ready else 'Disconnected or prior process active.')
            try:
                site=self.dependency(self.exe);cache=self.project/('.hover-calculator-no-cache-'+r['id'])
                if cache.exists() or cache.is_symlink():raise ValueError()
                env={k:self.env[k] for k in ('SystemRoot','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOMEDRIVE','HOMEPATH') if isinstance(self.env.get(k),str)}
                root=env.get('SystemRoot') or env.get('WINDIR')
                if not root:raise ValueError()
                env['SystemRoot']=root;env['PATH']=';'.join((str(self.exe.parent),ntpath.join(root,'System32'),root))
                child=secrets.token_hex(16)
                args=[str(self.exe),'-E','-s','-S','-B','-X','pycache_prefix='+str(cache),str(self.project/'seyvi_native_capture.py'),'--bridge-port',str(self.port),'--bridge-task',r['id'],'--bridge-token',child,'--bridge-site',str(site)]
                if r['action']==VIEW:args.append('--bridge-view-only')
                with self.assistant.approvals.lock:
                    if not self._live(r) or not connected():return self._state(False,'Stopped or disconnected before request.')
                    self.owned=self.popen(args,shell=False,cwd=str(self.project),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0x08000000))
                    if not all(callable(getattr(self.owned,n,None)) for n in ('poll','terminate','kill','wait')):raise ValueError()
                    r.update(state='launched',deadline=self.clock()+TTL,child=child)
                    if self.timer is not None:self.timer.cancel()
                    self.timer=threading.Timer(TTL,self._expire,args=(r,));self.timer.daemon=True;self.timer.start()
                return self._state(True,'Own selected-window viewer launch requested; explicitly choose a window and Start. No input control.' if r['action']==VIEW else 'Own companion launch requested; native window not independently verified. Select Calculator and explicitly Start, Preview, then Authorize.')
            except Exception:self.uncertain=True;r['state']='exited';r['child']=None;return self._state(False,'Launch outcome unconfirmed; no automatic retry.')
    def child(self,kind,data):
        with self.lock:
            self._refresh();r=self.row
            expected={'task','token'}|({'receipt'} if kind=='receipt' else {'screen'} if kind=='alive' and r and r['action']==VIEW else set())
            if type(data)is not dict or set(data)!=expected or not r or not self._live(r) or self._running() is not True or data['task']!=r['id'] or not isinstance(data['token'],str) or not isinstance(r['child'],str) or not hmac.compare_digest(data['token'],r['child']):return self._state(False,'Companion task stale, stopped or invalid.')
            if kind=='cancel':
                r['state']='cancelled';r['child']=None;return self._state(True,'Native control stopped; any previous dispatch remains uncertain.')
            if r['action']==VIEW:
                if kind!='alive' or data['screen'] not in VIEW_STATES or r['state']!='launched':return self._state(False,'View-only companion; no action permission.')
                r['screen'],r['screen_at']=data['screen'],self.clock()
                return self._state(True,'Selected-window heartbeat received; native self-report only.')
            if kind=='claim':
                if r['state']!='launched':return self._state(False,'One-use action already claimed.')
                r['state']='claimed';r['claimed']=True;return self._state(True,'One native action may be reviewed and attempted; native checks and consent still required.')
            if kind=='permit':
                return self._state(r['state']=='claimed','Current native action permit.' if r['state']=='claimed' else 'No current native action permit.')
            if kind=='alive':return self._state(r['state'] in ('launched','claimed'),'Current companion task.')
            if kind=='receipt' and r['state']=='claimed' and valid_receipt(data['receipt']):
                r['receipt']=dict(data['receipt']);r['state']='reported';r['child']=None
                return self._state(True,'Native local report received; not independently verified by server.')
            return self._state(False,'Invalid, duplicate or unclaimed receipt.')
    def status(self,data):
        with self.lock:
            self._refresh();r=self.row
            if type(data)is not dict or set(data)!={'task','project'} or not r or data['task']!=r['id'] or data['project']!=r['project']:return self._state(False,'Task unavailable.')
            if r['action']==VIEW:
                screen=r['screen'] if r['state']=='launched' and r['screen_at'] is not None and 0<=self.clock()-r['screen_at']<=1.5 else 'unconfirmed'
                return self._state(True,'Native screen status self-reported; no raw capture in status.',state=r['state'],screen=screen,action=VIEW)
            return self._state(True,'Native task status only; no model or capture sent to server.',state=r['state'],receipt=r['receipt'],claimed=r['claimed'])
    def cancel(self,data):
        with self.lock:
            r=self.row
            if type(data)is not dict or set(data)!={'task','project'} or not r or data['task']!=r['id'] or data['project']!=r['project']:return self._state(False,'Task unavailable.')
            self._retire()
            if r['action']==VIEW:
                # Only owned-process termination evidence, not driver/capture
                # release or independent visual verification. Sticky native
                # uncertainty must not be disguised as a successful cleanup.
                return self._state(True,'Cancellation requested; owned process cleanup reported separately.',
                                   process_cleanup_confirmed=self.owned is None and not self.uncertain)
            return self._state(True,'Cancellation requested; any already dispatched input cannot be undone.')
    def stop(self):
        with self.lock:self._retire()
    def shutdown(self):
        with self.lock:self.closed=True;self._retire();self._cleanup()
