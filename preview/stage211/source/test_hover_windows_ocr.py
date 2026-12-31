"""Real adapter entry/transport contract with injected worker, no actual Windows activity."""
import base64, json, subprocess, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError
from hover_windows_ocr import WindowsOCR, _PROBE, _READ, _command, _run, jpeg_dimensions, OCRCleanupError
from hover_local_ocr import OCRError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer

# Minimal synthetic JPEG header for worker boundary tests, never native-decoded.
def header(w=640,h=360):
    return b'\xff\xd8\xff\xc0\x00\x0b\x08'+h.to_bytes(2,'big')+w.to_bytes(2,'big')+b'\x01\x01\x11\x00\xff\xd9'
def encoded(w=640,h=360):return base64.b64encode(header(w,h)).decode()

class WorkerTests(unittest.TestCase):
 def test_fixed_command_no_interpolation_or_execution_policy_override(self):
    exe=Path('/synthetic/powershell.exe')
    for script in (_PROBE,_READ):
      cmd=_command(exe,script)
      self.assertEqual(cmd[1:5],['-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand'])
      self.assertEqual(base64.b64decode(cmd[-1]).decode('utf-16le'),script)
    with self.assertRaises(OCRError):_command(exe,'user-supplied arbitrary script')
    self.assertIn('TryCreateFromUserProfileLanguages',_PROBE)
    self.assertIn('RecognizeAsync',_READ)
    self.assertIn('AsRandomAccessStream',_READ)
    self.assertNotIn('Out-File',_READ)
 def test_native_unsupported_and_no_implicit_default(self):
    import os
    if os.name!='nt':
      worker=WindowsOCR();self.assertFalse(worker.probe());self.assertFalse(worker.ready())
    with tempfile.TemporaryDirectory() as d:
      self.assertFalse(LocalFirst(Path(d)).ocr.ready())
 def test_explicit_enable_route_does_not_capture_or_fallback(self):
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as d:
      app=LocalFirst(Path(d));engine=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(return_value=b'READY'))
      with patch('hover_windows_ocr.WindowsOCR',return_value=engine) as factory:
        self.assertFalse(app.enable_windows_ocr(False)['ok']);factory.assert_not_called()
        self.assertTrue(app.enable_windows_ocr(True)['ok']);self.assertIs(app.ocr,engine)
        engine.runner.assert_called_once()
        self.assertEqual(engine.runner.call_args.args[1],_PROBE)
        app.stop();self.assertFalse(app.enable_windows_ocr(True)['ok'])
    with tempfile.TemporaryDirectory() as d:
      app=LocalFirst(Path(d));engine=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(return_value=b'NO'))
      with patch('hover_windows_ocr.WindowsOCR',return_value=engine):
        self.assertFalse(app.enable_windows_ocr(True)['ok']);self.assertIs(app.ocr,engine);self.assertFalse(app.ocr.ready())
 def test_header_bounds_and_malformed_refused_before_worker(self):
    self.assertEqual(jpeg_dimensions(header()),(640,360))
    for raw in (header(961,1),header(1,961),header(0,1),b'bad',header()[:7]):
      with self.assertRaises(ValueError):jpeg_dimensions(raw)
    runner=Mock(return_value=b'READY')
    engine=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=runner)
    self.assertTrue(engine.probe())
    with self.assertRaises(OCRError):engine.read(encoded(9999,10),lambda:True)
    runner.assert_called_once()
 def test_probe_failure_and_invalid_response(self):
    for response in (b'No engine',b'READY\n',b''):
      e=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(return_value=response))
      self.assertFalse(e.probe())
    for response in (b'ERROR',b'OK:not base64!',b'OK:'+base64.b64encode(b'x'*16001)):
      e=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(side_effect=[b'READY',response]))
      self.assertTrue(e.probe())
      with self.assertRaises(OCRError):e.read(encoded(),lambda:True)
 def test_authenticated_actual_entry_with_injected_native_worker_and_no_model(self):
    calls=[]
    def runner(exe,script,data,active):
      calls.append((script,data))
      if script==_PROBE:return b'READY'
      self.assertTrue(active());return b'OK:'+base64.b64encode('Voltage 24 V தமிழ்'.encode())
    with tempfile.TemporaryDirectory() as d:
      from unittest.mock import patch
      app=LocalFirst(Path(d));engine=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=runner)
      server=LocalServer(0,app)
      th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
      try:
       def post(consent,auth=True,enable=False):
        headers={'Origin':server.origin,'Content-Type':'application/json'}
        if auth:headers['X-LocalFirst-Token']=server.token
        body={'allow_local':consent} if enable else {'frame':encoded(),'allow_local':consent,'request_id':'a'*32}
        req=Request(server.origin+('/api/enable-windows-ocr' if enable else '/api/read-screen'),data=json.dumps(body).encode(),headers=headers)
        with build_opener(ProxyHandler({})).open(req,timeout=5) as r:return json.load(r)
       with patch('hover_windows_ocr.WindowsOCR',return_value=engine):
        with self.assertRaises(HTTPError):post(True,False,True)
        self.assertFalse(post(False,True,True)['ok']);self.assertEqual(calls,[])
        self.assertTrue(post(True,True,True)['ok']);self.assertEqual(len(calls),1)
       with self.assertRaises(HTTPError):post(True,False)
       self.assertFalse(post(False)['ok']);self.assertEqual(len(calls),1)
       response=post(True);self.assertTrue(response['ok']);self.assertEqual(response['text'],'Voltage 24 V தமிழ்')
       self.assertEqual(calls[1],(_READ,encoded().encode('ascii')))
       app.stop();self.assertFalse(post(True)['ok']);self.assertEqual(len(calls),2)
      finally:server.shutdown();server.server_close();th.join()
 def test_process_cancellation_and_timeout_kill_only_owned_worker(self):
    exe=Path('/synthetic/powershell.exe');p=Mock()
    p.poll.side_effect=[None,0]
    p.communicate.side_effect=[subprocess.TimeoutExpired('fixed',.1),(b'',b'')]
    active=Mock(side_effect=[True,True,False])
    with self.assertRaises(OCRError):_run(exe,_READ,b'input',active,popen=Mock(return_value=p))
    p.kill.assert_called_once()
    q=Mock();q.poll.side_effect=[None,0];q.communicate.return_value=(b'',b'')
    with self.assertRaises(OCRError):_run(exe,_READ,b'input',lambda:True,timeout=0,popen=Mock(return_value=q))
    q.kill.assert_called_once()
 def test_cleanup_unconfirmed_disables_engine(self):
    e=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(side_effect=[b'READY',OCRCleanupError('unconfirmed')]))
    self.assertTrue(e.probe())
    with self.assertRaises(OCRCleanupError):e.read(encoded(),lambda:True)
    self.assertFalse(e.ready());self.assertTrue(e.cleanup_unconfirmed);self.assertFalse(e.probe())

 def test_unconfirmed_probe_cleanup_blocks_new_enable(self):
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as d:
      app=LocalFirst(Path(d));e=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=Mock(side_effect=OCRCleanupError('unconfirmed')))
      with patch('hover_windows_ocr.WindowsOCR',return_value=e) as factory:
        self.assertFalse(app.enable_windows_ocr(True)['ok']);self.assertTrue(e.cleanup_unconfirmed)
        self.assertFalse(app.enable_windows_ocr(True)['ok']);factory.assert_called_once()
if __name__=='__main__':unittest.main()
