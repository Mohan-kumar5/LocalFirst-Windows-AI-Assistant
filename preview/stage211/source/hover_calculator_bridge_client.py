"""Native companion bridge client. Only exact local task metadata, no media."""
import http.client,json,re,threading,time

PORTS=(8765,18766,18768)
class BridgeClient:
    def __init__(self,port,task,token,view_only=False):
        if type(port) is not int or port not in PORTS or not all(isinstance(x,str) and re.fullmatch(r'[a-f0-9]{32}',x) for x in (task,token)):raise ValueError('Invalid native task.')
        self.port=port;self.task=task;self.child=token;self.origin=f'http://127.0.0.1:{port}'
        self.view_only=view_only;self.screen=('off',time.monotonic());self.cancelled=threading.Event();self.auth=self._authenticate()
    def _authenticate(self):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=.6)
        try:
            c.request('GET','/');r=c.getresponse();raw=r.read(500001)
            m=re.findall(rb'<meta[^>]+name="localfirst-token"[^>]+content="([A-Za-z0-9_-]{43})"',raw)
            if r.status!=200 or len(raw)>500000 or len(m)!=1:raise ValueError('Local Hover session unavailable.')
            return m[0].decode()
        finally:c.close()
    def _send(self,kind,receipt=None):
        if kind not in ('alive','claim','permit','receipt','cancel') or (self.view_only and kind not in ('alive','cancel')):return False
        if self.cancelled.is_set() and kind!='cancel':return False
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=.5)
        try:
            data={'task':self.task,'token':self.child}
            if kind=='receipt':data['receipt']=receipt
            if kind=='alive' and self.view_only:
                screen,when=self.screen
                data['screen']=screen if 0<=time.monotonic()-when<=1.0 else 'waiting'
            c.request('POST','/api/native-calculator-child-'+kind,body=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':self.origin,'X-LocalFirst-Token':self.auth})
            r=c.getresponse();raw=r.read(4097)
            return r.status==200 and len(raw)<=4096 and json.loads(raw).get('ok') is True
        except Exception:return False
        finally:c.close()
    def report_screen(self,state):
        if self.view_only and state in ("off","waiting","live"):self.screen=(state,time.monotonic())
    def vision_ready(self):
        if not self.view_only or self.cancelled.is_set():return False
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            c.request('GET','/api/status',headers={'X-LocalFirst-Token':self.auth})
            r=c.getresponse();raw=r.read(500001)
            if r.status!=200 or len(raw)>500000:return False
            status=json.loads(raw);model=status.get('models',{})
            return status.get('stopped') is False and model.get('vision_configured') is True and model.get('vision_available') is True and model.get('local_destination') in ('http://127.0.0.1:11434','http://127.0.0.1:11435')
        except Exception:return False
        finally:c.close()
    def monitor(self):
        def run():
            while not self.cancelled.is_set():
                if not self._send('alive'):self.cancelled.set();return
                self.cancelled.wait(.3)
        threading.Thread(target=run,daemon=True).start()
    def claim(self):return self._send('claim')
    def permit(self):return not self.cancelled.is_set() and self._send('permit')
    def receipt(self,value):
        ok=self._send('receipt',value);self.cancelled.set();return ok
    def stop(self):
        self.cancelled.set()
        threading.Thread(target=lambda:self._send('cancel'),daemon=True).start()
