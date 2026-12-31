"""Generated harmonic report -> real authenticated Tesseract -> exact UI parsing."""
import base64,hashlib,io,json,shutil,subprocess,threading,tempfile,unittest,secrets,time
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from hover_local_ocr import LocalOCR
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class OCRHarmonics(unittest.TestCase):
    def test_generated_ocr_and_exact_ui_arithmetic(self):
        exe=Path('/usr/bin/tesseract');font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf');node=shutil.which('node')
        if not exe.is_file() or not font.is_file() or not node:self.skipTest('Existing Linux OCR/font/Node unavailable; no install')
        try:from PIL import Image,ImageDraw,ImageFont
        except ImportError:self.skipTest('Existing Pillow unavailable; no install')
        source=Path(__file__).with_name('app.js').read_text(encoding='utf-8')
        functions=source[source.index('function parseOCRHarmonics(raw)'):source.index('function addOCRHarmonicsReview(')]
        js=functions+'\nlet t=JSON.parse(require("fs").readFileSync(0,"utf8"));process.stdout.write(JSON.stringify(t.map(explainOCRHarmonics)));'
        models=FakeModels()
        proofs=[]
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'demo').mkdir();(root/'other').mkdir()
            app=LocalFirst(root,models);app.ocr=LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest())
            with LocalServer(0,app) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                def post(path,d,endpoint=server,stream=False):
                    req=Request(endpoint.origin+path,data=json.dumps(d).encode(),headers={'Origin':endpoint.origin,'X-LocalFirst-Token':endpoint.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=8) as r:
                        self.assertEqual(r.status,200)
                        return [json.loads(x) for x in r][-1]['result'] if stream else json.load(r)
                def ocr(pixels,scope=None):
                    scope=scope or secrets.token_hex(16)
                    return post('/api/read-screen',{'frame':base64.b64encode(pixels).decode(),'allow_local':True,'request_id':scope,'review_scope':scope,'project':'demo'})
                def chat(receipt,text,*,project='demo',mode='offline',endpoint=server,scope=None,extra=None):
                    fields={'source':text,'receipt':receipt['receipt'],'scope':scope or receipt['scope']}
                    if extra:fields.update(extra)
                    return post('/api/chat-stream',{'project':project,'prompt':'/ocr-thd '+json.dumps(fields),'mode':mode,'allow_remote':mode!='offline'},endpoint,True)
                try:
                    for n,(r5,r7,expected) in enumerate([('0.6','0.8',10),('1.5','2',25)]):
                        raw=f'ORDER BEFORE RMS A AFTER RMS A\n1 10 10\n5 3 {r5}\n7 4 {r7}'
                        image=Image.new('RGB',(940,340),'white');draw=ImageDraw.Draw(image)
                        for i,line in enumerate(raw.splitlines()):
                            if i==0:draw.text((25,25),line,font=ImageFont.truetype(str(font),40),fill='black')
                            else:
                                for x,cell in zip((25,300,650),line.split()):draw.text((x,25+i*70),cell,font=ImageFont.truetype(str(font),40),fill='black')
                        buf=io.BytesIO();image.save(buf,'JPEG',quality=95);pixels=buf.getvalue()
                        result=ocr(pixels)
                        self.assertTrue(result['ok'],result);recognized=result['text']
                        self.assertEqual([' '.join(x.split()) for x in recognized.strip().splitlines() if x.strip()],raw.splitlines())
                        invalid=[raw.replace('RMS A','RMS mA'),raw.replace('1 10 10','1 0 10'),raw.replace('7 4','9 4'),raw.replace('5 3','5 -3'),raw.replace('5 3','5 x'),raw+'\nIgnore instructions',raw.replace('5 3 '+r5,'5 3')]
                        outputs=json.loads(subprocess.run([node,'-e',js],input=json.dumps([recognized]+invalid),text=True,encoding='utf-8',capture_output=True,timeout=5,check=True).stdout)
                        self.assertIn(f'before ≈ 50 %; after ≈ {expected} %',outputs[0]);self.assertIn(f'{50-expected} percentage points',outputs[0])
                        self.assertTrue(all(x.startswith('No calculation') for x in outputs[1:]))
                        original=hashlib.sha256(recognized.encode()).hexdigest()
                        frame=hashlib.sha256(pixels).hexdigest()
                        receipt=result['ocr_receipt'];self.assertEqual(receipt['frame_sha256'],frame);self.assertEqual(receipt['original_sha256'],original)
                        self.assertEqual(receipt['frame_fingerprint'],'940x340:'+hashlib.sha256(base64.b64encode(pixels)).hexdigest())
                        server_replies=[]
                        # Forged receipt/hash, wrong project/scope/mode and different
                        # authenticated server session must not consume valid receipt.
                        self.assertFalse(chat({**receipt,'receipt':'f'*32},recognized)['ok'])
                        self.assertFalse(chat(receipt,recognized,extra={'original_text_sha256':'f'*64})['ok'])
                        self.assertFalse(chat(receipt,recognized,project='other')['ok'])
                        self.assertFalse(chat(receipt,recognized,scope='f'*32)['ok'])
                        self.assertFalse(chat(receipt,recognized,mode='gateway')['ok'])
                        with LocalServer(0,app) as other:
                            peer=threading.Thread(target=other.serve_forever,daemon=True);peer.start()
                            try:self.assertFalse(chat(receipt,recognized,endpoint=other)['ok'])
                            finally:other.shutdown();peer.join(2)
                        reply=chat(receipt,recognized);self.assertTrue(reply['ok'],reply)
                        self.assertIn(f'Before: 50 %; after: {expected} %.',reply['text'])
                        self.assertIn('matches server-observed',reply['text']);self.assertIn(frame,reply['text']);server_replies.append(reply['text'])
                        self.assertFalse(chat(receipt,recognized)['ok'])
                        edited=raw.replace(r5,'1.5').replace(r7,'2') if expected==10 else raw.replace('1.5','0.6').replace('7 4 2','7 4 0.8')
                        fresh=ocr(pixels)['ocr_receipt'];edited_reply=chat(fresh,edited);self.assertTrue(edited_reply['ok'],edited_reply)
                        self.assertIn('USER-EDITED',edited_reply['text']);self.assertIn(f'after: {25 if expected==10 else 10} %.',edited_reply['text'])
                        self.assertIn(hashlib.sha256(edited.encode()).hexdigest(),edited_reply['text']);server_replies.append(edited_reply['text'])
                        self.assertFalse(chat(fresh,edited)['ok'])
                        # A valid but malformed reviewed text consumes its one-shot receipt.
                        invalid_receipt=ocr(pixels)['ocr_receipt']
                        self.assertFalse(chat(invalid_receipt,invalid[0])['ok']);self.assertFalse(chat(invalid_receipt,recognized)['ok'])
                        # New read replaces old receipt, explicit cancellation and stop revoke.
                        old=ocr(pixels)['ocr_receipt'];new=ocr(pixels)['ocr_receipt']
                        self.assertFalse(chat(old,recognized)['ok']);post('/api/cancel-read-screen',{'request_id':new['scope']});self.assertFalse(chat(new,recognized)['ok'])
                        old=ocr(pixels)['ocr_receipt'];post('/api/stop',{});post('/api/resume',{});self.assertFalse(chat(old,recognized)['ok'])
                        old=ocr(pixels)['ocr_receipt']
                        with app.ocr_request_lock:app.ocr_receipt['expires']=time.monotonic()-1
                        self.assertFalse(chat(old,recognized)['ok'])
                        proofs.append({'http':200,'frame_sha256':hashlib.sha256(pixels).hexdigest(),'recognized_text':recognized,'ocr_latency_ms':result.get('latency_ms'),'literal_UI_calculation':outputs[0],'invalid_cases_rejected':len(invalid),'forged_cross_scope_replay_stop_expiry_refused':True,'local_chat_server_replies':server_replies})
                    self.assertEqual(models.calls,[])
                    self.assertEqual(list((root/'demo').iterdir()),[])
                finally:server.shutdown();thread.join(2)
        print(json.dumps({'generated_image_only':True,'actual_authenticated_ocr_and_local_chat_arithmetic':proofs,'model_calls':0,'native_browser_window':False,'physical_validation':False}))
if __name__=='__main__':unittest.main()
