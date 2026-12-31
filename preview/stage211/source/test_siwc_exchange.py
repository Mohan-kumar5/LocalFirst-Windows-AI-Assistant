import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.parse import parse_qs, urlencode, urlsplit

from localfirst_siwc import AuthorizationAttempts, RESOURCE, SCOPES, TOKEN_ENDPOINT
from localfirst_siwc_exchange import (
    ExchangeError, ExchangeResponse, _exchange_fixture, exchange_live,
)

HOST="urn:uuid:12345678-1234-4234-8234-123456789abc"


class _Transport:
    def __init__(self,response,fail=False):
        self.response=response
        self.fail=fail
        self.requests=[]
    def send(self,request):
        self.requests.append(request)
        if self.fail:
            raise TimeoutError("synthetic transport failure")
        return self.response


class ExchangeFixtureTests(unittest.TestCase):
    def setUp(self):
        self.now=1
        self.flow=AuthorizationAttempts(HOST,clock=lambda:self.now)

    def candidate(self,slot=3):
        s=self.flow.start(slot,1455)
        q=parse_qs(urlsplit(s.authorization_url).query)
        cb=s.redirect_uri+"?"+urlencode({"state":q["state"][0],"code":"fixture-code",
                                      "client_id":"oaiapp_fixture"})
        return self.flow.accept_callback(cb)

    def payload(self,**changes):
        data=dict(id_token="fixture-id",access_token="fixture-access",refresh_token="fixture-refresh",
                  token_type="Bearer",expires_in=3600,scope=SCOPES,earliest_refresh_at=1001)
        data.update(changes)
        return data

    def response(self,status=200,body=None,**changes):
        d=dict(status=status,final_url=TOKEN_ENDPOINT,redirects=0,content_type="application/json",
               body=json.dumps(self.payload()).encode() if body is None else body)
        d.update(changes)
        return ExchangeResponse(**d)

    def call(self,c,t):
        return _exchange_fixture(c,t,wall_clock=lambda:1000)

    def test_exact_post_and_no_secret_repr(self):
        c=self.candidate()
        t=_Transport(self.response())
        out=self.call(c,t)
        self.assertEqual(out.status,"unverified_grant")
        self.assertEqual(out.grant.token_bundle.access_expires_at,4600)
        self.assertEqual(out.grant.slot,3)
        self.assertEqual(out.grant.client_id,c.client_id)
        self.assertEqual(out.grant.token_bundle.granted_scope,SCOPES)
        self.assertEqual(out.grant.earliest_refresh_at,1001)
        request=t.requests[0]
        self.assertEqual((request.url,request.method,request.content_type),
                         (TOKEN_ENDPOINT,"POST","application/x-www-form-urlencoded"))
        self.assertTrue(request.verify_tls)
        self.assertFalse(request.allow_redirects)
        self.assertEqual(request.total_timeout_seconds,10)
        self.assertEqual(request.max_response_bytes,262144)
        self.assertEqual(parse_qs(request.body.decode()),{k:[v] for k,v in dict(
                         grant_type="authorization_code",client_id=c.client_id,code=c.code,
                         code_verifier=c.verifier,redirect_uri=c.redirect_uri,resource=RESOURCE).items()})
        for secret in ("fixture-code","fixture-id","fixture-access","fixture-refresh",c.verifier,c.nonce):
            self.assertNotIn(secret,repr(out)+repr(request)+repr(t.response)+repr(out.grant))
        self.assertEqual(self.call(c,t).status,"consumed_or_expired")
        self.assertEqual(len(t.requests),1)

    def test_concurrent_candidate_exchange_once_across_transports(self):
        c=self.candidate()
        transports=[_Transport(self.response()) for _ in range(12)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda t:self.call(c,t),transports))
        self.assertEqual(sum(r.status=="unverified_grant" for r in results),1)
        self.assertEqual(sum(len(t.requests) for t in transports),1)

    def test_explicit_discard_or_preconsumed_form_no_dispatch(self):
        t=_Transport(self.response())
        c=self.candidate()
        c.discard_exchange()
        self.assertEqual(self.call(c,t).status,"consumed_or_expired")
        c=self.candidate()
        c.exchange_form()
        self.assertEqual(self.call(c,t).status,"consumed_or_expired")
        self.assertFalse(t.requests)

    def test_candidate_expires_before_dispatch(self):
        c=self.candidate()
        self.now+=60
        t=_Transport(self.response())
        self.assertEqual(self.call(c,t).status,"consumed_or_expired")
        self.assertEqual(t.requests,[])

    def test_rejects_malformed_candidate(self):
        c=self.candidate()
        for bad in (replace(c,redirect_uri="http://localhost:1455/auth/callback"),
                    replace(c,client_id="dynamic_agent_client"),replace(c,verifier="short"),
                    replace(c,exchange_deadline=None)):
            t=_Transport(self.response())
            self.assertEqual(self.call(bad,t).status,"invalid_candidate")
            self.assertFalse(t.requests)

    def test_transport_failure_consumes_code(self):
        c=self.candidate()
        t=_Transport(self.response(),fail=True)
        self.assertEqual(self.call(c,t).status,"transport_uncertain")
        self.assertEqual(self.call(c,t).status,"consumed_or_expired")
        self.assertEqual(len(t.requests),1)

    def test_status_recovery_no_retry(self):
        cases=[(400,{"error":"invalid_grant"},"fresh_authorization_required"),
               (400,{"error":"invalid_client"},"client_configuration_error"),
               (401,{},"authorization_blocked"),(403,{},"authorization_blocked"),
               (429,{},"paused_limit"),(503,{},"provider_unavailable"),
               (400,{"error":"unknown"},"exchange_rejected")]
        for status,body,expected in cases:
            c=self.candidate()
            t=_Transport(self.response(status,body=json.dumps(body).encode()))
            out=self.call(c,t)
            self.assertEqual((out.status,out.http_status),(expected,status))
            self.assertIsNone(out.grant)
            self.assertEqual(self.call(c,t).status,"consumed_or_expired")
            self.assertEqual(len(t.requests),1)

    def test_redirect_refused(self):
        for response in (self.response(302),self.response(redirects=1),
                         self.response(final_url="https://untrusted.invalid/")):
            c=self.candidate()
            self.assertEqual(self.call(c,_Transport(response)).status,"redirect_refused")

    def test_identity_only_scope_is_unverified_disabled(self):
        data=self.payload(scope="openid profile email",refresh_token=None)
        c=self.candidate()
        out=self.call(c,_Transport(self.response(body=json.dumps(data).encode())))
        self.assertEqual(out.status,"unverified_grant")
        self.assertIsNone(out.grant.token_bundle.refresh_token)
        self.assertNotIn("chatgpt.tokens.use.direct",out.grant.token_bundle.granted_scope)

    def test_invalid_scope_and_token_response_fields(self):
        cases=[dict(scope="openid openid"),dict(scope="openid unknown_scope"),
               dict(scope="openid",refresh_token="fixture-refresh"),dict(scope="resource.invoke"),
               dict(refresh_token=None),dict(expires_in=0),dict(expires_in=3601),
               dict(expires_in=True),dict(token_type="Unknown"),dict(id_token=""),
               dict(access_token="fixture\n"),dict(error="invalid_grant"),
               dict(earliest_refresh_at={"unexpected":True})]
        for change in cases:
            c=self.candidate()
            out=self.call(c,_Transport(self.response(body=json.dumps(self.payload(**change)).encode())))
            self.assertEqual(out.status,"invalid_response")
            self.assertIsNone(out.grant)

    def test_body_bounds_content_type_duplicates_and_json(self):
        for response in (self.response(body=b"x"*262145),self.response(body=b'{"scope":"a","scope":"b"}'),
                         self.response(body=b"[]"),self.response(body=b'{"expires_in":NaN}'),
                         self.response(content_type="text/html")):
            self.assertEqual(self.call(self.candidate(),_Transport(response)).status,"invalid_response")

    def test_live_transport_disabled(self):
        with self.assertRaisesRegex(ExchangeError,"not enabled"):
            exchange_live()


if __name__=="__main__":
    unittest.main()
