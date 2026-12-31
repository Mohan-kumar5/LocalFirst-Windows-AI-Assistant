"""Actual synthetic loopback callbacks, mocked TLS transport, protected fixture.
No actual OpenAI request, account, token, browser opener or credential store.
"""
import dataclasses
import email.message
import http.client
import io
import json
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs,urlsplit,urlencode

from localfirst_siwc import AuthorizationAttempts,AuthorizationError,SCOPES,TOKEN_ENDPOINT,RESOURCE
from localfirst_siwc_callback import LoopbackAuthorization,CallbackError
from localfirst_siwc_exchange import ExchangeRequest,ExchangeResponse,ExchangeError,_exchange_fixture
from localfirst_siwc_https import ExactHTTPSExchangeTransport
from localfirst_siwc_profiles import _ManualProfileFixtureFlow,begin_live_sign_in,ProfileFlowError
from localfirst_siwc_identity import ISSUER,VerifiedIdentity
from localfirst_siwc_vault import _ProtectedSlotRecords
import test_siwc_vault as v

HOST=v.HOST
def callback(start,code='synthetic-code',client='oaiapp_fixture',state=None,extra=None,host=None):
    q=parse_qs(urlsplit(start.authorization_url).query)
    data={'state':q['state'][0] if state is None else state,'code':code}
    if client is not None:data['client_id']=client
    if extra is not None:data.update(extra)
    u=urlsplit(start.redirect_uri);c=http.client.HTTPConnection('127.0.0.1',u.port,timeout=3)
    try:
        c.request('GET',u.path+'?'+urlencode(data),headers={'Host':host or u.netloc})
        r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
    finally:c.close()

class CallbackTests(unittest.TestCase):
    def test_exact_one_loopback_callback_no_secrets_reflected(self):
        attempts=AuthorizationAttempts(HOST)
        with LoopbackAuthorization(attempts,3,confirmed=True) as listener:
            s=listener.start;self.assertTrue(s.redirect_uri.startswith('http://127.0.0.1:'))
            self.assertEqual(callback(s,state='wrong')[0],400)
            self.assertEqual(callback(s,host='localhost:9999')[0],400)
            code,body,headers=callback(s)
            self.assertEqual(code,200);self.assertIn(b'not yet confirmed',body)
            self.assertNotIn(b'synthetic-code',body);self.assertNotIn(b'oaiapp_fixture',body)
            self.assertEqual(headers['Cache-Control'],'no-store')
            self.assertTrue(listener.wait(2))
            c=listener.take_candidate();self.assertEqual(c.slot,3)
            self.assertNotIn('synthetic-code',repr(c))
            with self.assertRaises(CallbackError):listener.take_candidate()
            c.discard_exchange()
    def test_denied_callback_consumes_no_candidate(self):
        attempts=AuthorizationAttempts(HOST)
        with LoopbackAuthorization(attempts,1,confirmed=True) as listener:
            code,body,_=callback(listener.start,extra={'error':'access_denied'})
            self.assertEqual(code,400);self.assertTrue(listener.wait(2))
            self.assertEqual(listener.status(),'denied_or_invalid')
            with self.assertRaises(CallbackError):listener.take_candidate()
    def test_explicit_consent_and_close(self):
        attempts=AuthorizationAttempts(HOST)
        with self.assertRaises(CallbackError):LoopbackAuthorization(attempts,1,confirmed=False)
        listener=LoopbackAuthorization(attempts,1,confirmed=True)
        listener.close()
        self.assertFalse(attempts.is_pending(1))
        self.assertTrue(listener.wait(1))
        with self.assertRaises(CallbackError):listener.take_candidate()
    def test_unbound_issued_id_reuse_is_not_verified_returning_account(self):
        attempts=AuthorizationAttempts(HOST)
        with LoopbackAuthorization(attempts,2,confirmed=True,_issued_unbound_client_id='oaiapp_unbound') as listener:
            q=parse_qs(urlsplit(listener.start.authorization_url).query)
            self.assertEqual(q['client_id'],['oaiapp_unbound']);self.assertNotIn('agent_name_hint',q)
            self.assertEqual(callback(listener.start,client=None)[0],200)
            c=listener.take_candidate();self.assertFalse(c.returning);self.assertEqual(c.client_id,'oaiapp_unbound')
            c.discard_exchange()

