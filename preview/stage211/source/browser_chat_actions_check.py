"""Optional actual Chromium UI regression with synthetic model and clipboard.
Uses only existing installed browser/Playwright, temporary profile/workspace.
No host clipboard, capture, microphone, remote model, account or desktop action.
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

RAW="## Sample\n```python\n  print('தமிழ்')\n\n```"
PARTIAL="Partial fixture\n```python\n  unfinished"
class Fixture:
    def __init__(self):self.calls=[]
    def status(self):
        return {"local_available":True,"local_configured":True,"local_model":"fixture","local_destination":"http://127.0.0.1:11435","gateway_configured":False}
    def complete_local_stream(self,prompt,*,on_delta,should_continue,**kwargs):
        self.calls.append(prompt)
        raw=PARTIAL if prompt=="partial fixture" else RAW
        on_delta(raw[:8]);on_delta(raw[8:])
        return Reply(raw,"local Ollama synthetic",1,"fixture",incomplete=prompt=="partial fixture",finish_reason="length" if prompt=="partial fixture" else None)
    def complete(self,*args,**kwargs):raise AssertionError("No unstreamed inference allowed")

def main():
    with tempfile.TemporaryDirectory() as tmp:
        workspace=Path(tmp);(workspace/"demo").mkdir()
        fixture=Fixture();server=LocalServer(0,LocalFirst(workspace,models=fixture))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_EXECUTABLE","/usr/bin/chromium"),headless=True,args=["--disable-dev-shm-usage","--no-sandbox"])
                result={}
                try:
                    for width,height in [(1024,640),(390,844)]:
                        page=browser.new_page(viewport={"width":width,"height":height})
                        page.add_init_script("""window.fixtureClipboard=[];window.fixtureDenied=false;
                           Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{
                           if(window.fixtureDenied)throw Error('denied');window.fixtureClipboard.push(value)}}});""")
                        page.goto(server.origin)
                        expect(page.locator("#status")).to_contain_text("Ready")
                        page.locator("#mode").select_option("local")
                        page.locator("#prompt").fill("ordinary fixture");page.locator("#send").click()
                        user=page.locator(".message.user").last
                        final=page.locator(".message.assistant").last
                        expect(final.get_by_role("button",name="Copy reply as source text")).to_be_visible()
                        assert page.evaluate("fixtureClipboard.length")==0
                        final.get_by_role("button",name="Copy code block").click()
                        assert page.evaluate("fixtureClipboard.at(-1)")=="  print('தமிழ்')\n"
                        final.get_by_role("button",name="Copy reply as source text").click()
                        assert page.evaluate("fixtureClipboard.at(-1)")==RAW
                        page.evaluate("fixtureDenied=true")
                        final.get_by_role("button",name="Copy reply as source text").click()
                        expect(final.locator("[role=status]")).to_contain_text("Copy unavailable")
                        page.evaluate("fixtureDenied=false")
                        calls=len(fixture.calls)
                        page.locator("#prompt").fill("untouched draft");user.get_by_role("button",name="Edit previous prompt in composer").click()
                        expect(page.locator("#prompt")).to_have_value("untouched draft")
                        page.locator("#prompt").fill("");user.get_by_role("button",name="Edit previous prompt in composer").click()
                        expect(page.locator("#prompt")).to_have_value("ordinary fixture");assert len(fixture.calls)==calls
                        page.locator("#prompt").fill("partial fixture");page.locator("#send").click()
                        partial=page.locator(".message.incomplete").last
                        expect(partial.get_by_role("button",name="Copy incomplete reply with warning")).to_be_visible()
                        partial.get_by_role("button",name="Copy incomplete reply with warning").click()
                        assert page.evaluate("fixtureClipboard.at(-1)")=="[Incomplete reply — length; not a completed answer]\n"+PARTIAL
                        assert partial.get_by_role("button",name="Copy code block").count()==0
                        button=partial.get_by_role("button",name="Copy incomplete reply with warning")
                        box=button.bounding_box();assert box and box["width"]>0 and 0<=box["x"]<width and box["x"]+box["width"]<=width+1
                        result[f"{width}x{height}"]={"copy_exact":True,"partial_label":True,"clipboard_failure":True,"draft_protection":True,"no_auto_send":True,"button_geometry":box}
                        page.close()
                finally:browser.close()
                print(json.dumps(result,indent=2))
        finally:server.shutdown();server.server_close();thread.join(2)
if __name__=="__main__":main()
