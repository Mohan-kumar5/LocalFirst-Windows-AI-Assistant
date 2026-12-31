"""Catalog-only framing regression through actual CPython HTTPResponse.

Synthetic private socket pairs and signed dummy selected-record fixture only.
No real HTTPS/provider, account credential, usage reset or inference.
"""
import gzip
import json
import ssl
import unittest
from pathlib import Path
from localfirst_siwc_catalog_response import CATALOG_CAP,CATALOG_REFUSALS
from localfirst_siwc_dispatch import (_InjectedResponsesHTTPS,_Request,_Diagnostic,_catalog,DispatchError,MAX_RESPONSE)
from hover_siwc_dispatch_operator import SelectedOperatorDispatch,run_dispatch_operator
from localfirst_siwc_usage import _ProtectedUsagePause
from test_siwc_response import RawConnection,packet
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
import test_siwc_dispatch as fixtures

JSON=b'{"models":[{"slug":"dummy-catalog-model","visibility":"list"}]}'


def padded(size):
    assert len(JSON)<=size
    return JSON+b' '*(size-len(JSON))


def wire(body=b'',headers=b'',status=b'200 OK'):
    return b'HTTP/1.1 '+status+b'\r\nConnection: close\r\nContent-Type: application/json\r\n'+headers+b'\r\n'+body


def chunks(body,*,extension=b'',trailers=b''):
    out=bytearray()
    for i in range(0,len(body),16384):
        part=body[i:i+16384]
        out+=format(len(part),'x').encode()+extension+b'\r\n'+part+b'\r\n'
    return bytes(out)+b'0\r\n'+trailers+b'\r\n'


