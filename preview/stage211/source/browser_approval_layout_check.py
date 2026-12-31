"""Optional real Chromium regression: approval actions stay in view.

Use an existing browser and installed Playwright, with synthetic isolated data.
No application launches or note writes are authorized; only Deny is clicked.
Run CHROMIUM_EXECUTABLE=/path/to/browser python -B browser_approval_layout_check.py.
"""
import json
import os
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer


def measure(page):
    return page.evaluate("""() => {
      const card = document.querySelector('#pending');
      const payload = card.querySelector('p');
      const composer = document.querySelector('#composer').getBoundingClientRect();
      const stage = document.querySelector('.stage').getBoundingClientRect();
      const cr = card.getBoundingClientRect();
      const buttons = [...card.querySelectorAll('.buttons button')].map(b => {
        const r = b.getBoundingClientRect();
        const hit = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);
        return {text:b.textContent, x:r.x, y:r.y, bottom:r.bottom,
          width:r.width, height:r.height, withinCard:r.y>=cr.y-1 && r.bottom<=cr.bottom+1,
          withinStage:r.y>=stage.y-1 && r.bottom<=stage.bottom+1,
          withinViewport:r.x>=0 && r.right<=innerWidth && r.y>=0 && r.bottom<=innerHeight,
          beforeComposer:r.bottom<=composer.y+1, hitTest:hit===b || b.contains(hit)};
      });
      return {viewport:[innerWidth,innerHeight], cardHeight:cr.height,
        cardScroll:[card.scrollTop,card.scrollHeight,card.clientHeight],
        payloadScroll:[payload.scrollTop,payload.scrollHeight,payload.clientHeight], buttons};
    }""")


def main():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "demo" / "notes").mkdir(parents=True)
        def unexpected_launch(*args, **kwargs):
            raise AssertionError("No target action may execute in this test")
        models = LoopbackModels(local_model="", vision_model="", key="", offline_confirmed=False)
        assistant = LocalFirst(root, models=models, launcher=unexpected_launch)
        with LocalServer(0, assistant) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(
                        executable_path=os.environ.get("CHROMIUM_EXECUTABLE") or None,
                        headless=True, args=["--disable-dev-shm-usage"]
                    )
                    results = []
                    cases = [
                        (1024,640,False,"/open calculator",False),
                        (1024,640,False,"/note Layout regression | " + "Test line and no actual note write.\n"*30,True),
                        (390,844,True,"/open calculator",False),
                        (800,480,False,"/note Small viewport | " + "Long synthetic payload.\n"*30,True),
                    ]
                    for width,height,collapse,prompt,long_payload in cases:
                        page=browser.new_page(viewport={"width":width,"height":height},device_scale_factor=1)
                        errors=[]
                        page.on("pageerror",lambda e: errors.append(str(e)))
                        page.goto(server.origin)
                        expect(page.locator("#status")).not_to_have_text("Starting…")
                        if collapse:
                            page.locator("#toggleSidebar").click()
                        page.locator("#prompt").fill(prompt)
                        page.locator("#send").click()
                        expect(page.locator("#pending")).to_be_visible()
                        # Do not use locator.scroll_into_view_if_needed; it would
                        # conceal the original overflow regression.
                        page.wait_for_timeout(150)
                        result=measure(page)
                        assert len(result["buttons"])==2,result
                        for button in result["buttons"]:
                            assert all(button[key] for key in ("withinCard","withinStage","withinViewport","beforeComposer","hitTest")),result
                        assert result["cardScroll"][0]==0,result
                        if long_payload:
                            assert result["payloadScroll"][1]>result["payloadScroll"][2],result
                            page.locator("#pending p").evaluate("(e)=>{e.scrollTop=e.scrollHeight}")
                            scrolled=measure(page)
                            assert scrolled["payloadScroll"][0]>0,scrolled
                            assert all(b["hitTest"] and b["withinCard"] and b["beforeComposer"] for b in scrolled["buttons"]),scrolled
                        page.locator("#pending").get_by_role("button",name="Deny").click()
                        expect(page.locator("#pending")).to_be_hidden()
                        expect(page.locator(".message.assistant").last).to_contain_text("Nothing changed")
                        assert not errors,errors
                        result["denied"]=True
                        result["page_errors"]=errors
                        results.append(result)
                        page.close()
                    browser.close()
                    assert not list((root/"demo"/"notes").iterdir())
                    print(json.dumps({"cases":results,"no_note_writes":True},indent=2))
            finally:
                server.shutdown()
                worker.join(2)


if __name__=="__main__":
    main()
