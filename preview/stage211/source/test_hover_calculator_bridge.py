"""Real authenticated HTTP + injected child/process only; no Windows input/capture."""
import json,tempfile,threading,shutil,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_calculator_bridge import CalculatorBridge,PINNED,valid_receipt,TTL
from hover_calculator_action import ActionResult
from test_core import FakeModels

class Child:
 def __init__(self):self.code=None;self.killed=0;self.terminated=0
 def poll(self):return self.code
 def terminate(self):self.terminated+=1;self.code=0
 def wait(self,timeout):return self.code
 def kill(self):self.killed+=1;self.code=-1

class BridgeTests(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.source=self.root/'source';self.source.mkdir()
    for n in [*PINNED,'hover_native_composer.py']:shutil.copyfile(Path(__file__).with_name(n),self.source/n)
    self.exe=self.root/'python.exe';self.exe.write_bytes(b'fixture executable never run')
    workspace=self.root/'workspace';workspace.mkdir();(workspace/'demo').mkdir();(workspace/'other').mkdir()
    self.models=FakeModels();self.app=LocalFirst(workspace,models=self.models);self.calls=[];self.children=[];self.now=[100.]
    def factory(_project,port,assistant):
     return CalculatorBridge(self.source,port,assistant,platform='win32',executable=self.exe,dependency=lambda _:self.root,popen=self.spawn,clock=lambda:self.now[0],environ={'SystemRoot':'C:\\Windows','SECRET':'DO_NOT_COPY'},allowed_ports=(port,))
    self.server=LocalServer(0,self.app,calculator_factory=factory);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
 def spawn(self,args,**kw):
    self.calls.append((args,kw));child=Child();self.children.append(child);return child
 def tearDown(self):
    self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup();self.assertEqual(self.models.calls,[])
 def post(self,path,data,origin=None,token=True):
    headers={'Content-Type':'application/json','Origin':origin or self.server.origin}
    if token:headers['X-LocalFirst-Token']=self.server.token
    req=Request(self.server.origin+path,data=json.dumps(data).encode(),headers=headers)
    with urlopen(req,timeout=5) as r:return json.loads(r.read())
 def preview(self):
    return self.post('/api/native-calculator-preview',{'project':'demo','action':'calculator.press7'})
 def launch(self):
    p=self.preview();self.assertTrue(p['launch_enabled'],p);self.assertEqual(self.calls,[])
    r=self.post('/api/native-calculator-launch',{'task':p['task'],'challenge':p['challenge'],'confirm':True});self.assertTrue(r['ok'],r)
    args,kw=self.calls[-1];self.assertEqual(args[-8::2],['--bridge-port','--bridge-task','--bridge-token','--bridge-site']);self.assertEqual(kw['shell'],False);self.assertNotIn('DO_NOT_COPY',str(kw['env']))
    return p['task'],args[-3]
 def child(self,kind,task,token,**extra):return self.post('/api/native-calculator-child-'+kind,{'task':task,'token':token,**extra})
 def test_auth_confirmation_and_fixed_scope(self):
    data={'project':'demo','action':'calculator.press7'}
    for kw in ({'token':False},{'origin':'https://else.invalid'}):
     with self.assertRaises(HTTPError) as e:self.post('/api/native-calculator-preview',data,**kw)
     self.assertEqual(e.exception.code,403)
    self.assertFalse(self.post('/api/native-calculator-preview',{**data,'action':'arbitrary'})['ok'])
    p=self.preview();self.assertEqual(self.calls,[])
    for q in ({'task':p['task'],'challenge':p['challenge'],'confirm':False},{'task':p['task'],'challenge':'a'*32,'confirm':True},{'task':p['task'],'challenge':p['challenge'],'confirm':True,'args':['launch']}):
     self.assertFalse(self.post('/api/native-calculator-launch',q)['ok'])
    self.assertEqual(self.calls,[])
 def test_one_use_receipt_not_server_verified(self):
    task,token=self.launch()
    self.assertFalse(self.child('claim',task,'0'*32)['ok'])
    self.assertFalse(self.child('permit',task,token)['ok'])
    self.assertTrue(self.child('claim',task,token)['ok']);self.assertFalse(self.child('claim',task,token)['ok'])
    self.assertTrue(self.child('permit',task,token)['ok'])
    receipt=ActionResult('observed',True,1,2,'7').receipt()
    self.assertFalse(self.child('receipt',task,token,receipt={**receipt,'server_verified':True})['ok'])
    self.assertTrue(self.child('receipt',task,token,receipt=receipt)['ok'])
    self.assertFalse(self.child('receipt',task,token,receipt=receipt)['ok'])
    s=self.post('/api/native-calculator-status',{'task':task,'project':'demo'})
    self.assertEqual(s['receipt'],receipt);self.assertFalse(s['server_verified']);self.assertNotIn(token,str(s))
    self.assertFalse(self.post('/api/native-calculator-status',{'task':task,'project':'other'})['ok'])
 def test_global_stop_refuses_late_receipt_and_only_own_child(self):
    task,token=self.launch();self.assertTrue(self.child('claim',task,token)['ok'])
    self.assertTrue(self.post('/api/stop',{})['stopped']);self.assertEqual(self.children[0].terminated,1)
    self.assertFalse(self.child('permit',task,token)['ok'])
    self.assertFalse(self.child('receipt',task,token,receipt=ActionResult('observed',True,1,2,'7').receipt())['ok'])
    s=self.post('/api/native-calculator-status',{'task':task,'project':'demo'});self.assertEqual(s['state'],'cancelled');self.assertIsNone(s['receipt']);self.assertTrue(s['claimed'])
 def test_expiry_rejects_late_claim(self):
    task,token=self.launch();self.now[0]+=TTL+1;self.assertFalse(self.child('claim',task,token)['ok']);self.assertEqual(self.children[0].terminated,1)
 def test_real_bridge_client_auth_claim_permit_receipt(self):
    from unittest.mock import patch
    from hover_calculator_bridge_client import BridgeClient
    task,token=self.launch()
    with patch('hover_calculator_bridge_client.PORTS',(self.server.server_port,)):
     client=BridgeClient(self.server.server_port,task,token)
     self.assertTrue(client._send('alive'));self.assertTrue(client.claim());self.assertTrue(client.permit())
     self.assertTrue(client.receipt(ActionResult('observed',True,1,2,'7').receipt()));self.assertTrue(client.cancelled.is_set())
     self.assertFalse(client.permit())
 def test_view_only_heartbeat_does_not_authorize_action(self):
    p=self.post('/api/native-calculator-preview',{'project':'demo','action':'screen.view'})
    self.assertTrue(p['launch_enabled']);self.assertEqual(self.calls,[])
    self.assertTrue(self.post('/api/native-calculator-launch',{'task':p['task'],'challenge':p['challenge'],'confirm':True})['ok'])
    args,kw=self.calls[-1];self.assertEqual(args[-1],'--bridge-view-only');token=args[-4]
    task=p['task']
    self.assertFalse(self.child('claim',task,token)['ok'])
    self.assertFalse(self.child('permit',task,token)['ok'])
    self.assertFalse(self.child('alive',task,token,screen='live',frame='secret')['ok'])
    self.assertFalse(self.child('alive',task,token,screen='fake')['ok'])
    self.assertTrue(self.child('alive',task,token,screen='off')['ok'])
    status=lambda:self.post('/api/native-calculator-status',{'project':'demo','task':task})
    self.assertEqual(status()['screen'],'off')
    self.assertTrue(self.child('alive',task,token,screen='live')['ok'])
    self.assertEqual(status()['screen'],'live');self.assertFalse(status()['server_verified'])
    self.now[0]+=2;self.assertEqual(status()['screen'],'unconfirmed')
    self.assertFalse(self.preview()['ok']);self.assertEqual(len(self.calls),1)
    self.assertTrue(self.post('/api/stop',{})['stopped']);self.assertEqual(self.children[0].terminated,1)
    self.assertFalse(self.child('alive',task,token,screen='live')['ok'])
    self.assertEqual(status()['screen'],'unconfirmed')
 def test_floating_screen_controller_real_http_launch_and_stop(self):
    import time
    from unittest.mock import patch
    from hover_native_composer import LoopbackClient,ScreenController
    from hover_calculator_bridge_client import BridgeClient
    class FixtureClient(LoopbackClient):allowed_ports=(self.server.server_port,)
    c=FixtureClient(self.server.server_port);state=ScreenController(c)
    self.assertTrue(state.start('demo'));self.assertFalse(state.start('demo'))
    def until(condition):
     end=time.monotonic()+4
     while time.monotonic()<end:
      state.poll()
      if condition():return
      time.sleep(.02)
     self.fail('expected state not reached: '+state.status)
    until(lambda:len(self.calls)==1)
    args,_=self.calls[-1];task=args[-6];token=args[-4]
    with patch('hover_calculator_bridge_client.PORTS',(self.server.server_port,)):
     child=BridgeClient(self.server.server_port,task,token,view_only=True)
     self.assertFalse(child.vision_ready());self.assertFalse(child.claim())
     child.report_screen('live');self.assertTrue(child._send('alive'))
     until(lambda:state.status.startswith('SCREEN LIVE'))
     child.screen=('live',time.monotonic()-2);self.assertTrue(child._send('alive'))
     until(lambda:'waiting for fresh frame' in state.status)
     self.assertTrue(state.stop());until(lambda:not state.running)
     self.assertEqual(self.children[0].terminated,1)
     self.assertFalse(child._send('alive'));self.assertNotIn('SCREEN LIVE',state.status)
 def test_screen_failed_owned_child_cleanup_quarantines_controller(self):
    import time
    from unittest.mock import patch
    from hover_native_composer import LoopbackClient,ScreenController
    class FixtureClient(LoopbackClient):allowed_ports=(self.server.server_port,)
    state=ScreenController(FixtureClient(self.server.server_port))
    def until(pred):
     end=time.monotonic()+4
     while time.monotonic()<end:
      state.poll()
      if pred():return
      time.sleep(.015)
     self.fail("fixture did not settle")
    self.assertTrue(state.start("demo"));until(lambda:len(self.children)==1)
    task=self.calls[0][0][-6];child=self.children[0]
    with patch.object(child,"terminate",side_effect=RuntimeError("synthetic private process detail")):
     state.stop();until(lambda:not state.running)
     self.assertTrue(state.quarantined)
     self.assertIn("UNCONFIRMED",state.status)
     self.assertFalse(state.start("other"));self.assertEqual(len(self.calls),1)
     self.assertFalse(self.post("/api/native-calculator-preview",{"project":"demo","action":"screen.view"})["ok"])
     receipt=self.post("/api/native-calculator-cancel",{"project":"demo","task":task})
     self.assertIs(receipt["process_cleanup_confirmed"],False)
     self.assertNotIn("private process detail",str(receipt))
    child.code=0 # fixture disposal only, not proof that a driver stopped
    state.poll();self.assertFalse(state.start("demo"))

 def test_view_cancel_receipt_confirms_only_owned_process_and_next_start(self):
    import time
    from hover_native_composer import LoopbackClient,ScreenController
    class FixtureClient(LoopbackClient):allowed_ports=(self.server.server_port,)
    state=ScreenController(FixtureClient(self.server.server_port))
    def until(pred):
     end=time.monotonic()+4
     while time.monotonic()<end:
      state.poll()
      if pred():return
      time.sleep(.015)
     self.fail("fixture did not settle")
    self.assertTrue(state.start("demo"));until(lambda:len(self.children)==1)
    task=self.calls[0][0][-6]
    state.stop();until(lambda:not state.running)
    receipt=self.post("/api/native-calculator-cancel",{"project":"demo","task":task})
    self.assertIs(receipt["process_cleanup_confirmed"],True)
    self.assertIs(receipt["server_verified"],False)
    self.assertFalse(state.quarantined)
    self.assertIn("capture release unverified",state.status)
    self.assertTrue(state.start("other"));until(lambda:len(self.children)==2)
    state.stop();until(lambda:not state.running)

 def test_view_missing_cancel_proof_after_launch_is_not_rearmed(self):
    import time
    from hover_native_composer import LoopbackClient,ScreenController
    class FixtureClient(LoopbackClient):
     allowed_ports=(self.server.server_port,)
     def screen_post(inner,op,record,token):
      r=super().screen_post(op,record,token)
      if op=="cancel":r.pop("process_cleanup_confirmed",None)
      return r
    state=ScreenController(FixtureClient(self.server.server_port))
    self.assertTrue(state.start("demo"))
    end=time.monotonic()+4
    while not self.children and time.monotonic()<end:state.poll();time.sleep(.015)
    self.assertEqual(len(self.children),1);state.stop()
    end=time.monotonic()+4
    while state.running and time.monotonic()<end:state.poll();time.sleep(.015)
    self.assertFalse(state.running);self.assertTrue(state.quarantined)
    self.assertFalse(state.start("demo"));self.assertEqual(len(self.calls),1)

 def test_view_launch_stopped_mid_request_is_cancelled(self):
    from hover_native_composer import LoopbackClient,ScreenController
    import time
    entered=threading.Event();release=threading.Event()
    class FixtureClient(LoopbackClient):
     allowed_ports=(self.server.server_port,)
     def screen_post(inner,op,record,token):
      r=super().screen_post(op,record,token)
      if op=='launch':entered.set();release.wait(2)
      return r
    state=ScreenController(FixtureClient(self.server.server_port))
    self.assertTrue(state.start('demo'))
    try:
     self.assertTrue(entered.wait(3));self.assertTrue(state.stop())
    finally:release.set()
    end=time.monotonic()+4
    while state.running and time.monotonic()<end:state.poll();time.sleep(.02)
    self.assertFalse(state.running);self.assertEqual(self.children[0].terminated,1)
 def test_validation_rejects_unrelated_or_same_frame_receipt(self):
    r=ActionResult('observed',True,1,2,'7').receipt()
    self.assertTrue(valid_receipt(r))
    for bad in ({**r,'after_sequence':1},{**r,'observed_display':'8'},{**r,'extra':'image'},{**r,'action':'click'}):self.assertFalse(valid_receipt(bad))
if __name__=='__main__':unittest.main()
