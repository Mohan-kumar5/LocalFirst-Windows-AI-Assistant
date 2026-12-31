"""Offline real HTTPResponse socket lifecycle regression, no live network."""
import http.client,socket,ssl,threading,time,unittest
from localfirst_siwc_issuer import ExactIssuerMetadataTransport,IdentityError,DISCOVERY_PATH,JWKS_PATH,DISCOVERY_CAP
from localfirst_siwc_https import ExactHTTPSExchangeTransport,ExchangeError
from localfirst_siwc_dispatch import _InjectedResponsesHTTPS,_Request,DispatchError
from localfirst_siwc_response import read_bounded_response
from test_siwc_issuer import discovery
from test_siwc_manual_transport import request

def packet(body=b'{}',*,length=True,chunked=False,status='200 OK',extra=b''):
    head=b'HTTP/1.1 '+status.encode()+b'\r\nConnection: close\r\nContent-Type: application/json\r\n'
    if length:head+=b'Content-Length: '+str(len(body)).encode()+b'\r\n'
    if chunked:head+=b'Transfer-Encoding: chunked\r\n'
    return head+extra+b'\r\n'+body

class RawConnection(http.client.HTTPConnection):
    """Actual CPython parser, no TCP or TLS: connected to private socket pair.
    Production TLS context is checked by factory; transport handshake untested.
    """
    def __init__(self,host,wire,timeout,stall=False):
        super().__init__(host,timeout=timeout)
        self.wire=wire;self.stall=stall;self.worker=None;self.peer=None;self.remote=None
        self.observed_response=None;self.error=None;self.request_wire=b''
    def connect(self):
        self.sock,self.remote=socket.socketpair();self.peer=self.sock
        self.peer.settimeout(self.timeout);self.remote.settimeout(2)
        def responder():
            try:
                data=b''
                while b'\r\n\r\n' not in data:
                    part=self.remote.recv(4096)
                    if not part:return
                    data+=part
                # POST header and body can arrive in separate socket writes.
                # Drain the bounded synthetic body before replying and closing;
                # otherwise the fixture can race the client's request send.
                header,body=data.split(b'\r\n\r\n',1)
                lengths=[line.split(b':',1)[1].strip() for line in header.split(b'\r\n')
                         if line.lower().startswith(b'content-length:')]
                expected=int(lengths[0]) if lengths else 0
                if len(lengths)>1 or not 0<=expected<=65536:return
                while len(body)<expected:
                    part=self.remote.recv(min(4096,expected-len(body)))
                    if not part:return
                    body+=part
                self.request_wire=header+b'\r\n\r\n'+body
                self.remote.sendall(self.wire)
                if self.stall:time.sleep(.25)
            except OSError:pass
            finally:self.remote.close()
        self.worker=threading.Thread(target=responder,daemon=True);self.worker.start()
    def getresponse(self):
        self.observed_response=super().getresponse()
        return self.observed_response
    def cleanup(self):
        if self.observed_response is not None:self.observed_response.close()
        self.close()
        if self.worker:self.worker.join(3)
        if self.remote:self.remote.close()