class CatalogWireTests(unittest.TestCase):
    def factory(self,raw):
        made=[]
        def factory(host,port,*,timeout,context):
            self.assertEqual((host,port),('api.openai.com',443))
            self.assertTrue(context.check_hostname);self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
            c=RawConnection(host,raw,timeout);made.append(c);self.addCleanup(c.cleanup);return c
        return factory,made
    def send(self,raw,*,request=None,active=lambda:True):
        factory,made=self.factory(raw);trace=_Diagnostic('catalog')
        t=_InjectedResponsesHTTPS(connection_factory=factory)
        result=t.send(request or _Request('/v1/models','synthetic-token'),active,diagnostic=trace)
        self.assertEqual(len(made),1);self.assertTrue(made[0].observed_response.isclosed())
        self.assertTrue(trace.response_body_complete)
        return result,trace,made[0]
    def refuse(self,raw,reason,phase=None,*,request=None):
        factory,made=self.factory(raw);trace=_Diagnostic('catalog')
        with self.assertRaises(DispatchError) as error:
            _InjectedResponsesHTTPS(connection_factory=factory).send(request or _Request('/v1/models','synthetic-token'),lambda:True,diagnostic=trace)
        self.assertEqual(len(made),1);self.assertTrue(made[0].observed_response.isclosed())
        self.assertEqual(trace.refusal,reason);self.assertIn(reason,CATALOG_REFUSALS)
        self.assertFalse(trace.response_body_complete);self.assertEqual(trace.http_status,200)
        if phase:self.assertEqual(trace.phase,phase)
        self.assertNotIn('private-marker',str(error.exception));self.assertNotIn('synthetic-token',str(error.exception))
        return trace
    def test_exact_catalog_cap_and_legacy_limit_preserved(self):
        result,trace,c=self.send(packet(padded(CATALOG_CAP)))
        self.assertEqual(len(result.body),CATALOG_CAP)
        self.assertEqual(_catalog(result),('dummy-catalog-model',))
        self.assertIn(b'Accept-Encoding: gzip, identity',c.request_wire)
        # The former shared cap rejected this exact length before reading.
        larger=padded(MAX_RESPONSE+100)
        result,_,_=self.send(wire(larger,b'Content-Length: '+str(len(larger)).encode()+b' \t\r\n'))
        self.assertEqual(_catalog(result),('dummy-catalog-model',))
        self.refuse(wire(b'',b'Content-Length: '+str(CATALOG_CAP+1).encode()+b'\r\n'),'catalog_length_over_cap','response_framing')
        self.refuse(wire(b'',b'Content-Encoding: gzip\r\nContent-Length: '+str(CATALOG_CAP+1).encode()+b'\r\n'),'catalog_length_over_cap','response_framing')
        request=_Request('/v1/responses','synthetic-token',json.dumps({'model':'dummy-model','input':[{'role':'user','content':'invented'}],'store':False,'stream':True}).encode())
        factory,made=self.factory(wire(b'',b'Content-Length: '+str(MAX_RESPONSE+1).encode()+b'\r\n'))
        with self.assertRaises(DispatchError):_InjectedResponsesHTTPS(connection_factory=factory).send(request,lambda:True)
        self.assertIn(b'Accept-Encoding: identity',made[0].request_wire)
        factory,made=self.factory(wire(gzip.compress(b'{}'),b'Content-Encoding: gzip\r\n'))
        with self.assertRaises(DispatchError):_InjectedResponsesHTTPS(connection_factory=factory).send(request,lambda:True)
        self.assertIn(b'Accept-Encoding: identity',made[0].request_wire)
    def test_actual_chunked_case_ows_extensions_and_safe_trailer(self):
        for header in (b'Transfer-Encoding: CHUNKED\r\n',b'Transfer-Encoding: \tChUnKeD \t\r\n'):
            with self.subTest(header=header):
                body=chunks(padded(MAX_RESPONSE+1),extension=b'; synthetic="bounded \\"quote\\"" ; flag',trailers=b'X-Example: ignored\r\n')
                result,_,c=self.send(wire(body,header))
                self.assertEqual(_catalog(result),('dummy-catalog-model',))
                self.assertTrue(c.observed_response.isclosed())
        result,_,_=self.send(wire(JSON)) # close-delimited EOF, JSON still verified
        self.assertEqual(_catalog(result),('dummy-catalog-model',))
    def test_gzip_length_chunked_caps_and_crc(self):
        for content in (JSON,padded(CATALOG_CAP)):
            zipped=gzip.compress(content)
            for raw in (wire(zipped,b'Content-Length: '+str(len(zipped)).encode()+b'\r\nContent-Encoding: GZIP \t\r\n'),
                        wire(chunks(zipped),b'Transfer-Encoding: Chunked\r\nContent-Encoding: gzip\r\n')):
                result,_,_=self.send(raw);self.assertEqual(result.body,content);self.assertEqual(_catalog(result),('dummy-catalog-model',))
        cases=[(gzip.compress(padded(CATALOG_CAP+1)),'catalog_gzip_decoded_over_cap'),
               (gzip.compress(JSON)[:-4],'catalog_gzip_truncated'),
               (gzip.compress(JSON)[:-8]+b'private-marker','catalog_gzip_invalid'),
               (gzip.compress(JSON)+gzip.compress(b'{}'),'catalog_gzip_trailing_data'),
               (gzip.compress(JSON)+b'private-marker','catalog_gzip_trailing_data'),
               (b'private-marker','catalog_gzip_invalid')]
        for value,reason in cases:
            with self.subTest(reason=reason):
                self.refuse(wire(value,b'Content-Encoding: gzip\r\nContent-Length: '+str(len(value)).encode()+b'\r\n'),reason,'catalog_decode')
    def test_ambiguous_or_unsupported_headers_fixed_reason(self):
        cases=[
            (b'Content-Length: 2\r\nContent-Length: 2\r\n','catalog_length_duplicate'),
            (b'Content-Length: 2, 2\r\n','catalog_length_invalid'),
            (b'Content-Length: +2\r\n','catalog_length_invalid'),
            (b'Content-Length: 2\r\nTransfer-Encoding: chunked\r\n','catalog_framing_conflict'),
            (b'Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n','catalog_transfer_duplicate'),
            (b'Transfer-Encoding: gzip, chunked\r\n','catalog_transfer_unsupported'),
            (b'Transfer-Encoding: chunked;private-marker\r\n','catalog_transfer_unsupported'),
            (b'Content-Encoding: br\r\n','catalog_encoding_unsupported'),
            (b'Content-Encoding: gzip\r\nContent-Encoding: identity\r\n','catalog_encoding_duplicate'),
            (b'Content-Encoding: gzip, identity\r\n','catalog_encoding_unsupported'),
            (b'Content-Type: application/json\r\n','catalog_media_duplicate'),
            (b'Content-Length: 2\r\n private-marker\r\n','catalog_header_invalid'),
            (b'Invalid Header\r\n','catalog_header_invalid'),
        ]
        for header,reason in cases:
            with self.subTest(reason=reason):self.refuse(wire(b'{}',header),reason,'response_framing')
        self.refuse(wire(b'{}',b'Content-Length: 3\r\n'),'catalog_body_truncated','bounded_body')
        self.refuse(wire(b'a'*(CATALOG_CAP+1)),'catalog_body_over_cap','bounded_body')
    def test_refused_framing_never_reads_body_and_close_delimited_json_checked(self):
        from test_siwc_manual_transport import FakeConnection,FakeResponse
        fake=FakeResponse(200,b'private-marker',[('Content-Type','application/json'),('Content-Encoding','br')])
        trace=_Diagnostic('catalog')
        with self.assertRaises(DispatchError):
            _InjectedResponsesHTTPS(connection_factory=lambda *a,**k:FakeConnection(fake)).send(_Request('/v1/models','synthetic-token'),lambda:True,diagnostic=trace)
        self.assertEqual(fake.reads,0);self.assertEqual(trace.refusal,'catalog_encoding_unsupported')
        partial,_,_=self.send(wire(b'{"models":['))
        from localfirst_siwc_catalog_response import CatalogResponseError
        with self.assertRaises(CatalogResponseError) as error:_catalog(partial)
        self.assertEqual(error.exception.reason,'catalog_json_refused')

    def test_strict_chunk_framing_refuses_invalid_or_incomplete(self):
        cases=[
            (b'zz\r\n','catalog_chunk_size_invalid'),
            (b'2;bad="unclosed\r\n{}\r\n0\r\n\r\n','catalog_chunk_extension_invalid'),
            (b'2\r\n{}xx0\r\n\r\n','catalog_chunk_delimiter_invalid'),
            (b'2\n{}\r\n0\r\n\r\n','catalog_chunk_delimiter_invalid'),
            (b'3\r\n{}','catalog_chunk_truncated'),
            (b'2\r\n{}\r\n','catalog_chunk_truncated'),
            (b'2\r\n{}\r\n0\r\n','catalog_chunk_truncated'), # CPython legacy accepts missing trailer terminator
            (b'2\r\n{}\r\n0\r\nContent-Length: 2\r\n\r\n','catalog_trailer_forbidden'),
            (b'2\r\n{}\r\n0\r\n Bad: x\r\n\r\n','catalog_trailer_invalid'),
            (b'2\r\n{}\r\n0\r\nX-Foo: a\r\nx-foo: b\r\n\r\n','catalog_trailer_invalid'),
            (b'100001\r\n','catalog_body_over_cap'),
            (b'1;a='+b'x'*2048+b'\r\n','catalog_framing_over_cap'),
            (b'1\r\na\r\n'*8193+b'0\r\n\r\n','catalog_chunk_count_over_cap'),
            (b'0\r\n'+b''.join(b'X-'+str(i).encode()+b': a\r\n' for i in range(33))+b'\r\n','catalog_trailer_over_cap'),
        ]
        for raw,reason in cases:
            with self.subTest(reason=reason):self.refuse(wire(raw,b'Transfer-Encoding: chunked\r\n'),reason,'bounded_body')
    def test_cancel_before_complete_never_releases_body(self):
        raw=wire(chunks(JSON),b'Transfer-Encoding: chunked\r\n')
        factory,made=self.factory(raw);trace=_Diagnostic('catalog');checks=[0]
        def active():
            checks[0]+=1;return checks[0]<13
        with self.assertRaises(DispatchError):
            _InjectedResponsesHTTPS(connection_factory=factory).send(_Request('/v1/models','synthetic-token'),active,diagnostic=trace)
        self.assertFalse(trace.response_body_complete);self.assertTrue(trace.request_boundary);self.assertEqual(trace.phase,'bounded_body')
        self.assertEqual(trace.refusal,'active_check_refused');self.assertEqual(len(made),1)


