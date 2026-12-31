import base64,hashlib,io,json,threading,tempfile,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from hover_local_ocr import LocalOCR,OCRError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
class OCRTests(unittest.TestCase):
 def test_real_local_engine_synthetic_image_and_http(self):
  exe=Path('/usr/bin/tesseract')
  if not exe.is_file():self.skipTest('Existing local Linux Tesseract unavailable; Windows not tested')
  try:from PIL import Image,ImageDraw,ImageFont
  except ImportError:self.skipTest('Existing Pillow unavailable; no new installation')
  font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
  if not font.exists():self.skipTest('Synthetic font unavailable')
  im=Image.new('RGB',(720,160),'white');ImageDraw.Draw(im).text((20,35),'Voltage 24 V',font=ImageFont.truetype(str(font),44),fill='black')
  b=io.BytesIO();im.save(b,'JPEG');frame=base64.b64encode(b.getvalue()).decode()
  with tempfile.TemporaryDirectory() as d:
   app=LocalFirst(Path(d));app.ocr=LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest())
   server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    def post(consent,token=True):
     headers={'Origin':server.origin,'Content-Type':'application/json'}
     if token:headers['X-LocalFirst-Token']=server.token
     req=Request(server.origin+'/api/read-screen',data=json.dumps({'frame':frame,'allow_local':consent,'request_id':'0'*32}).encode(),headers=headers)
     with build_opener(ProxyHandler({})).open(req,timeout=8) as r:return json.load(r)
    with self.assertRaises(HTTPError):post(True,False)
    self.assertFalse(post(False)['ok'])
    result=post(True);self.assertTrue(result['ok'],result);self.assertIn('Voltage 24 V',result['text'])
    app.stop();self.assertFalse(post(True)['ok'])
   finally:server.shutdown();server.server_close();thread.join()
 def test_disabled_no_engine(self):
  self.assertFalse(LocalOCR().ready())
  with self.assertRaises(OCRError):LocalOCR().read('invalid',lambda:True)

 def test_cancel_before_start_never_dispatches(self):
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as d:
   app=LocalFirst(Path(d));app.ocr=Mock()
   app.cancel_read_screen('a'*32)
   self.assertFalse(app.read_screen('synthetic',True,'a'*32)['ok'])
   app.ocr.read.assert_not_called()

 def test_cancel_inflight_discards_late_result(self):
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as d:
   app=LocalFirst(Path(d));app.ocr=Mock();entered=threading.Event();release=threading.Event();out=[]
   def read(frame,active):
    entered.set();release.wait(2);return 'must not publish'
   app.ocr.read.side_effect=read
   t=threading.Thread(target=lambda:out.append(app.read_screen('synthetic',True,'b'*32)));t.start()
   self.assertTrue(entered.wait(1));app.cancel_read_screen('b'*32);release.set();t.join(2)
   self.assertFalse(out[0]['ok']);self.assertNotIn('must not publish',out[0]['text'])