class FakeConnection:
    def __init__(self,response,clock=None):
        self.sock=Mock();self.response=response;self.calls=[];self.closed=False;self.clock=clock
    def connect(self):
        if self.clock is not None:self.clock[0]+=11
    def request(self,*args,**kwargs):self.calls.append((args,kwargs))
    def getresponse(self):return self.response
    def close(self):self.closed=True
class FakeResponse:
    def __init__(self,status=200,body=b'{}',headers=()):
        self.status=status;self.headers=email.message.Message()
        for k,val in headers:self.headers[k]=val
        self.body=io.BytesIO(body);self.reads=0;self.closed=False
    def read1(self,n):
        self.reads+=1;block=self.body.read(n)
        if not block:self.closed=True
        return block
    def isclosed(self):return self.closed
    def close(self):self.closed=True;self.body.close()
def request():
    body=urlencode({'grant_type':'authorization_code','client_id':'oaiapp_fixture','code':'synthetic-code','code_verifier':'x'*43,
                    'redirect_uri':'http://127.0.0.1:1455/auth/callback','resource':RESOURCE}).encode()
    return ExchangeRequest(TOKEN_ENDPOINT,'POST','application/x-www-form-urlencoded',body)
class HTTPSCandidateTests(unittest.TestCase):
    def transport(self,response):
        conn=FakeConnection(response);factory=Mock(return_value=conn)
        return ExactHTTPSExchangeTransport(_connection_factory=factory),conn,factory
    def test_exact_tls_contract_and_bounded_success(self):
        t,conn,factory=self.transport(FakeResponse(headers=[('Content-Type','application/json'),('Content-Length','2')]))
        r=t.send(request());self.assertEqual(r.body,b'{}')
        self.assertEqual(factory.call_args.args,('auth.openai.com',443))
        ctx=factory.call_args.kwargs['context']
        self.assertTrue(ctx.check_hostname);self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED)
        self.assertEqual(conn.calls[0][0],('POST','/api/accounts/oauth/token'))
        self.assertFalse(conn.auto_open);self.assertTrue(conn.closed)
        self.assertNotIn('Authorization',conn.calls[0][1]['headers'])
    def test_wrong_endpoint_policy_or_form_refused_before_connection(self):
        t,conn,factory=self.transport(FakeResponse())
        for changes in ({'url':'https://evil.invalid/token'},{'verify_tls':False},{'allow_redirects':True},{'method':'GET'},
            {'body':b'grant_type=password'},{'total_timeout_seconds':11},{'max_response_bytes':0}):
            with self.assertRaises(ExchangeError):t.send(dataclasses.replace(request(),**changes))
        factory.assert_not_called()
    def test_redirect_body_cap_and_encoding_refusal(self):
        t,conn,factory=self.transport(FakeResponse(302,b'not read',[('Location','https://evil.invalid/')]))
        self.assertEqual(t.send(request()).status,302);self.assertEqual(conn.response.reads,0)
        for response in (FakeResponse(body=b'12345'),FakeResponse(headers=[('Content-Length','5')]),
                         FakeResponse(headers=[('Content-Encoding','gzip')]),FakeResponse(headers=[('Content-Length','3'),('Content-Length','1')])):
            t,conn,_=self.transport(response)
            with self.assertRaises(ExchangeError):t.send(dataclasses.replace(request(),max_response_bytes=4))
            self.assertTrue(conn.closed)
    def test_deadline_crossed_before_send(self):
        clock=[100];conn=FakeConnection(FakeResponse(),clock)
        t=ExactHTTPSExchangeTransport(_connection_factory=lambda *a,**k:conn,_clock=lambda:clock[0])
        with self.assertRaises(ExchangeError):t.send(request())
        self.assertFalse(conn.calls);self.assertTrue(conn.closed)

