"""Real headless browser pixels + existing local OCR, entirely generated stream.
No actual desktop capture, microphone, provider or model. No downloads. Optional
explicit command: python -B browser_region_ocr_check.py --chromium /usr/bin/chromium
"""
import argparse,base64,hashlib,io,json,tempfile,threading
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright,expect
from hover_local_ocr import LocalOCR
from localfirst_core import LocalFirst
from localfirst_server import LocalServer

class NoModels:
    def status(self):return {'local_available':False,'vision_available':False,'gateway_configured':False}
    def complete(self,*args,**kwargs):raise AssertionError('No model permitted')
    def complete_local_stream(self,*args,**kwargs):raise AssertionError('No model permitted')
    def vision(self,*args,**kwargs):raise AssertionError('No model permitted')

class CropProof(LocalFirst):
    def __init__(self,root,engine):super().__init__(root,models=NoModels());self.ocr=engine;self.proofs=[]
    def read_screen(self,frame,allow_local,request_id,include_layout=False):
        with Image.open(io.BytesIO(base64.b64decode(frame,validate=True))) as image:
            rgb=image.convert('RGB');width,height=rgb.size
            red=sum(1 for r,g,b in rgb.getdata() if r>150 and g<80 and b<80)
        result=super().read_screen(frame,allow_local,request_id,include_layout)
        normalized=' '.join(result.get('text','').upper().split())
        self.proofs.append({'width':width,'height':height,'outside_red_pixels':red,'ocr_ok':result.get('ok') is True,'inside_voltage':'VOLTAGE 24 V' in normalized,'inside_current':'CURRENT 2 A' in normalized,'outside_text':'OUTSIDE' in normalized or '999' in normalized,'latency_ms':result.get('latency_ms')})
        return result

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--chromium',type=Path,required=True);args=parser.parse_args()
    exe=Path('/usr/bin/tesseract');assert args.chromium.is_file() and exe.is_file(),'Existing Chromium/Tesseract required; nothing downloaded'
    with tempfile.TemporaryDirectory() as d:
        app=CropProof(Path(d),LocalOCR(exe,hashlib.sha256(exe.read_bytes()).hexdigest()));assert app.ocr.ready()
        server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=str(args.chromium),headless=True,args=['--disable-dev-shm-usage','--disable-background-networking','--no-first-run'])
                try:
                    page=browser.new_page(viewport={'width':1024,'height':640});requests=[];dialogs=[];errors=[]
                    page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(server.origin+'/') else route.abort())
                    page.on('request',lambda r:requests.append(r.url.split('?',1)[0]))
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    def confirm(dialog):
                        dialogs.append(dialog.message);assert 'highlighted rectangle' in dialog.message,dialog.message;dialog.accept()
                    page.on('dialog',confirm);page.goto(server.origin)
                    page.locator('#showLive').click();page.locator('#seyviDetailsButton').click();page.locator('#seyviScreen').click()
                    # A generated canvas capture stream has no native display. The
                    # window-type report is deliberately simulated for this test.
                    page.evaluate('''() => {navigator.mediaDevices.getDisplayMedia=async()=>{
                      const c=document.createElement('canvas');c.width=960;c.height=360;window.regionFixtureCanvas=c;
                      const x=c.getContext('2d');const paint=()=>{x.fillStyle='white';x.fillRect(0,0,960,360);x.fillStyle='black';x.font='bold 44px Arial';x.fillText('VOLTAGE 24 V',30,92);x.fillText('CURRENT 2 A',30,167);x.fillStyle='#ed252a';x.fillRect(500,0,460,360);x.fillStyle='white';x.font='bold 38px Arial';x.fillText('OUTSIDE 999 W',520,92);};paint();
                      const stream=c.captureStream(10);const track=stream.getVideoTracks()[0];const settings=track.getSettings.bind(track);track.getSettings=()=>({...settings(),displaySurface:'window'});window.regionFixtureTrack=track;paint();window.regionFixtureTimer=setInterval(()=>{x.fillRect(959,359,1,1);track.requestFrame?.();},100);return stream;};}''')
                    page.locator('#share').click();expect(page.locator('#selectOCRRegion')).to_be_enabled(timeout=10000);page.wait_for_function("document.querySelector('#preview').videoWidth===960")
                    # Force a visible letterbox to independently exercise contain
                    # mapping, without making any actual desktop screenshot.
                    page.locator('#preview').evaluate("v=>v.style.height='195px'")
                    def choose():
                        page.locator('#selectOCRRegion').click();page.locator('#preview').scroll_into_view_if_needed()
                        b=page.locator('#preview').bounding_box();assert b
                        scale=min(b['width']/960,b['height']/360);left=b['x']+(b['width']-960*scale)/2;top=b['y']+(b['height']-360*scale)/2
                        assert b['height']>360*scale+1,'Expected letterbox in generated browser test'
                        page.mouse.move(left+10*scale,top+20*scale);page.mouse.down();page.mouse.move(left+440*scale,top+225*scale,steps=8);page.mouse.up()
                        expect(page.locator('#ocrRegionRect')).to_be_visible();expect(page.locator('#readOCRRegion')).to_be_enabled(timeout=5000)
                    choose();assert len(app.proofs)==0
                    expect(page.locator('#readScreen')).to_be_disabled();page.locator('#readOCRRegion').click()
                    expect(page.locator('.message.assistant').last).to_contain_text('selected area',timeout=10000)
                    expect(page.locator('.message.assistant').last).to_contain_text('VOLTAGE 24 V');expect(page.locator('.message.assistant').last).to_contain_text('CURRENT 2 A');expect(page.locator('.message.assistant').last.get_by_role('button',name='Ask about this screen')).to_be_visible()
                    assert len(app.proofs)==1,app.proofs;proof=app.proofs[0]
                    assert 420<=proof['width']<=435 and 195<=proof['height']<=210,proof
                    assert proof['outside_red_pixels']==0 and proof['ocr_ok'] and proof['inside_voltage'] and proof['inside_current'] and not proof['outside_text'],proof
                    # New region, then change its pixels before submitting. The
                    # explicit read must be refused before any second OCR POST.
                    page.evaluate("setDrawer('live')");choose();page.evaluate("""() => {const c=window.regionFixtureCanvas,x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,450,230);x.fillStyle='black';x.font='bold 44px Arial';x.fillText('CHANGED 99 V',30,92);window.regionFixtureTrack.requestFrame?.();}""");page.wait_for_timeout(350)
                    page.locator('#readOCRRegion').click();expect(page.locator('#ocrRegionStatus')).to_contain_text('changed before read',timeout=5000)
                    assert len(app.proofs)==1;assert sum(u.endswith('/api/read-screen') for u in requests)==1
                    assert not any(u.endswith(('/api/chat-stream','/api/chat','/api/vision')) for u in requests),requests
                    page.locator('#stopShare').click();expect(page.locator('#ocrRegionLayer')).to_be_hidden();expect(page.locator('#readOCRRegion')).to_be_disabled()
                    assert page.evaluate("window.regionFixtureTrack.readyState==='ended'");assert not errors,errors
                    print(json.dumps({'synthetic_generated_stream_only':True,'actual_chromium_canvas_crop_and_local_ocr':proof,'letterbox':True,'stale_crop_refused_before_second_post':True,'historical_question_button':True,'stop_cleared_crop_and_track':True,'ocr_requests':1,'model_requests':0,'region_confirmations':len(dialogs),'page_errors':0},indent=2))
                finally:browser.close()
        finally:server.shutdown();server.server_close();thread.join(3)
if __name__=='__main__':main()
