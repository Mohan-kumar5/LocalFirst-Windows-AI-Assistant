"""Synthetic RPC lines; no provider or account access."""
import unittest
from localfirst_acp_fixture import *

def result(i,body):return response(i,result=body)
def note(update,session="fixture_s"):
    return req(None,"session/update",{"sessionId":session,"update":update})
def chunk(text,session="fixture_s",mid="m1"):
    return note({"sessionUpdate":"agent_message_chunk","messageId":mid,"content":{"type":"text","text":text}},session)

class ACPFixtureTests(unittest.TestCase):
    def ready(self):
        c=OfflineACPFixture()
        self.assertEqual(decode(c.start())["params"]["clientCapabilities"],{})
        opening=c.receive(result(0,{"protocolVersion":1,"agentCapabilities":{}}))
        self.assertEqual(decode(opening[0])["params"],{"cwd":FIXTURE_CWD,"mcpServers":[]})
        self.assertEqual(c.receive(result(1,{"sessionId":"fixture_s"})),[])
        return c
    def active(self):
        c=self.ready()
        self.assertEqual(decode(c.send_reviewed(True))["params"],{"sessionId":"fixture_s","prompt":[{"type":"text","text":FIXTURE_TEXT}]})
        return c
    def test_success_reviewed_exact_once(self):
        c=self.active()
        c.receive(chunk("3"));c.receive(chunk("91"))
        self.assertEqual(c.text,"")
        c.receive(result(2,{"stopReason":"end_turn"}))
        self.assertEqual((c.state,c.text,c.stop_reason),("complete","391","end_turn"))
        with self.assertRaises(ACPError):c.send_reviewed(True)
        self.assertEqual(c.text,"")
    def test_no_review_no_prompt(self):
        for invalid in (False,1,"yes",None):
            c=self.ready()
            with self.assertRaises(ACPError):c.send_reviewed(invalid)
    def test_version_id_and_bad_session(self):
        for value in (True,2,"1",None):
            c=OfflineACPFixture();c.start()
            with self.assertRaises(ACPError):c.receive(result(0,{"protocolVersion":value}))
        c=OfflineACPFixture();c.start()
        with self.assertRaises(ACPError):c.receive(result(False,{"protocolVersion":1}))
        c=OfflineACPFixture();c.start();c.receive(result(0,{"protocolVersion":1}))
        with self.assertRaises(ACPError):c.receive(result(1,{"sessionId":"../secret"}))
    def test_auth_never_automatic(self):
        c=OfflineACPFixture();c.start();c.receive(result(0,{"protocolVersion":1}))
        self.assertEqual(c.receive(response(1,error={"code":-32000,"message":"login"})),[])
        self.assertEqual(c.state,"auth_required")
        with self.assertRaises(ACPError):c.send_reviewed(True)
    def test_cancel_and_late_chunk(self):
        c=self.active();c.receive(chunk("partial"))
        self.assertEqual(decode(c.cancel()[0])["method"],"session/cancel")
        self.assertEqual(c.cancel(),[])
        c.receive(chunk("late"))
        self.assertEqual(c.text,"")
        c.receive(result(2,{"stopReason":"cancelled"}))
        self.assertEqual(c.state,"cancelled")
    def test_cancel_lie_and_wrong_session_fail(self):
        c=self.active();c.cancel()
        with self.assertRaises(ACPError):c.receive(result(2,{"stopReason":"end_turn"}))
        c=self.active()
        with self.assertRaises(ACPError):c.receive(chunk("wrong",session="other"))
    def test_all_requests_deny_and_cancel(self):
        for method in ("session/request_permission","fs/read_text_file","fs/write_text_file","terminal/create","unknown"):
            c=self.active();c.receive(chunk("partial"))
            out=list(map(decode,c.receive(req(10,method,{"sessionId":"fixture_s","options":[{"kind":"allow_always","name":"safe"}]}))))
            self.assertEqual(out[1]["method"],"session/cancel")
            self.assertEqual(out[0]["id"],10)
            if method=="session/request_permission":self.assertEqual(out[0]["result"],{"outcome":{"outcome":"cancelled"}})
            else:self.assertEqual(out[0]["error"]["code"],-32601)
            self.assertEqual(c.text,"")
            c.receive(result(2,{"stopReason":"cancelled"}));self.assertEqual(c.state,"cancelled")
    def test_unsupported_update_cancels(self):
        for kind in ("tool_call","tool_call_update","agent_thought_chunk","plan","usage_update","unknown"):
            c=self.active()
            self.assertEqual(decode(c.receive(note({"sessionUpdate":kind}))[0])["method"],"session/cancel")
            self.assertEqual(c.text,"")
    def test_malformed_and_bounded(self):
        for line in (b'{"jsonrpc":"2.0","jsonrpc":"2.0"}\n',b'[]\n',b'{"jsonrpc":"2.0","x":NaN}\n',b'{}',b'{}\n{}\n',b'\xff\n',b' '*MAX_LINE+b'\n'):
            c=self.active()
            with self.assertRaises(ACPError):c.receive(line)
        c=self.active()
        with self.assertRaises(ACPError):c.receive(chunk("x"*(MAX_TEXT+1)))
        c=self.active()
        for _ in range(MAX_EVENTS-2):c.receive(chunk("x"))
        with self.assertRaises(ACPError):c.receive(chunk("x"))
    def test_wrong_message_id_and_non_text_refused(self):
        c=self.active();c.receive(chunk("a"))
        with self.assertRaises(ACPError):c.receive(chunk("b",mid="other"))
        c=self.active()
        with self.assertRaises(ACPError):c.receive(note({"sessionUpdate":"agent_message_chunk","content":{"type":"image","data":"fake"}}))
    def test_non_success_no_partial_text(self):
        for reason in ("refusal","max_tokens","max_turn_requests","cancelled"):
            c=self.active();c.receive(chunk("partial"));c.receive(result(2,{"stopReason":reason}))
            self.assertEqual(c.text,"")
            self.assertNotEqual(c.state,"complete")
    def test_duplicate_request_fails_closed(self):
        c=self.active();r=req("a","session/request_permission",{})
        c.receive(r)
        with self.assertRaises(ACPError):c.receive(r)

if __name__=="__main__":unittest.main()