@unittest.skipUnless(v.HAVE_CRYPTO,'optional fixture crypto unavailable')
class ProfileFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.vault=_ProtectedSlotRecords(HOST,v._FixtureProtector(),v._FixtureFile(Path(self.tmp.name)/'fixture.bin'))
        self.transport=Mock();self.bad=False
        def send(req):
            self.form=parse_qs(req.body.decode())
            if self.bad:return ExchangeResponse(400,TOKEN_ENDPOINT,0,'application/json',b'{"error":"invalid_grant"}')
            return ExchangeResponse(200,TOKEN_ENDPOINT,0,'application/json',json.dumps(dict(id_token='fixture-id',access_token='fixture-access',refresh_token='fixture-refresh',token_type='Bearer',expires_in=3600,scope=SCOPES)).encode())
        self.transport.send.side_effect=send
        def verify(c,token,*,granted_scope,expected_subject=None):
            subject='subject-'+str(c.slot)
            if expected_subject is not None and subject!=expected_subject:raise ValueError('wrong subject')
            return VerifiedIdentity(c.slot,c.client_id,ISSUER,subject,2000,None,True)
        self.flow=_ManualProfileFixtureFlow(HOST,self.vault,self.transport,verify,wall_clock=lambda:1000)
        self.addCleanup(self.flow.cancel)
    def finish(self,slot,client):
        start=self.flow.begin(slot,confirmed=True)
        self.assertEqual(callback(start,client=client)[0],200)
        return self.flow.finish()
    def test_manual_profile_selection_and_isolation(self):
        self.assertEqual(self.finish(1,'oaiapp_one'),'fixture_record_saved')
        self.assertEqual(self.flow.status()['active_slot'],1)
        start=self.flow.begin(2,confirmed=True)
        self.assertEqual(self.flow.status()['active_slot'],1)
        self.assertEqual(callback(start,client='oaiapp_two')[0],200)
        self.assertEqual(self.flow.finish(),'fixture_record_saved')
        self.assertEqual(self.flow.status()['active_slot'],2)
        with self.assertRaises(ProfileFlowError):self.flow.select(1,confirmed=False)
        self.flow.select(1,confirmed=True);self.assertEqual(self.flow.status()['active_slot'],1)
        self.assertEqual(self.vault.load_registration(1).client_id,'oaiapp_one')
        self.assertEqual(self.vault.load_registration(2).client_id,'oaiapp_two')
        self.assertEqual(self.transport.send.call_count,2)
    def test_failed_exchange_retains_unbound_id_only_no_active_account(self):
        self.bad=True;self.assertEqual(self.finish(3,'oaiapp_initial'),'fresh_authorization_required')
        self.assertIsNone(self.vault.load_registration(3));self.assertIsNone(self.flow.status()['active_slot'])
        self.bad=False;start=self.flow.begin(3,confirmed=True)
        self.assertEqual(parse_qs(urlsplit(start.authorization_url).query)['client_id'],['oaiapp_initial'])
        self.assertEqual(callback(start,client=None)[0],200)
        self.assertEqual(self.flow.finish(),'fixture_record_saved')
    def test_cancel_during_exchange_never_saves_or_switches(self):
        started=threading.Event();release=threading.Event();finished=[]
        original=self.transport.send.side_effect
        def slow(req):
            started.set();release.wait(2);return original(req)
        self.transport.send.side_effect=slow
        start=self.flow.begin(2,confirmed=True)
        self.assertEqual(callback(start,client='oaiapp_two')[0],200)
        worker=threading.Thread(target=lambda:finished.append(self.flow.finish()))
        worker.start()
        try:
            self.assertTrue(started.wait(1));self.flow.cancel()
            self.assertIsNone(self.flow.status()['active_slot'])
        finally:release.set();worker.join(3)
        self.assertEqual(finished,['profile_changed_or_cancelled'])
        self.assertIsNone(self.vault.load_registration(2))
    def test_denied_flow_can_start_new_attempt(self):
        start=self.flow.begin(5,confirmed=True)
        self.assertEqual(callback(start,extra={'error':'access_denied'})[0],400)
        self.assertEqual(self.flow.finish(),'denied_or_invalid')
        self.assertIsNone(self.flow.status()['pending_slot'])
        self.transport.send.assert_not_called()
        self.flow.begin(5,confirmed=True);self.flow.cancel()
    def test_cancel_and_no_live_network_gate(self):
        start=self.flow.begin(4,confirmed=True)
        self.flow.cancel();self.assertIsNone(self.flow.status()['pending_slot']);self.transport.send.assert_not_called()
        with self.assertRaises(ProfileFlowError):begin_live_sign_in()
