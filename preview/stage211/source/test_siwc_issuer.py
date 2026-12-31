"""Injected official metadata HTTPS transport and signed dummy identity tests."""
import json,ssl,unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from localfirst_siwc import AUTHORIZE,TOKEN_ENDPOINT
from localfirst_siwc_identity import ISSUER,JWKS_URI,IdentityError
from localfirst_siwc_issuer import ExactIssuerMetadataTransport,SelectedIssuerVerifier,DISCOVERY_PATH,JWKS_PATH,REVOCATION
from test_siwc_manual_transport import FakeConnection,FakeResponse
from test_siwc_identity import CANDIDATE,SCOPE,HAVE_JOSE
import test_siwc_identity as signed_fixture

def discovery(**kw):
    d={'issuer':ISSUER,'authorization_endpoint':AUTHORIZE,'token_endpoint':TOKEN_ENDPOINT,'revocation_endpoint':REVOCATION,
       'jwks_uri':JWKS_URI,'response_types_supported':['code'],'code_challenge_methods_supported':['S256'],
       'grant_types_supported':['authorization_code','refresh_token'],'id_token_signing_alg_values_supported':['RS256'],
       'token_endpoint_auth_methods_supported':['none']}
    d.update(kw);return json.dumps(d).encode()
def response(body,status=200,headers=()):
    return FakeResponse(status,body,[('Content-Type','application/json'),*headers])
def transport(*responses):
    connections=[FakeConnection(x) for x in responses]
    f=Mock(side_effect=connections)
    return ExactIssuerMetadataTransport(_connection_factory=f),connections,f

class MetadataTests(unittest.TestCase):
    def test_exact_two_credential_free_tls_gets(self):
        keys=b'{"keys":[{"kid":"dummy"}]}'
        t,cs,f=transport(response(discovery()),response(keys))
        self.assertEqual(t.fetch(),keys)
        self.assertEqual(f.call_count,2)
        for c,call,path in zip(cs,f.call_args_list,(DISCOVERY_PATH,JWKS_PATH)):
            self.assertEqual(call.args,('auth.openai.com',443));ctx=call.kwargs['context']
            self.assertTrue(ctx.check_hostname);self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED)
            self.assertEqual(c.calls,[ (('GET',path),{'headers':{'Accept':'application/json','Accept-Encoding':'identity','Connection':'close'}}) ])
            self.assertTrue(c.closed);self.assertFalse(c.auto_open)
    def test_discovery_wrong_origin_or_path_no_key_fetch(self):
        for d in (discovery(jwks_uri='https://evil.invalid/jwks'),discovery(jwks_uri=JWKS_URI+'?x=1'),
                  discovery(issuer=ISSUER+'/'),discovery(token_endpoint=TOKEN_ENDPOINT+'/'),
                  discovery(id_token_signing_alg_values_supported=['HS256']),discovery(code_challenge_methods_supported=['plain']),
                  b'{"issuer":"duplicate","issuer":"https://auth.openai.com"}',b'not JSON'):
            t,cs,f=transport(response(d))
            with self.assertRaises(IdentityError):t.fetch()
            self.assertEqual(f.call_count,1);self.assertTrue(cs[0].closed)
    def test_redirect_media_encoding_framing_size_deadline(self):
        for r in (response(b'not read',302,[('Location','https://evil.invalid/')]),
                  response(b'{}',headers=[('Content-Length','65537')]),response(b'x'*65537),
                  response(b'{}',headers=[('Content-Encoding','gzip')]),
                  response(b'{}',headers=[('Content-Length','2'),('Transfer-Encoding','chunked')]),
                  response(b'{}',headers=[('Content-Type','text/html')]),response(b'{}',headers=[('Content-Length','3')])):
            t,cs,f=transport(r)
            with self.assertRaises(IdentityError):t.fetch()
            self.assertEqual(f.call_count,1);self.assertTrue(cs[0].closed)
        clock=[0];c=FakeConnection(response(discovery()),clock)
        t=ExactIssuerMetadataTransport(_connection_factory=lambda *a,**k:c,_clock=lambda:clock[0])
        with self.assertRaises(IdentityError):t.fetch()
        self.assertFalse(c.calls);self.assertTrue(c.closed)
    def test_jwks_malformed_and_oversize_no_retry(self):
        for r in (response(b'{"keys":[]}'),response(b'{"keys":[{}],"keys":[]}'),response(b'x'*262145),response(b'{}',302)):
            t,cs,f=transport(response(discovery()),r)
            with self.assertRaises(IdentityError):t.fetch()
            self.assertEqual(f.call_count,2);self.assertTrue(all(c.closed for c in cs))
    def test_selection_dependency_before_get(self):
        t=Mock()
        with self.assertRaises(IdentityError):SelectedIssuerVerifier(3,CANDIDATE.client_id,confirmed=False,transport=t)
        v=SelectedIssuerVerifier(3,CANDIDATE.client_id,confirmed=True,transport=t)
        for c in (replace(CANDIDATE,slot=2),replace(CANDIDATE,client_id='oaiapp_other'),replace(CANDIDATE,returning=True)):
            with self.assertRaises(IdentityError):v(c,'dummy',granted_scope=SCOPE)
        with patch('localfirst_siwc_issuer._dependencies',side_effect=IdentityError('dependency gate')):
            with self.assertRaises(IdentityError):v(CANDIDATE,'dummy',granted_scope=SCOPE)
        t.fetch.assert_not_called()

@unittest.skipUnless(HAVE_JOSE,'optional JOSE dependency unavailable')
class SignedIssuerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signed_fixture.SyntheticIdentityTests.setUpClass()
        cls.signer=signed_fixture.SyntheticIdentityTests()
    def run_verifier(self,token,keys=None,scope=SCOPE,candidate=CANDIDATE,expected=None):
        if keys is None:keys=[self.signer.jwk]
        t,cs,f=transport(response(discovery()),response(json.dumps({'keys':keys}).encode()))
        v=SelectedIssuerVerifier(candidate.slot,candidate.client_id,confirmed=True,transport=t)
        # Cloud's already-installed JOSE versions are not the reviewed Windows
        # versions. Stub only dependency version lookup; signature/claims actual.
        with patch('localfirst_siwc_identity.version',side_effect=lambda n:{'PyJWT':'2.15.1','cryptography':'51.0.1'}[n]):
            try:return v(candidate,token,granted_scope=scope,expected_subject=expected)
            finally:self.assertEqual(f.call_count,2)
    def test_signed_identity_returning_and_scope(self):
        token=self.signer.token()
        self.assertTrue(self.run_verifier(token).plan_scope_granted)
        self.assertFalse(self.run_verifier(token,scope='openid').plan_scope_granted)
        self.assertEqual(self.run_verifier(token,candidate=replace(CANDIDATE,returning=True),expected='fixture-subject').subject,'fixture-subject')
        with self.assertRaises(IdentityError):self.run_verifier(token,candidate=replace(CANDIDATE,returning=True),expected='other')
    def test_unknown_kid_wrong_jwk_and_tamper_no_retry(self):
        token=self.signer.token()
        for t,keys in ((self.signer.token(headers={'kid':'unknown'}),None),(token,[dict(self.signer.jwk,alg='HS256')]),
                       (token,[dict(self.signer.jwk,kty='oct')]),(token,[self.signer.jwk,self.signer.jwk]),
                       (token.rsplit('.',1)[0]+'.AAAA',None)):
            with self.assertRaises(IdentityError):self.run_verifier(t,keys=keys)
