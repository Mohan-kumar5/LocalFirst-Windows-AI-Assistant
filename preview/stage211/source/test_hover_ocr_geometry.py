"""Actual local OCR geometry (generated pixels), strict protocol, dummy native worker."""
import base64
import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from unittest.mock import Mock
from hover_local_ocr import LocalOCR,OCRError
from hover_ocr_geometry import parse_tsv,validate_lines,TSV_HEADER
from hover_windows_ocr import WindowsOCR,_READ_LAYOUT,_READ,_PROBE,_command
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_hover_windows_ocr import encoded


class LayoutTests(unittest.TestCase):
    def test_strict_line_bounds(self):
        self.assertEqual(validate_lines([{'text':'24 V','box':[1.2,2.1,8.5,9.6]}],20,20),[{'text':'24 V','box':[1,2,9,10]}])
        for box in ([False,0,1,1],[-1,0,1,1],[3,0,3,1],[0,0,21,1],[0,0,1,float('nan')],[0,0,1,True]):
            with self.subTest(box=box),self.assertRaises(OCRError):
                validate_lines([{'text':'A','box':box}],20,20)
        for value in ('', '\ncmd', 'x'*257):
            with self.assertRaises(OCRError):validate_lines([{'text':value,'box':[1,2,3,4]}],20,20)
        with self.assertRaises(OCRError):validate_lines([{'text':'X','box':[1,2,3,4]}]*65,20,20)

    def test_tsv_grouping_and_bad_rows(self):
        row=lambda word,x,text:f'5\t1\t1\t1\t1\t{word}\t{x}\t10\t20\t10\t95\t{text}'
        source=TSV_HEADER+'\n'+row(1,5,'24')+'\n'+row(2,30,'V')
        text,lines=parse_tsv(source,80,60)
        self.assertEqual(text,'24 V');self.assertEqual(lines,[{'text':'24 V','box':[5,10,50,20]}])
        for bad in ('invalid', TSV_HEADER+'\n'+row(1,90,'V'),source+'\n'+row(1,31,'X'),source+'\nrandom'):
            with self.assertRaises(OCRError):parse_tsv(bad,80,60)

    def test_windows_layout_fixed_worker_and_validation(self):
        fixture={'text':'Voltage 24 V','lines':[{'text':'Voltage 24 V','box':[12.1,8.0,101.9,25.3]}]}
        runner=Mock(side_effect=[b'READY',b'OK:'+base64.b64encode(json.dumps(fixture).encode())])
        worker=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=runner)
        self.assertTrue(worker.probe());self.assertTrue(worker.layout_supported)
        self.assertEqual(worker.read_layout(encoded(),lambda:True),('Voltage 24 V',640,360,[{'text':'Voltage 24 V','box':[12,8,102,26]}]))
        self.assertEqual(runner.call_args.args[1],_READ_LAYOUT)
        self.assertIn('TextAngle',_READ_LAYOUT);self.assertIn('BoundingRect',_READ_LAYOUT)
        self.assertNotEqual(_READ,_READ_LAYOUT)
        self.assertEqual(base64.b64decode(_command(Path('/synthetic/powershell.exe'),_READ_LAYOUT)[-1]).decode('utf-16le'),_READ_LAYOUT)
        for lines in ([{'text':'wrong','box':[0,0,999,30]}], [{'text':'wrong','box':[0,1,1,1]}]):
            fixture['lines']=lines;worker.runner=Mock(return_value=b'OK:'+base64.b64encode(json.dumps(fixture).encode()))
            with self.assertRaises(OCRError):worker.read_layout(encoded(),lambda:True)
        # Candidate rotated/unavailable layout is text only, no guessed position.
        fixture['lines']=[];worker.runner=Mock(return_value=b'OK:'+base64.b64encode(json.dumps(fixture).encode()))
        self.assertEqual(worker.read_layout(encoded(),lambda:True)[-1],[])

    def test_layout_denied_or_cancelled_no_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            app=LocalFirst(Path(d));engine=Mock(layout_supported=False);app.ocr=engine
            self.assertFalse(app.read_screen('fixture',True,'a'*32,True)['ok'])
            engine.read.assert_not_called();engine.read_layout.assert_not_called()
            engine.layout_supported=True;app.cancel_read_screen('b'*32)
            self.assertFalse(app.read_screen('fixture',True,'b'*32,True)['ok'])
            engine.read_layout.assert_not_called()
            self.assertFalse(app.read_screen('fixture',False,'c'*32,True)['ok'])
            engine.read_layout.assert_not_called()

    def test_native_layout_candidate_authenticated_entry_and_cancel(self):
        calls=[]
        fixture={'text':'Voltage 24 V','lines':[{'text':'Voltage 24 V','box':[1,2,200,40]}]}
        def runner(exe,script,data,active):
            calls.append(script)
            if script==_PROBE:return b'READY'
            self.assertEqual(script,_READ_LAYOUT)
            self.assertTrue(active())
            return b'OK:'+base64.b64encode(json.dumps(fixture).encode())
        engine=WindowsOCR(_exe=Path('/synthetic/powershell.exe'),_runner=runner);self.assertTrue(engine.probe())
        with tempfile.TemporaryDirectory() as d:
            app=LocalFirst(Path(d));app.ocr=engine
            server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                def post(request_id):
                    body={'frame':encoded(),'allow_local':True,'request_id':request_id,'include_layout':True}
                    req=Request(server.origin+'/api/read-screen',data=json.dumps(body).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
                    with build_opener(ProxyHandler({})).open(req,timeout=5) as response:return response.status,json.load(response)
                self.assertTrue(app.status()['ocr_layout_available'])
                code,result=post('d'*32);self.assertEqual(code,200);self.assertTrue(result['ok'])
                self.assertEqual(result['ocr_layout']['engine'],'windows_media_ocr')
                self.assertEqual(result['ocr_layout']['lines'],fixture['lines'])
                app.cancel_read_screen('e'*32);self.assertFalse(post('e'*32)[1]['ok'])
                app.stop();self.assertFalse(post('f'*32)[1]['ok'])
                self.assertEqual(calls,[_PROBE,_READ_LAYOUT])
            finally:server.shutdown();server.server_close();thread.join()

    def test_real_tesseract_generated_two_lines_authenticated_http(self):
        exe=Path('/usr/bin/tesseract')
        if not exe.is_file():self.skipTest('Existing local Linux Tesseract unavailable; no native Windows claim')
        try:from PIL import Image,ImageDraw,ImageFont
        except ImportError:self.skipTest('Existing Pillow unavailable')
        font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
        if not font.is_file():self.skipTest('Existing synthetic font unavailable')
        image=Image.new('RGB',(640,360),'white');draw=ImageDraw.Draw(image)
        f=ImageFont.truetype(str(font),36)
        draw.text((55,50),'Voltage 24 V',font=f,fill='black');draw.text((55,140),'Current 2 A',font=f,fill='black')
        draw.text((330,250),'OUTSIDE 999 W',font=f,fill='black')
        # Only authorized crop; world coordinates offset x=40,y=40.
        crop=image.crop((40,40,300,220));b=io.BytesIO();crop.save(b,'JPEG',quality=85)
        frame=base64.b64encode(b.getvalue()).decode()
        with tempfile.TemporaryDirectory() as d:
            app=LocalFirst(Path(d));app.ocr=LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest())
            server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                def post(consent=True,token=True,**extras):
                    headers={'Origin':server.origin,'Content-Type':'application/json'}
                    if token:headers['X-LocalFirst-Token']=server.token
                    data={'frame':frame,'allow_local':consent,'request_id':'9'*32,'include_layout':True};data.update(extras)
                    req=Request(server.origin+'/api/read-screen',data=json.dumps(data).encode(),headers=headers)
                    with build_opener(ProxyHandler({})).open(req,timeout=8) as r:
                        return r.status,json.load(r)
                with self.assertRaises(HTTPError):post(token=False)
                self.assertFalse(post(consent=False)[1]['ok'])
                self.assertFalse(post(include_layout='true')[1]['ok'])
                code,result=post();self.assertEqual(code,200);self.assertTrue(result['ok'],result)
                layout=result['ocr_layout'];self.assertEqual(layout['request_id'],'9'*32)
                self.assertEqual(layout['frame_sha256'],hashlib.sha256(frame.encode('ascii')).hexdigest())
                self.assertEqual((layout['width'],layout['height']),(260,180));self.assertEqual(layout['engine'],'local_tesseract')
                lines=layout['lines'];self.assertEqual([''.join(v['text'].split()) for v in lines],['Voltage24V','Current2A'])
                self.assertLess(lines[0]['box'][3],lines[1]['box'][1]);self.assertNotIn('999',result['text'])
                for v in lines:self.assertTrue(0<=v['box'][0]<v['box'][2]<=260 and 0<=v['box'][1]<v['box'][3]<=180)
                # Deterministic actual OCR evidence. No user image or identity.
                print(json.dumps({'actual_ocr_http':code,'image':[260,180],'crop_offset':[40,40],
                    'lines':lines,'outside_absent':True,'frame_sha256':layout['frame_sha256'],
                    'latency_ms':result['latency_ms'],'native_windows':False}))
                app.stop();self.assertFalse(post()[1]['ok'])
            finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
