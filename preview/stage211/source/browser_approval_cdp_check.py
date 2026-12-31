"""Real headless Chromium approval accessibility test, Python standard library only.

Run with an installed browser (no download, no user browser/profile), from a
separate approved Hover test copy:
    python -B browser_approval_cdp_check.py --browser "C:/.../chrome.exe"
Optionally --screenshots PATH saves only synthetic application renders.
The local server/model/workspace are isolated; only Deny is clicked.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer

MEASURE = """(() => {
  const card=document.querySelector('#pending'), payload=card.querySelector('p');
  const composer=document.querySelector('#composer').getBoundingClientRect();
  const stage=document.querySelector('.stage').getBoundingClientRect();
  const cr=card.getBoundingClientRect();
  const buttons=[...card.querySelectorAll('.buttons button')].map(b=>{
    const r=b.getBoundingClientRect(), hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
    return {text:b.textContent,x:r.x,y:r.y,bottom:r.bottom,width:r.width,height:r.height,
      withinCard:r.y>=cr.y-1 && r.bottom<=cr.bottom+1,
      withinStage:r.y>=stage.y-1 && r.bottom<=stage.bottom+1,
      withinViewport:r.x>=0 && r.right<=innerWidth && r.y>=0 && r.bottom<=innerHeight,
      beforeComposer:r.bottom<=composer.y+1,hitTest:hit===b || b.contains(hit)};
  });
  return {viewport:[innerWidth,innerHeight],cardHeight:cr.height,
    cardScroll:[card.scrollTop,card.scrollHeight,card.clientHeight],
    payloadScroll:[payload.scrollTop,payload.scrollHeight,payload.clientHeight],buttons};
})()"""


class CDP:
    """Small localhost-only RFC6455 client; Chromium CDP uses JSON text."""
    def __init__(self, endpoint, port):
        url=urlsplit(endpoint)
        if url.scheme!="ws" or url.hostname!="127.0.0.1" or url.port!=port:
            raise ValueError("Refusing non-local DevTools endpoint")
        self.s=socket.create_connection(("127.0.0.1",port),timeout=10)
        self.f=self.s.makefile("rb")
        key=base64.b64encode(secrets.token_bytes(16)).decode()
        path=url.path+("?" +url.query if url.query else "")
        request=(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                 "Connection: Upgrade\r\nUpgrade: websocket\r\n"
                 f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.s.sendall(request.encode("ascii"))
        status=self.f.readline(8192).decode("ascii")
        headers={}
        for _ in range(100):
            line=self.f.readline(8192)
            if line==b"\r\n": break
            if not line: raise RuntimeError("Incomplete upgrade")
            name,_,value=line.decode("ascii").partition(":")
            headers[name.lower()]=value.strip()
        else:
            raise RuntimeError("Too many upgrade headers")
        expected=base64.b64encode(hashlib.sha1(
            (key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if not status.startswith("HTTP/1.1 101 ") or headers.get("sec-websocket-accept")!=expected:
            raise RuntimeError("DevTools WebSocket upgrade rejected")
        self.next_id=0
        self.page_errors=[]
        self.s.settimeout(15)

    def send_frame(self,payload,opcode=1):
        length=len(payload)
        frame=bytes([0x80|opcode])
        if length<126: frame+=bytes([0x80|length])
        elif length<=65535: frame+=bytes([0x80|126])+struct.pack(">H",length)
        else: frame+=bytes([0x80|127])+struct.pack(">Q",length)
        mask=secrets.token_bytes(4)
        encoded=bytes(b^mask[i%4] for i,b in enumerate(payload))
        self.s.sendall(frame+mask+encoded)

    def read_exact(self,n):
        data=self.f.read(n)
        if len(data)!=n: raise EOFError("DevTools disconnected")
        return data

    def read_message(self):
        parts=[]
        length_total=0
        while True:
            first,second=self.read_exact(2)
            opcode=first&15
            length=second&127
            if length==126: length=struct.unpack(">H",self.read_exact(2))[0]
            elif length==127: length=struct.unpack(">Q",self.read_exact(8))[0]
            if length>32*1024*1024 or second&0x80:
                raise RuntimeError("Invalid DevTools response size/mask")
            payload=self.read_exact(length)
            if opcode==8: raise EOFError("DevTools closed")
            if opcode==9:
                self.send_frame(payload,10)
                continue
            if opcode==10: continue
            if opcode not in (0,1): raise RuntimeError("Unexpected DevTools opcode")
            parts.append(payload)
            length_total+=length
            if length_total>32*1024*1024: raise RuntimeError("DevTools message too large")
            if first&0x80: return json.loads(b"".join(parts).decode("utf-8"))

    def call(self,method,**params):
        self.next_id+=1
        ident=self.next_id
        self.send_frame(json.dumps({"id":ident,"method":method,"params":params}).encode())
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            msg=self.read_message()
            if msg.get("method")=="Runtime.exceptionThrown":
                self.page_errors.append(msg["params"]["exceptionDetails"].get("text","Page exception"))
            if msg.get("id")==ident:
                if "error" in msg: raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result",{})
        raise TimeoutError(method)

    def eval(self,expr):
        result=self.call("Runtime.evaluate",expression=expr,returnByValue=True,awaitPromise=True)
        if "exceptionDetails" in result: raise RuntimeError(result["exceptionDetails"])
        return result["result"].get("value")

    def wait(self,expr,seconds=10):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try:
                value=self.eval(expr)
                if value: return value
            except RuntimeError:
                # A transient document navigation can destroy the old context.
                pass
            time.sleep(.05)
        raise TimeoutError(expr)

    def click_at(self,x,y):
        self.call("Input.dispatchMouseEvent",type="mouseMoved",x=x,y=y)
        self.call("Input.dispatchMouseEvent",type="mousePressed",x=x,y=y,button="left",clickCount=1)
        self.call("Input.dispatchMouseEvent",type="mouseReleased",x=x,y=y,button="left",clickCount=1)

    def click(self,selector):
        expression="""(() => {const b=document.querySelector(SELECTOR); if(!b||b.disabled)return null;
          const r=b.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,hit=document.elementFromPoint(x,y);
          return hit && (hit===b||b.contains(hit)) ? [x,y] : null;})()""".replace("SELECTOR",json.dumps(selector))
        x,y=self.wait(expression)
        self.click_at(x,y)

    def close(self):
        try: self.f.close()
        finally: self.s.close()


def own_browser(browser,profile):
    args=[str(browser),"--headless=new","--remote-debugging-port=0",
          "--remote-debugging-address=127.0.0.1","--user-data-dir="+str(profile),
          "--disable-background-networking","--disable-component-update","--disable-sync",
          "--disable-default-apps","--disable-extensions","--no-first-run",
          "--no-default-browser-check","--disable-dev-shm-usage","--mute-audio","--no-proxy-server",
          "about:blank"]
    flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
    return subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)


def endpoint(process,profile):
    path=profile/"DevToolsActivePort"
    end=time.monotonic()+15
    while time.monotonic()<end:
        if process.poll() is not None: raise RuntimeError(f"Isolated browser exited: {process.returncode}")
        if path.is_file():
            try:
                port=int(path.read_text(encoding="utf-8").splitlines()[0])
                if not 1<=port<=65535: raise ValueError("Invalid debug port")
                opener=build_opener(ProxyHandler({}))
                with opener.open(f"http://127.0.0.1:{port}/json/list",timeout=2) as reply:
                    tabs=json.load(reply)
                page=next(t for t in tabs if t["type"]=="page" and t.get("url")=="about:blank")
                return page["webSocketDebuggerUrl"],port
            except (OSError,ValueError,StopIteration,IndexError):
                pass
        time.sleep(.1)
    raise TimeoutError("No ephemeral DevTools endpoint from isolated browser")


def run(browser,screenshots=None):
    with tempfile.TemporaryDirectory(prefix="hover-approval-cdp-") as temp:
        root=Path(temp)
        workspace=root/"workspace"
        (workspace/"demo"/"notes").mkdir(parents=True)
        profile=root/"profile"
        profile.mkdir()
        launches=[]
        def reject_launch(*args,**kwargs):
            launches.append(True)
            raise AssertionError("No application action authorized in this test")
        assistant=LocalFirst(workspace,models=LoopbackModels(
            local_model="",vision_model="",key="",offline_confirmed=False),launcher=reject_launch)
        with LocalServer(0,assistant) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            process=None
            cdp=None
            results=[]
            try:
                process=own_browser(browser,profile)
                ws,port=endpoint(process,profile)
                cdp=CDP(ws,port)
                cdp.call("Runtime.enable")
                cdp.call("Page.enable")
                user_agent=cdp.eval("navigator.userAgent")
                cases=[
                    (1024,640,False,"/open calculator",False),
                    (1024,640,False,"/note Layout regression | "+"Test line and no actual note write.\n"*30,True),
                    (390,844,True,"/open calculator",False),
                    (800,480,False,"/note Small viewport | "+"Long synthetic payload.\n"*30,True),
                ]
                for i,(width,height,collapse,prompt,long_payload) in enumerate(cases,1):
                    cdp.call("Page.navigate",url="about:blank")
                    cdp.wait("location.href==='about:blank'")
                    cdp.call("Storage.clearDataForOrigin",origin=server.origin,storageTypes="all")
                    cdp.call("Emulation.setDeviceMetricsOverride",width=width,height=height,deviceScaleFactor=1,mobile=False)
                    cdp.call("Page.navigate",url=server.origin+"/")
                    cdp.wait("location.origin==="+json.dumps(server.origin)+" && document.querySelector('#status') && document.querySelector('#status').textContent!=='Starting…'")
                    cdp.wait("document.querySelector('#toggleSidebar').getAttribute('aria-expanded')==='true'")
                    if collapse:
                        cdp.click("#toggleSidebar")
                        cdp.wait("document.querySelector('#toggleSidebar').getAttribute('aria-expanded')==='false'")
                    cdp.click("#prompt")
                    cdp.call("Input.insertText",text=prompt)
                    cdp.wait("document.querySelector('#prompt').value==="+json.dumps(prompt))
                    cdp.click("#send")
                    cdp.wait("!document.querySelector('#pending').hidden && document.querySelectorAll('#pending .buttons button').length===2")
                    time.sleep(.2)
                    result=cdp.eval(MEASURE)
                    assert result["viewport"]==[width,height],result
                    assert result["cardScroll"][0]==0,result
                    assert len(result["buttons"])==2,result
                    keys=("withinCard","withinStage","withinViewport","beforeComposer","hitTest")
                    assert all(all(button[key] for key in keys) for button in result["buttons"]),result
                    if long_payload:
                        assert result["payloadScroll"][1]>result["payloadScroll"][2],result
                        cdp.eval("document.querySelector('#pending p').scrollTop=document.querySelector('#pending p').scrollHeight")
                        scrolled=cdp.eval(MEASURE)
                        assert scrolled["payloadScroll"][0]>0,scrolled
                        assert all(all(button[key] for key in keys) for button in scrolled["buttons"]),scrolled
                    if screenshots:
                        captured=cdp.call("Page.captureScreenshot",format="png",captureBeyondViewport=False)["data"]
                        (screenshots/f"approval-{i}-{width}x{height}.png").write_bytes(base64.b64decode(captured))
                    deny=next(b for b in result["buttons"] if b["text"]=="Deny")
                    # Hit-tested coordinates, no auto-scroll or DOM .click().
                    cdp.click_at(deny["x"]+deny["width"]/2,deny["y"]+deny["height"]/2)
                    cdp.wait("document.querySelector('#pending').hidden && [...document.querySelectorAll('.message.assistant')].at(-1)?.textContent.includes('Nothing changed')")
                    assert not launches and not list((workspace/"demo"/"notes").iterdir())
                    result["denied"]=True
                    results.append(result)
                assert not cdp.page_errors,cdp.page_errors
                return {"browser_user_agent":user_agent,"cases":results,"no_app_launches":not launches,
                        "no_note_writes":not list((workspace/"demo"/"notes").iterdir()),"page_errors":cdp.page_errors}
            finally:
                if cdp:
                    try: cdp.call("Browser.close")
                    except (EOFError,OSError,RuntimeError,TimeoutError): pass
                    cdp.close()
                if process:
                    try: process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try: process.wait(timeout=5)
                        except subprocess.TimeoutExpired: process.kill();process.wait(timeout=5)
                server.shutdown()
                worker.join(2)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser",type=Path,required=True,help="Installed Chrome or Edge executable")
    parser.add_argument("--screenshots",type=Path,help="Optional directory for synthetic approval renders")
    opts=parser.parse_args()
    browser=opts.browser.resolve(strict=True)
    if not browser.is_file(): parser.error("Browser executable must be a file")
    if opts.screenshots:
        opts.screenshots.mkdir(parents=True,exist_ok=True)
    print(json.dumps(run(browser,opts.screenshots),indent=2))
