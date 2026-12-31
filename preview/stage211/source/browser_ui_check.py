"""Optional browser integration suite, using Playwright and Chromium.
All browser input is synthetic; no real microphone, display, or remote model.
Run: python -B browser_ui_check.py
"""
import json
import os
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_models import Reply

class SyntheticVision:
    def __init__(self):self.release_reply=threading.Event()
    def status(self):
        return {"vision_available":True,"local_available":True,"gateway_configured":False}
    def complete_local_stream(self,prompt,*,on_delta,should_continue,**kwargs):
        assert prompt=="synthetic streaming fixture"
        on_delta("Partial ")
        if not self.release_reply.wait(5):raise RuntimeError("Synthetic fixture timeout")
        if not should_continue():raise RuntimeError("Synthetic fixture stopped")
        on_delta("answer")
        return Reply("Partial answer","local Ollama synthetic",1,"synthetic")
    def vision(self,frame,prompt):
        assert "Target: test square" in prompt
        return Reply('{"label":"fixture square","box":[100,200,600,800]}',"local vision fixture",1,"synthetic")
from setup_demo import ensure_demo

def main():
    with tempfile.TemporaryDirectory() as temp:
        workspace=Path(temp)
        (workspace/"demo"/"notes").mkdir(parents=True)
        (workspace/"demo"/"demo.md").write_text("GridGuard synthetic browser fixture",encoding="utf-8")
        models=SyntheticVision();server=LocalServer(0,LocalFirst(workspace,models=models))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        report={}
        try:
            with sync_playwright() as pw:
                chrome=os.environ.get("CHROMIUM_EXECUTABLE")
                browser=pw.chromium.launch(executable_path=chrome or None,headless=True,args=["--disable-dev-shm-usage"])
                page=browser.new_page(viewport={"width":1440,"height":900})
                errors=[];requests=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:requests.append(r.url))
                page.goto(server.origin)
                expect(page.locator("#status")).not_to_have_text("Starting…")
                expect(page.locator("#drawer")).to_be_hidden()
                expect(page.locator("#toggleSidebar")).to_have_attribute("aria-expanded","true")
                page.locator("#toggleSidebar").click()
                expect(page.locator("#toggleSidebar")).to_have_attribute("aria-expanded","false")
                page.reload()
                expect(page.locator("#toggleSidebar")).to_have_attribute("aria-expanded","false")
                page.locator("#toggleSidebar").click()
                expect(page.locator("#toggleSidebar")).to_have_attribute("aria-expanded","true")
                report["sidebar_expand_collapse_persists"]=True
                expect(page.locator("#project")).to_be_visible()
                page.locator("#showProjects").click()
                expect(page.locator("#projectsPanel")).to_be_hidden()
                page.locator("#showProjects").click()
                expect(page.locator("#project")).to_be_visible()
                page.locator("#showLive").click()
                expect(page.locator("#seyviWidget")).to_be_visible()
                expect(page.locator("#drawer")).to_be_hidden()
                page.locator("#seyviDetailsButton").click()
                page.locator("#seyviScreen").click()
                expect(page.locator("#liveStatus")).to_have_text("Off")
                expect(page.locator("#captureBadge")).to_be_hidden()
                assert page.evaluate("document.querySelector('#preview').srcObject===null")
                report["opening_live_does_not_capture"]=True
                page.locator("#demoStream").click()
                expect(page.locator("#liveStatus")).to_have_text("Synthetic live demo")
                expect(page.locator("#preview")).to_be_visible()
                page.wait_for_function("document.querySelector('#preview').videoWidth>0")
                track_state=page.evaluate("document.querySelector('#preview').srcObject.getVideoTracks()[0].readyState")
                assert track_state=="live"
                page.locator("#closeDrawer").click()
                expect(page.locator("#drawer")).to_be_hidden()
                expect(page.locator("#captureBadge")).to_be_visible()
                expect(page.locator("#quickStopShare")).to_be_visible()
                page.evaluate("window.testTrack=document.querySelector('#preview').srcObject.getVideoTracks()[0]")
                page.locator("#seyviStop").click()
                expect(page.locator("#captureBadge")).to_be_hidden()
                assert page.evaluate("window.testTrack.readyState==='ended'")
                report["synthetic_live_and_stop_while_collapsed"]=True
                # Simulate an OS screen-picker promise that resolves after Stop.
                # The generated stream is a blank in-memory canvas, never a real capture.
                page.evaluate("""navigator.mediaDevices.getDisplayMedia=()=>new Promise(resolve=>{
                    window.finishPicker=()=>{const c=document.createElement('canvas');c.width=64;c.height=64;
                    window.pickerStream=c.captureStream(1);resolve(window.pickerStream)};
                })""")
                page.locator("#seyviDetailsButton").click()
                page.locator("#seyviScreen").click()
                page.locator("#share").click()
                expect(page.locator("#captureBadge")).to_have_text("Picking")
                page.locator("#quickStopShare").click()
                page.evaluate("window.finishPicker()")
                page.wait_for_function("window.pickerStream.getTracks().every(t=>t.readyState==='ended')")
                expect(page.locator("#liveStatus")).to_have_text("Off")
                assert page.evaluate("document.querySelector('#preview').srcObject===null")
                report["late_picker_stream_safely_stopped"]=True
                page.locator("#closeDrawer").click()
                page.locator("#toggleAgents").click()
                page.locator("#moreAgents").click()
                page.get_by_role("button",name="Offline tools",exact=True).click()
                page.locator("#prompt").fill("/calc 19*23")
                page.locator("#send").click()
                expect(page.locator(".message.assistant").last).to_contain_text("437")
                expect(page.locator("#taskMode")).to_have_count(0)
                page.locator("#toggleTools").click()
                expect(page.locator("#toolsMenu")).to_be_visible()
                page.locator("#toolsMenu").get_by_role("button",name="Open calculator").click()
                expect(page.locator("#prompt")).to_have_value("/open calculator")
                page.locator("#send").click()
                expect(page.locator("#pending")).to_be_visible()
                page.locator("#pending").get_by_role("button",name="Deny").click()
                expect(page.locator(".message.assistant").last).to_contain_text("Nothing changed")
                report["calculator_and_explicit_task_denial"]=True
                expect(page.locator("#newChat")).to_be_enabled()
                page.locator("#newChat").click()
                expect(page.locator(".welcome")).to_be_visible()
                expect(page.locator(".message")).to_have_count(0)
                page.locator("#mode").evaluate("(el) => {el.value='gateway';el.dispatchEvent(new Event('change'));}")
                page.locator("#prompt").fill("Synthetic message")
                count=len([u for u in requests if u.endswith("/api/chat")])
                page.locator("#send").click()
                expect(page.locator(".message.error")).to_contain_text("Confirm this message")
                assert len([u for u in requests if u.endswith("/api/chat")])==count
                report["new_chat_and_gateway_consent"]=True
                page.locator("#toggleAgents").click()
                page.locator("#moreAgents").click()
                page.get_by_role("button",name="Local model chat",exact=True).click()
                page.locator("#prompt").fill("synthetic streaming fixture")
                page.locator("#send").click()
                try:
                    expect(page.locator("#chatActivity")).to_have_text("Receiving reply")
                    expect(page.locator(".message.assistant").last).to_have_text("Partial ")
                    expect(page.locator("#cancelReply")).to_be_visible()
                finally:models.release_reply.set()
                expect(page.locator(".message.assistant").last).to_contain_text("Partial answer")
                expect(page.locator("#chatActivity")).to_be_hidden()
                expect(page.locator("#cancelReply")).to_be_hidden()
                report["local_stream_before_final"]=True
                page.locator("#stopAll").click()
                expect(page.locator("#status")).to_have_text("Stopped")
                expect(page.locator("#send")).to_be_disabled()
                page.locator("#resume").click()
                expect(page.locator("#send")).to_be_enabled()
                report["stop_and_resume"]=True
                # Explicit local-only Show target using a stable synthetic test frame.
                page.reload()
                expect(page.locator("#status")).not_to_have_text("Starting…")
                page.evaluate("""navigator.mediaDevices.getDisplayMedia=async()=>{
                    const c=document.createElement('canvas');c.width=640;c.height=360;
                    const x=c.getContext('2d');x.fillStyle='#123456';x.fillRect(0,0,640,360);
                    x.fillStyle='#61aafa';x.fillRect(64,72,320,216);
                    window.showFixtureCanvas=c;window.showFixtureStream=c.captureStream(8);
                    const track=window.showFixtureStream.getVideoTracks()[0];track.getSettings=()=>({displaySurface:"window"});
                    return window.showFixtureStream;
                }""")
                page.locator("#showLive").click()
                page.locator("#seyviDetailsButton").click()
                page.locator("#seyviScreen").click()
                page.locator("#share").click()
                page.wait_for_function("document.querySelector('#preview').videoWidth===640")
                page.locator("#showTarget").click()
                page.locator("#prompt").fill("/show test square")
                page.locator("#send").click()
                expect(page.locator("#annotationLayer")).to_be_visible()
                expect(page.locator("#annotationBox")).to_have_attribute("x","64")
                expect(page.locator("#annotationBox")).to_have_attribute("width","320")
                assert page.evaluate("getComputedStyle(document.querySelector('#annotationLayer')).pointerEvents==='none'")
                page.evaluate("const x=window.showFixtureCanvas.getContext('2d');x.fillStyle='#ff0000';x.fillRect(0,0,640,360)")
                expect(page.locator("#annotationLayer")).to_be_hidden(timeout=3000)
                page.locator("#stopShare").click()
                report["annotation_fixture_renders_and_clears_on_frame_change"]=True
                # Welcome image and default layout on a clean page.
                page.reload()
                if os.environ.get("UI_SCREENSHOT"):
                    page.screenshot(path=os.environ["UI_SCREENSHOT"])
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.locator("#showLive").click()
                page.locator("#seyviDetailsButton").click()
                page.locator("#seyviScreen").click()
                expect(page.locator("#share")).to_be_visible()
                page.locator("#closeDrawer").click()
                expect(page.locator("#prompt")).to_be_visible()
                report["mobile_layout"]=True
                assert all(u.startswith(server.origin) for u in requests),requests
                assert not errors,errors
                # PCM unit-level test through the real document, without microphone access.
                page.evaluate("resetSeyviMeter();sampleSeyviMeter(new Float32Array([0,0]),100);sampleSeyviMeter(new Float32Array([.5,-.5]),200)")
                expect(page.locator("#seyviBar4")).to_have_attribute("data-level","5")
                page.evaluate("resetSeyviMeter()")
                expect(page.locator("#seyviBar4")).to_have_attribute("data-level","0")
                report["voice_meter_from_synthetic_pcm"]=True
                report["no_external_browser_requests"]=True
                report["no_js_errors"]=True
                browser.close()
        finally:
            server.shutdown();server.server_close();thread.join(2)
        print(json.dumps(report,indent=2))
if __name__=="__main__":main()
