"""Existing Node synthetic DOM actual app crop contract + real generated pixels/OCR.
Not a browser rendering test. No real capture, model/provider, download or install.
Run explicitly from source: python -B verify_region_generated_pixels.py
"""
import base64,hashlib,io,json,subprocess,tempfile,threading
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from PIL import Image,ImageDraw,ImageFont
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from hover_local_ocr import LocalOCR

class NoModels:
    def status(self):return {'local_available':False,'vision_available':False,'gateway_configured':False}
    def complete(self,*a,**k):raise AssertionError('No model permitted')
    def complete_local_stream(self,*a,**k):raise AssertionError('No model permitted')
    def vision(self,*a,**k):raise AssertionError('No model permitted')

def main():
    p=subprocess.run(['node','ui_state_check.js'],capture_output=True,text=True,encoding='utf-8',timeout=120,check=True)
    ui=json.loads(p.stdout);assert all(x=='pass' for x in ui.values())
    records=[]
    for line in p.stderr.splitlines():
        try:value=json.loads(line)
        except ValueError:continue
        if value.get('fixture') in {'generated-region-pixel-contract','generated-exact-region-pixel-contract'}:records.append(value)
    assert len(records)==2,records
    records={r['fixture']:r for r in records}
    assert set(records)=={'generated-region-pixel-contract','generated-exact-region-pixel-contract'}
    assert records['generated-region-pixel-contract']['drawImage']==[40,40,200,130,0,0,200,130]
    assert records['generated-exact-region-pixel-contract']['drawImage']==[41,42,200,130,0,0,200,130]
    for r in records.values():
        assert r['sourceWidth']==640 and r['sourceHeight']==360
    evidence=[verify_contract(r,len(ui)) for r in records.values()]
    print(json.dumps({'proofs':evidence,'no_actual_desktop_or_model':True},indent=2))
def verify_contract(r,ui_count):
    sx,sy,sw,sh,dx,dy,dw,dh=r['drawImage']
    exe=Path('/usr/bin/tesseract');font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf');assert exe.is_file() and font.is_file(),'Existing OCR/font required; no download'
    full=Image.new('RGB',(r['sourceWidth'],r['sourceHeight']),'white');draw=ImageDraw.Draw(full);draw.rectangle((300,0,639,359),fill=(230,25,30));f=ImageFont.truetype(str(font),30)
    draw.text((55,55),'24 V',font=f,fill='black');draw.text((55,108),'2 A',font=f,fill='black');draw.text((320,55),'OUTSIDE 999 W',font=f,fill='white')
    # Actual app provided these camera-canvas source/dest pixel arguments.
    # Pillow is the synthetic renderer adapter in this offline proof.
    crop=full.crop((sx,sy,sx+sw,sy+sh)).resize((dw,dh));b=io.BytesIO();crop.save(b,'JPEG',quality=65);raw=b.getvalue()
    with Image.open(io.BytesIO(raw)) as encoded:
        outside_red=sum(1 for red,green,blue in encoded.convert('RGB').getdata() if red>150 and green<80 and blue<80)
    assert outside_red==0
    with tempfile.TemporaryDirectory() as d:
        app=LocalFirst(Path(d),models=NoModels());app.ocr=LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest());assert app.ocr.ready()
        server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            payload={'frame':base64.b64encode(raw).decode(),'allow_local':True,'request_id':'a'*32}
            req=Request(server.origin+'/api/read-screen',data=json.dumps(payload).encode(),headers={'Origin':server.origin,'X-LocalFirst-Token':server.token,'Content-Type':'application/json'})
            with build_opener(ProxyHandler({})).open(req,timeout=8) as response:code=response.status;result=json.load(response)
            normalized=' '.join(result.get('text','').upper().split());assert code==200 and result.get('ok') is True,result
            assert ''.join(normalized.split())=='24V2A' and 'OUTSIDE' not in normalized and '999' not in normalized,result
            return {'synthetic_dom_ui_checks':ui_count,'actual_app_drawImage_contract':r,'synthetic_pixel_renderer':'Pillow crop and encode, not real browser canvas','crop_jpeg_sha256':hashlib.sha256(raw).hexdigest(),'outside_red_pixels':outside_red,'actual_authenticated_ocr_http':code,'ocr_ok':True,'inside_24V':True,'inside_2A':True,'outside_text_absent':True,'latency_ms':result.get('latency_ms'),'no_actual_desktop_or_model':True}
        finally:server.shutdown();server.server_close();thread.join(3)
if __name__=='__main__':main()
