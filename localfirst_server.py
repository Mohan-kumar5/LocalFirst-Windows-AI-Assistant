"""Local-only browser UI server; no third-party scripts or remote file hosting."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import argparse
import hmac
import json
import secrets
import sys
import time
import webbrowser
from localfirst_core import LocalFirst
from setup_demo import ensure_demo

from localfirst_policy import PolicyError

APP_DIR=Path(__file__).resolve().parent
STATIC={'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
POST_PATHS={'/api/chat','/api/approval','/api/stop','/api/resume','/api/vision'}
class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,port,assistant):
        super().__init__(('127.0.0.1',port),Handler)
        self.assistant=assistant
        self.token=secrets.token_urlsafe(32)
        self.origin=f'http://127.0.0.1:{self.server_port}'
        self.host=f'127.0.0.1:{self.server_port}'

class Handler(BaseHTTPRequestHandler):
    server_version='LocalFirst'
    sys_version=''
    def log_message(self,*args):
        # Avoid logging URLs, text, screen captures or credentials.
        return
    def _headers(self,code,content_type,length):
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(length))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Permissions-Policy','camera=(), microphone=(self), display-capture=(self), on-device-speech-recognition=(self)')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
    def _bytes(self,code,ct,b):
        self._headers(code,ct,len(b))
        try:self.wfile.write(b)
        except (BrokenPipeError,ConnectionResetError):pass
    def _json(self,code,body):self._bytes(code,'application/json; charset=utf-8',json.dumps(body,ensure_ascii=False,allow_nan=False).encode())
    def _host(self):
        return self.client_address[0]=='127.0.0.1' and self.headers.get('Host')==self.server.host
    def _auth(self,post=False):
        if not self._host():return False
        token=self.headers.get('X-LocalFirst-Token','')
        if not hmac.compare_digest(token,self.server.token):return False
        # Browser POST always sends the exact same origin; deny absent or foreign origins.
        if post and self.headers.get('Origin')!=self.server.origin:return False
        return True
    def do_GET(self):
        if not self._host():return self._json(403,{'ok':False,'text':'Local host required'})
        if self.path=='/':
            html=(APP_DIR/'index.html').read_text(encoding='utf-8-sig').replace('__SESSION_TOKEN__',self.server.token)
            return self._bytes(200,'text/html; charset=utf-8',html.encode())
        if self.path in STATIC:
            fn,ct=STATIC[self.path]
            return self._bytes(200,ct,(APP_DIR/fn).read_bytes())
        if self.path=='/api/status':
            if not self._auth():return self._json(403,{'ok':False,'text':'Unauthorized local session'})
            return self._json(200,self.server.assistant.status())
        return self._json(404,{'ok':False,'text':'Not found'})
    def do_POST(self):
        if not self._auth(post=True):return self._json(403,{'ok':False,'text':'Unauthorized local session'})
        if self.path not in POST_PATHS:return self._json(404,{'ok':False,'text':'Not found'})
        if self.headers.get_content_type()!='application/json':return self._json(415,{'ok':False,'text':'JSON required'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size<=0 or size>1_100_000:raise ValueError()
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):raise ValueError()
        except (ValueError,UnicodeError,OSError):
            return self._json(400,{'ok':False,'text':'Invalid or too large request'})
        a=self.server.assistant
        try:
            if self.path=='/api/chat':
                result=a.chat(data.get('project',''),data.get('prompt',''),data.get('mode','offline'),data.get('allow_remote') is True,data.get('history'))
            elif self.path=='/api/approval':
                result=a.approve(data.get('project',''),data.get('id',''),data.get('digest',''),data.get('approve'))
            elif self.path=='/api/vision':
                result=a.vision(data.get('frame',''),data.get('prompt',''),data.get('allow_local'))
            elif self.path=='/api/stop': result=a.stop()
            else:result=a.resume()
            return self._json(200,result)
        except Exception:
            # No server traceback or request body in the browser.
            return self._json(500,{'ok':False,'text':'Local request failed unexpectedly'})
    def do_OPTIONS(self):return self._json(405,{'ok':False,'text':'Cross-origin requests not supported'})

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--open-browser',action='store_true')
    p.add_argument('--workspace-root',type=Path,default=APP_DIR/'workspaces')
    args=p.parse_args()
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    ensure_demo(APP_DIR,args.workspace_root)
    assistant=LocalFirst(args.workspace_root)
    with LocalServer(args.port,assistant) as server:
        print(f"LocalFirst AI available at {server.origin}/",flush=True)
        if args.open_browser: webbrowser.open(server.origin+"/",new=1)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__':main()


