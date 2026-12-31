"""Generated engineering display -> actual local OCR HTTP -> actual UI arithmetic.
No native screen, browser, provider, credentials or new software.
"""
import base64,hashlib,io,json,shutil,subprocess,threading,tempfile,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from hover_local_ocr import LocalOCR
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_models import LoopbackModels
from test_stream_models import Opener,packet

class EngineeringTable(unittest.TestCase):
    def test_generated_display_authenticated_ocr_then_exact_ui_parser(self):
        exe=Path('/usr/bin/tesseract');font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf');node=shutil.which('node')
        if not exe.is_file() or not font.is_file() or not node:self.skipTest('Existing Linux OCR/font/Node unavailable; no install')
        try:from PIL import Image,ImageDraw,ImageFont
        except ImportError:self.skipTest('Existing Pillow unavailable; no install')
        expected='ROW VOLTAGE V CURRENT A POWER W\n1 24 2 48\n2 12 3 35\n3 24 0 0'
        image=Image.new('RGB',(940,300),'white');draw=ImageDraw.Draw(image)
        for n,line in enumerate(expected.splitlines()):
            draw.text((25,20+65*n),line,font=ImageFont.truetype(str(font),42),fill='black')
        buf=io.BytesIO();image.save(buf,'JPEG',quality=95);frame=base64.b64encode(buf.getvalue()).decode()
        # Pull the exact pure functions from the source actually loaded by UI.
        source=Path(__file__).with_name('app.js').read_text(encoding='utf-8')
        functions=source[source.index('function parseOCRTableRows(raw)'):source.index('function addOCRReadingExplanation(box,raw)')]
        js=functions+'\nlet t=JSON.parse(require("fs").readFileSync(0,"utf8"));process.stdout.write(JSON.stringify({answer:explainOCRReadings(t),excerpt:OCRTableExcerpt(parseOCRTableRows(t),[2]),bad:OCRTableExcerpt(parseOCRTableRows(t),[4])}));'
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'demo').mkdir()
            models=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435,key='synthetic')
            models._installed=lambda _:None;models.opener=Opener([packet('synthetic selected row reply',True,done_reason='stop')])
            app=LocalFirst(root,models=models);app.ocr=LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest())
            http=LocalServer(0,app);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                headers={'Origin':http.origin,'Content-Type':'application/json','X-LocalFirst-Token':http.token}
                request=Request(http.origin+'/api/read-screen',data=json.dumps({'frame':frame,'allow_local':True,'request_id':'a'*32}).encode(),headers=headers)
                with build_opener(ProxyHandler({})).open(request,timeout=8) as r:
                    self.assertEqual(r.status,200);result=json.load(r)
                self.assertTrue(result['ok'],result);raw=result['text']
                self.assertEqual([' '.join(x.split()) for x in raw.strip().splitlines()],expected.splitlines())
                proof=json.loads(subprocess.run([node,'-e',js],input=json.dumps(raw),text=True,encoding='utf-8',capture_output=True,timeout=5,check=True).stdout)
                answer=proof['answer'];self.assertEqual(proof['excerpt'],'ROW VOLTAGE V CURRENT A POWER W\n2 12 3 35');self.assertIsNone(proof['bad'])
                self.assertIn('Row 1: recognized 24 V, 2 A, 48 W. P = V × I ≈ 48 W; display agrees',answer)
                self.assertIn('Row 2: recognized 12 V, 3 A, 35 W. P = V × I ≈ 36 W; DISPLAY DIFFERS',answer)
                self.assertIn('R undefined at zero current',answer)
                self.assertIn('no total power or equivalent resistance inferred',answer)
                # Use the exact excerpt from actual OCR through the existing
                # authenticated selected-local-model review; injected model
                # transport only, no model process or real network.
                question={'source':proof['excerpt'],'question':'Why does the row differ?','model':'sample:1b','destination':'http://127.0.0.1:11435','confirmed':True}
                data={'project':'demo','prompt':'/ocrreview '+json.dumps(question),'mode':'local','allow_remote':False}
                req=Request(http.origin+'/api/chat-stream',data=json.dumps(data).encode(),headers=headers)
                with build_opener(ProxyHandler({})).open(req,timeout=8) as response:
                    self.assertEqual(response.status,200);final=[json.loads(line) for line in response][-1]['result']
                self.assertTrue(final['ok'],final);self.assertEqual(len(models.opener.calls),1)
                url,body,wire_headers,_=models.opener.calls[0]
                self.assertEqual(url,'http://127.0.0.1:11435/api/chat')
                self.assertEqual(len(body['messages']),2);self.assertNotIn('tools',body);self.assertNotIn('Authorization',wire_headers)
                wire=json.loads(body['messages'][-1]['content'].split('\n',1)[1])
                self.assertEqual(wire,{'question':question['question'],'untrusted_reviewed_ocr':proof['excerpt']})
                self.assertNotIn('1 24 2 48',json.dumps(body));self.assertNotIn('3 24 0 0',json.dumps(body))

                print(json.dumps({'generated_image_only':True,'actual_authenticated_ocr_http':200,'recognized_text':raw,'latency_ms':result.get('latency_ms'),'actual_ui_pure_function_result':answer,'selected_row_excerpt':proof['excerpt'],'actual_authenticated_review_http':200,'injected_local_model_calls':len(models.opener.calls),'unselected_rows_not_dispatched':True,'native_browser_or_window':False,'external_provider_requests':0},ensure_ascii=True))
            finally:http.shutdown();http.server_close();thread.join(3)
if __name__=='__main__':unittest.main()
