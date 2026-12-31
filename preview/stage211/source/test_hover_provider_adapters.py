"""Official request/response shape with synthetic keys, no actual provider IO."""
import json,threading,unittest
from unittest.mock import Mock,patch
from hover_provider_adapters import (Profile,Credential,ProviderSessions,ProviderError,_fixed_https,
                                    create_live_sessions,MAX_BODY,CLAUDE_VERSION)

BIND="1"*32
KEY="synthetic-key-not-real"
def profile(provider="claude",slot=1,model=None,binding=BIND,revision=1):
    return Profile(provider,slot,model or ("claude-sonnet-5-6" if provider=="claude" else "gemini-helium"),binding,revision)
def credential(p):return Credential(p.provider,p.slot,p.binding,p.revision,KEY)
def response(p,text="synthetic reply"):
    if p.provider=="claude":v={"type":"message","role":"assistant","model":p.model,"stop_reason":"end_turn","content":[{"type":"text","text":text}]}
    else:v={"modelVersion":p.model,"candidates":[{"finishReason":"STOP","content":{"role":"model","parts":[{"text":text}]}}]}
    return 200,"application/json",json.dumps(v).encode()

class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.store=Mock(side_effect=credential);self.transport=Mock();self.session=ProviderSessions(self.store,self.transport)
    def send(self,p,prompt="synthetic hello"):
        self.session.select(p);t=self.session.preview(prompt);self.transport.return_value=response(p)
        return self.session.send(t,approved=True,cost_ack=True)
    def test_claude_and_gemini_exact_http_shapes_and_secret_repr(self):
        for p in (profile(),profile("gemini")):
            self.assertEqual(self.send(p).status,"complete")
            req=self.transport.call_args.args[0];headers=dict(req.headers);body=json.loads(req.body)
            self.assertNotIn(KEY,repr(req));self.assertNotIn(KEY,repr(credential(p)))
            self.assertNotIn(KEY,req.path);self.assertNotIn(KEY,req.body.decode())
            if p.provider=="claude":
                self.assertEqual(req.host,"api.anthropic.com");self.assertEqual(req.path,"/v1/messages")
                self.assertEqual(headers["Authorization"],"Bearer "+KEY);self.assertEqual(headers["anthropic-version"],CLAUDE_VERSION)
                self.assertEqual(body["messages"],[{"role":"user","content":"synthetic hello"}])
                self.assertEqual(body["model"],p.model);self.assertEqual(body["max_tokens"],1024)
            else:
                self.assertEqual(req.host,"generativelanguage.googleapis.com");self.assertEqual(req.path,"/v1beta/models/gemini-helium:generateContent")
                self.assertEqual(headers["x-goog-api-key"],KEY)
                self.assertEqual(body["contents"],[{"role":"user","parts":[{"text":"synthetic hello"}]}])
                self.assertEqual(body["generationConfig"]["maxOutputTokens"],1024)
    def test_five_slots_each_separate_histories_and_model_binding(self):
        for provider in ("claude","gemini"):
            for slot in range(1,6):self.assertEqual(self.send(profile(provider,slot),provider+str(slot)).status,"complete")
        for provider in ("claude","gemini"):
            for slot in range(1,6):
                p=profile(provider,slot);self.session.select(p);self.assertEqual(self.session.history()[0],("user",provider+str(slot)))
        self.session.select(profile("claude",1,binding="2"*32,revision=2));self.assertEqual(self.session.history(),())
        self.session.select(profile("claude",1));self.assertEqual(self.session.history(),())
    def test_explicit_review_and_cost_ack_no_network_before_consent(self):
        p=profile();self.session.select(p);t=self.session.preview("synthetic")
        for a,c in ((False,True),(True,False),(1,True)):
            with self.assertRaises(ProviderError):self.session.send(t,approved=a,cost_ack=c)
        self.store.assert_not_called();self.transport.assert_not_called()
        self.session.select(profile(slot=2))
        with self.assertRaises(ProviderError):self.session.send(t,approved=True,cost_ack=True)
    def test_wrong_binding_refused_before_transport(self):
        p=profile();self.session.select(p);t=self.session.preview("synthetic");self.store.return_value=None;self.store.side_effect=None
        self.assertEqual(self.session.send(t,approved=True,cost_ack=True).status,"unavailable");self.transport.assert_not_called()
    def test_response_model_mismatch_and_refusal_no_history(self):
        p=profile();self.session.select(p)
        for raw in (response(profile(model="claude-opus-5-6")), (200,"application/json",b'{"type":"message","role":"assistant","model":"claude-sonnet-5-6","stop_reason":"max_tokens","content":[]}'), (200,"application/json",b'{"model":"x","model":"y"}')):
            t=self.session.preview("synthetic");self.transport.return_value=raw
            self.assertNotEqual(self.session.send(t,approved=True,cost_ack=True).status,"complete")
            self.assertEqual(self.session.history(),())
    def test_rate_limit_blocks_all_slots_no_fallback_and_no_retry(self):
        p=profile();self.session.select(p);t=self.session.preview("synthetic");self.transport.return_value=(429,"application/json",b"{}")
        self.assertEqual(self.session.send(t,approved=True,cost_ack=True).status,"rate-limited");self.transport.assert_called_once()
        with self.assertRaises(ProviderError):self.session.select(profile(slot=2))
        self.session.signout("claude",1)
        with self.assertRaises(ProviderError):self.session.select(p)
        self.session.select(profile("gemini"));self.transport.assert_called_once()
    def test_stale_completion_after_stop_and_parallel_refusal(self):
        p=profile();self.session.select(p);ticket=self.session.preview("synthetic");entered=threading.Event();finish=threading.Event();results=[]
        def transport(req,cancelled):
            entered.set();finish.wait(3);return response(p)
        self.transport.side_effect=transport
        th=threading.Thread(target=lambda:results.append(self.session.send(ticket,approved=True,cost_ack=True)));th.start()
        self.assertTrue(entered.wait(2));self.session.stop()
        with self.assertRaises(ProviderError):self.session.preview("next")
        finish.set();th.join(2);self.assertEqual(results[0].status,"cancelled");self.assertEqual(self.session.history(),())
    def test_no_native_vault_fail_closed(self):
        with self.assertRaisesRegex(ProviderError,"not enabled"):create_live_sessions()
    def test_invalid_profile_model_path_and_signout(self):
        for model in ("claude../../secret","https://evil","gemini-helium","claude-sonnet-5-6?key=x"):
            with self.assertRaises(ProviderError):profile(model=model)
        p=profile();self.send(p);self.session.signout("claude",1);self.session.select(p);self.assertEqual(self.session.history(),())
    def test_fixed_transport_no_redirect_proxy_or_retry_using_fake_tls(self):
        p=profile();self.send(p);req=self.transport.call_args.args[0]
        with patch("hover_provider_adapters.http.client.HTTPSConnection") as connection:
            c=connection.return_value;resp=c.getresponse.return_value;resp.status=302;resp.getheader.return_value="application/json"
            self.assertEqual(_fixed_https(req,lambda:False)[0],302)
            connection.assert_called_once();c.request.assert_called_once();c.close.assert_called_once()
        with patch("hover_provider_adapters.http.client.HTTPSConnection") as connection:
            with self.assertRaises(ProviderError):_fixed_https(req,lambda:True)
            connection.assert_not_called()
    def test_credential_in_prompt_or_response_refused(self):
        p=profile();self.session.select(p);t=self.session.preview("synthetic "+KEY)
        self.assertEqual(self.session.send(t,approved=True,cost_ack=True).status,"unavailable");self.transport.assert_not_called()
        self.transport.return_value=response(p,"echo "+KEY)
        result=self.session.send(self.session.preview("synthetic"),approved=True,cost_ack=True)
        self.assertEqual(result.status,"credential-redacted");self.assertEqual(result.text,"");self.assertEqual(self.session.history(),())
    def test_expired_or_consumed_approval(self):
        now=[0];s=ProviderSessions(self.store,self.transport,lambda:now[0]);p=profile();s.select(p)
        ticket=s.preview("synthetic");now[0]=61
        with self.assertRaises(ProviderError):s.send(ticket,approved=True,cost_ack=True)
        self.transport.assert_not_called()
        ticket=s.preview("synthetic");self.transport.return_value=response(p)
        self.assertEqual(s.send(ticket,approved=True,cost_ack=True).status,"complete")
        with self.assertRaises(ProviderError):s.send(ticket,approved=True,cost_ack=True)
        self.transport.assert_called_once()
    def test_gemini_thought_and_tool_content_no_action_or_history(self):
        p=profile("gemini");self.session.select(p)
        v={"modelVersion":p.model,"candidates":[{"finishReason":"STOP","content":{"role":"model","parts":[{"text":"private thought","thought":True},{"text":"visible"}]}}]}
        self.transport.return_value=(200,"application/json",json.dumps(v).encode())
        r=self.session.send(self.session.preview("synthetic"),approved=True,cost_ack=True);self.assertEqual(r.text,"visible")
        v["candidates"][0]["content"]["parts"].append({"functionCall":{"name":"malicious"}})
        self.transport.return_value=(200,"application/json",json.dumps(v).encode())
        self.assertEqual(self.session.send(self.session.preview("synthetic"),approved=True,cost_ack=True).status,"unsupported-content")
        self.assertEqual(len(self.session.history()),2)