@unittest.skipUnless(HAVE_CRYPTO and HAVE_JOSE,'Existing synthetic crypto unavailable')
class CatalogEntryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.DispatchTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def transport(self,raw):
        made=[]
        def factory(host,port,*,timeout,context):
            c=RawConnection(host,raw,timeout);made.append(c);self.addCleanup(c.cleanup);return c
        self.f.flow._transport=_InjectedResponsesHTTPS(connection_factory=factory)
        return made
    def test_one_selected_signed_dummy_catalog_large_gzip_commits_ready(self):
        raw=wire(chunks(gzip.compress(padded(MAX_RESPONSE+20))),b'Transfer-Encoding: CHUNKED \t\r\nContent-Encoding: gzip\r\n')
        made=self.transport(raw)
        self.assertEqual(self.f.flow.catalog(confirmed=True),('catalog_fixture',('dummy-catalog-model',)))
        d=self.f.flow.diagnostic()
        self.assertEqual((d['phase'],d['http_status'],d['reservation'],d['usage_commit']),('usage_commit',200,'confirmed','confirmed'))
        self.assertTrue(d['response_body_complete']);self.assertEqual(self.f.pause.status().state,'ready');self.assertEqual(len(made),1)
        print(json.dumps({'fixture_only':True,'actual_HTTPResponse_socketpair':True,'selected_signed_dummy_catalog':True,
            'gzip_chunked':True,'decoded_bytes':MAX_RESPONSE+20,'visible_dummy_slugs':1,'synthetic_usage_commit':'confirmed',
            'no_provider_network':True,'inference_not_run':True}))
    def test_framing_refusal_keeps_durable_pending_and_no_retry(self):
        raw=wire(b'private-marker',b'Content-Length: 14\r\nTransfer-Encoding: chunked\r\n')
        made=self.transport(raw)
        self.assertEqual(self.f.flow.catalog(confirmed=True),('dispatch_refused',None))
        d=self.f.flow.diagnostic()
        self.assertEqual((d['phase'],d['http_status'],d['refusal'],d['usage_commit']),('response_framing',200,'catalog_framing_conflict','not_attempted'))
        self.assertFalse(d['response_body_complete'])
        reopened=_ProtectedUsagePause(self.f.vault._host,self.f.usage_store,self.f.protector)
        self.assertEqual(reopened.status().state,'pending')
        self.f.select(2);self.assertEqual(self.f.flow.catalog(confirmed=True),('dispatch_refused',None))
        self.assertEqual(len(made),1)
        for secret in ('private-marker','synthetic-token','oaiapp_dummy',self.f.access[0]):
            self.assertNotIn(secret,json.dumps(d))
    def test_operator_safe_reason_redacted(self):
        made=self.transport(wire(b'',b'Content-Encoding: private-marker\r\n'))
        out=[]
        backend=lambda root,slot:SelectedOperatorDispatch(self.f.vault,self.f.pause,self.f.flow._transport,self.f.issuer,slot,fixture_only=True,wall_clock=lambda:self.f.now)
        code=run_dispatch_operator(root=Path('/dummy'),slot=1,catalog_only=True,backend=backend,
            read=lambda prompt:'LIST CHATGPT SLOT 1',write=out.append,fixture_only=True)
        self.assertEqual(code,1);result='\n'.join(out)
        self.assertIn('phase=response_framing; HTTP=200',result);self.assertIn('refusal=catalog_encoding_unsupported',result)
        self.assertIn('Do not reset or retry',result);self.assertNotIn('private-marker',result);self.assertEqual(len(made),1)


if __name__=='__main__':unittest.main()