class ActualResponseTests(unittest.TestCase):
    def factory(self,*wires,stall=False):
        q=list(wires);calls=[]
        def factory(host,port,*,timeout,context):
            self.assertEqual(port,443);self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
            c=RawConnection(host,q.pop(0),timeout,stall)
            self.addCleanup(c.cleanup);calls.append(c);return c
        return factory,calls
    def test_original_next_timeout_fails_after_final_length_byte(self):
        f,cs=self.factory(packet())
        c=f('auth.openai.com',443,timeout=2,context=ssl.create_default_context())
        c.connect();c.request('GET',DISCOVERY_PATH)
        r=c.getresponse()
        self.assertIsNone(c.sock)
        self.assertEqual(r.read1(8192),b'{}')
        self.assertTrue(r.isclosed())
        self.assertEqual(c.peer.fileno(),-1)
        with self.assertRaises(OSError):c.peer.settimeout(1)
    def test_actual_discovery_then_jwks_close_length_and_chunked(self):
        d=discovery();keys=b'{"keys":[{"kid":"fixture"}]}'
        chunks=hex(len(keys))[2:].encode()+b'\r\n'+keys+b'\r\n0\r\n\r\n'
        f,cs=self.factory(packet(d),packet(chunks,length=False,chunked=True))
        self.assertEqual(ExactIssuerMetadataTransport(_connection_factory=f).fetch(),keys)
        self.assertEqual(len(cs),2)
        for c,path in zip(cs,(DISCOVERY_PATH,JWKS_PATH)):
            self.assertIn(('GET '+path+' HTTP/1.1').encode(),c.request_wire)
            self.assertTrue(c.observed_response.isclosed())
            self.assertEqual(c.peer.fileno(),-1)
    def test_close_delimited_and_empty_body(self):
        for wire in (packet(b'{}',length=False),packet(b'')):
            f,cs=self.factory(wire)
            t=ExactIssuerMetadataTransport(_connection_factory=f)
            self.assertEqual(t._get(DISCOVERY_PATH,DISCOVERY_CAP,time.monotonic()+2),b'' if wire.endswith(b'\r\n\r\n') else b'{}')
            self.assertTrue(cs[0].observed_response.isclosed())
    def test_exact_cap_length_truncation_and_chunk_incomplete(self):
        f,cs=self.factory(packet(b'x'*DISCOVERY_CAP))
        self.assertEqual(len(ExactIssuerMetadataTransport(_connection_factory=f)._get(DISCOVERY_PATH,DISCOVERY_CAP,time.monotonic()+2)),DISCOVERY_CAP)
        cases=[packet(b'{}',length=False,extra=b'Content-Length: 3\r\n'),
               packet(b'2\r\n{}\r\n',length=False,chunked=True),
               packet(b'x'*(DISCOVERY_CAP+1),length=False),
               packet(b'{}',status='302 Found'),
               packet(b'{}',extra=b'Transfer-Encoding: chunked\r\n')]
        for wire in cases:
            with self.subTest(case=len(wire)):
                f,cs=self.factory(wire)
                with self.assertRaises(IdentityError):ExactIssuerMetadataTransport(_connection_factory=f).fetch()
                self.assertEqual(len(cs),1)
                self.assertTrue(cs[0].observed_response.isclosed())
    def test_stalled_partial_read_deadline_and_stop_after_final_bytes(self):
        f,cs=self.factory(packet(b'{}',length=False,extra=b'Content-Length: 3\r\n'),stall=True)
        start=time.monotonic()
        with self.assertRaises(IdentityError):ExactIssuerMetadataTransport(_connection_factory=f)._get(DISCOVERY_PATH,DISCOVERY_CAP,start+.1)
        self.assertLess(time.monotonic()-start,1.0)
        f,cs=self.factory(packet())
        c=f('auth.openai.com',443,timeout=2,context=ssl.create_default_context());c.connect();c.request('GET',DISCOVERY_PATH);r=c.getresponse()
        checks=iter([2,0])
        def remaining():
            n=next(checks)
            if not n:raise IdentityError('stopped')
            return n
        with self.assertRaisesRegex(IdentityError,'stopped'):
            read_bounded_response(r,c.peer,remaining,2,['2'],IdentityError,'size','short')
    def test_token_and_dispatch_end_of_response_shared_fix(self):
        f,cs=self.factory(packet(),packet(b'{"models":[]}'))
        self.assertEqual(ExactHTTPSExchangeTransport(_connection_factory=f).send(request()).body,b'{}')
        self.assertEqual(_InjectedResponsesHTTPS(connection_factory=f).send(_Request('/v1/models','dummy-token'),lambda:True).body,b'{"models":[]}')
        self.assertTrue(all(c.observed_response.isclosed() and c.peer.fileno()==-1 for c in cs))
        f,cs=self.factory(packet(b'{}',length=False,extra=b'Content-Length: 3\r\n'))
        with self.assertRaises(ExchangeError):ExactHTTPSExchangeTransport(_connection_factory=f).send(request())
        f,cs=self.factory(packet(b'{}',length=False,extra=b'Content-Length: 3\r\n'))
        with self.assertRaises(DispatchError):_InjectedResponsesHTTPS(connection_factory=f).send(_Request('/v1/models','dummy-token'),lambda:True)
