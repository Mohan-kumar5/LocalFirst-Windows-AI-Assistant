"""Local-only, single-attempt OAuth callback transport.

Actual HTTP listener on 127.0.0.1; no external browser launch, token exchange,
storage, inference, or credential UI. Call only from a trusted local backend
after the user's explicit sign-in request and reviewed live readiness gates.
Cloud tests use synthetic authorization codes and never contact OpenAI.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import socket
import threading
import time
from localfirst_siwc import AuthorizationAttempts, AuthorizationError

class CallbackError(ValueError):pass

class _Server(HTTPServer):
    allow_reuse_address=False
    timeout=.2
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(1.0)
        # Bound a slow-drip request to the listener's own short peer deadline.
        self.peer=sock
        self.peer_timer=threading.Timer(min(2.0,max(.01,self.owner._deadline-time.monotonic())),self.interrupt_peer,args=(sock,))
        self.peer_timer.daemon=True;self.peer_timer.start()
        return sock,addr
    def interrupt_peer(self,peer=None):
        if peer is None:peer=getattr(self,'peer',None)
        if peer is not None:
            try:peer.shutdown(socket.SHUT_RDWR)
            except OSError:pass
    def shutdown_request(self,request):
        timer=getattr(self,'peer_timer',None)
        if timer:timer.cancel()
        self.peer=None
        super().shutdown_request(request)
    def handle_error(self,request,client_address):
        # Base class traceback/logging can contain untrusted callback data.
        pass

class _Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.0'
    def log_message(self,*a):pass
    def log_error(self,*a):pass
    def send_error(self,code,message=None,explain=None):
        self._reply(code if isinstance(code,int) and 400<=code<=599 else 400)
    def _reply(self,status):
        text=(b'Authorization response received. Return to Hover. Account connection is not yet confirmed.'
              if status==200 else b'Authorization callback not accepted. Return to Hover.')
        self.close_connection=True
        try:
            self.send_response(status)
            self.send_header('Content-Type','text/plain; charset=utf-8')
            self.send_header('Content-Length',str(len(text)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Pragma','no-cache')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(text)
        except OSError:pass
    def do_GET(self):
        owner=self.server.owner
        if (self.client_address[0]!='127.0.0.1'
            or self.headers.get_all('Host')!=[f'127.0.0.1:{self.server.server_port}']
            or self.headers.get_all('Content-Length') not in (None,['0'])
            or self.headers.get('Transfer-Encoding') is not None
            or not isinstance(self.path,str) or not self.path.startswith('/auth/callback?')
            or len(self.path)>16384):
            self._reply(400);return
        # The parser never sees reflected user data in responses or logs.
        status=owner._accept(f'http://127.0.0.1:{self.server.server_port}'+self.path)
        self._reply(status)
    def do_POST(self):self._reply(405)
    def do_OPTIONS(self):self._reply(405)
    def do_HEAD(self):self._reply(405)

class LoopbackAuthorization:
    """Bind before creating PKCE attempt. Backend owns the one candidate.
    One listener, one manual slot, fixed host/path, one bounded lifetime.
    Never expose candidate or callback URL to a renderer or log.
    """
    def __init__(self,attempts:AuthorizationAttempts,slot:int,*,confirmed:bool,saved_client_id=None,_issued_unbound_client_id=None,timeout_seconds=300):
        if (confirmed is not True or type(slot) is not int or not 1<=slot<=5
            or type(timeout_seconds) is not int or not 1<=timeout_seconds<=600):
            raise CallbackError('Explicit selected-profile authorization required.')
        self._attempts=attempts;self._slot=slot
        self._lock=threading.Lock();self._done=threading.Event();self._closed=False
        self._candidate=None;self._status='waiting';self._deadline=time.monotonic()+timeout_seconds
        self._server=_Server(('127.0.0.1',0),_Handler);self._server.owner=self
        try:
            self.start=attempts.start(slot,self._server.server_port,saved_client_id=saved_client_id,_issued_unbound_client_id=_issued_unbound_client_id)
        except Exception:
            self._server.server_close();raise
        self._thread=threading.Thread(target=self._serve,daemon=True);self._thread.start()
    def _serve(self):
        try:
            while not self._done.is_set() and time.monotonic()<self._deadline and self._attempts.is_pending(self._slot):
                self._server.handle_request()
        finally:
            self._server.server_close()
            with self._lock:
                if self._status=='waiting':
                    self._attempts.cancel(self._slot);self._status='expired_or_cancelled'
                self._done.set()
    def _accept(self,url):
        with self._lock:
            if self._closed or self._done.is_set() or time.monotonic()>=self._deadline:return 400
            try:
                candidate=self._attempts.accept_callback(url)
            except AuthorizationError:
                if not self._attempts.is_pending(self._slot):
                    self._status='denied_or_invalid';self._done.set()
                return 400
            if candidate.slot!=self._slot:
                candidate.discard_exchange();self._status='denied_or_invalid';self._done.set();return 400
            self._candidate=candidate
            self._status='callback_received';self._done.set()
            return 200
    def status(self):
        with self._lock:return self._status
    def wait(self,seconds):
        if not isinstance(seconds,(int,float)) or not 0<=seconds<=600:raise CallbackError('Invalid wait duration.')
        return self._done.wait(seconds)
    def take_candidate(self):
        with self._lock:
            if self._closed or self._status!='callback_received' or self._candidate is None:
                raise CallbackError('No unconsumed selected-profile callback.')
            c=self._candidate;self._candidate=None;self._status='candidate_consumed'
            return c
    def close(self):
        with self._lock:
            self._closed=True
            if self._status=='waiting':self._attempts.cancel(self._slot)
            if self._candidate is not None:self._candidate.discard_exchange();self._candidate=None
            if self._status!='candidate_consumed':self._status='closed'
            self._done.set()
        self._thread.join(.3)
        if self._thread.is_alive():self._server.interrupt_peer();self._thread.join(3)
    def __enter__(self):return self
    def __exit__(self,*a):self.close()
