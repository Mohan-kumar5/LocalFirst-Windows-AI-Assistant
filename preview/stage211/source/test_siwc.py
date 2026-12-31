import base64
import hashlib
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

from localfirst_siwc import (
    APP_NAME, AUTHORIZE, RESOURCE, SCOPES, AuthorizationAttempts, AuthorizationError,
)

HOST = "urn:uuid:12345678-1234-4234-8234-123456789abc"
ISSUED = "oaiapp_synthetic123"


class AuthorizationAttemptTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.flow = AuthorizationAttempts(HOST, ttl_seconds=5, clock=lambda: self.now)

    def start(self, slot=1, port=1455, **kwargs):
        start = self.flow.start(slot, port, **kwargs)
        query = {k: v[0] for k, v in parse_qs(urlsplit(start.authorization_url).query).items()}
        return start, query

    def callback(self, start, q, **overrides):
        fields = dict(state=q["state"], code="fixture-code", client_id=ISSUED)
        fields.update(overrides)
        return start.redirect_uri + "?" + urlencode(fields)

    def test_exact_protocol_request_and_exchange(self):
        s, q = self.start(3)
        self.assertTrue(s.authorization_url.startswith(AUTHORIZE + "?"))
        self.assertEqual(q["redirect_uri"], "http://127.0.0.1:1455/auth/callback")
        self.assertEqual(q["client_id"], "dynamic_agent_client")
        self.assertEqual(q["agent_name_hint"], APP_NAME)
        self.assertEqual(q["ext_agent_host_id"], HOST)
        self.assertEqual(q["scope"], SCOPES)
        self.assertEqual(q["resource"], RESOURCE)
        self.assertEqual(q["response_type"], "code")
        self.assertEqual(q["code_challenge_method"], "S256")
        e = self.flow.accept_callback(self.callback(s, q, scope="untrusted"))
        self.assertEqual(e.slot, 3)
        self.assertFalse(e.returning)
        self.assertEqual(e.nonce, q["nonce"])
        expected = base64.urlsafe_b64encode(hashlib.sha256(e.verifier.encode()).digest()).decode().rstrip("=")
        self.assertEqual(q["code_challenge"], expected)
        self.assertEqual(e.exchange_form(), {"grant_type":"authorization_code", "client_id":ISSUED,
                          "code":"fixture-code", "code_verifier":e.verifier, "redirect_uri":s.redirect_uri,
                          "resource":RESOURCE})
        for secret in (q["state"], q["nonce"], e.code, e.verifier):
            self.assertNotIn(secret, repr(e) + repr(s) + repr(self.flow))

    def test_distinct_fresh_attempts_and_manual_slots(self):
        starts = [self.start(1)]
        self.assertTrue(self.flow.cancel(1))
        starts.append(self.start(5))
        self.assertEqual(starts[-1][0].slot, 5)
        for key in ("state", "nonce", "code_challenge"):
            self.assertNotEqual(starts[0][1][key], starts[1][1][key])
        self.assertEqual(starts[0][1]["ext_agent_host_id"], starts[1][1]["ext_agent_host_id"])

    def test_second_attempt_refused_and_wrong_slot_cannot_cancel(self):
        self.start(2)
        with self.assertRaises(AuthorizationError):
            self.start(3)
        self.assertFalse(self.flow.cancel(3))
        self.assertTrue(self.flow.cancel(2))
        self.assertFalse(self.flow.cancel(2))
        self.start(3)

    def test_wrong_exact_callback_rejected(self):
        s, q = self.start()
        path = self.callback(s, q)
        for wrong in ("localhost", "127.0.0.2", "127.0.0.1:1456", "127.0.0.1@evil.test"):
            with self.subTest(wrong=wrong), self.assertRaises(AuthorizationError):
                self.flow.accept_callback(path.replace("127.0.0.1:1455", wrong))
        for wrong in ("/callback", "/auth/callback/", "/auth/%63allback"):
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(path.replace("/auth/callback", wrong))
        for malformed in (path.replace("http:", "https:"), path+"#fragment", path+"\n", path+" "):
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(malformed)
        self.flow.accept_callback(path)

    def test_state_mismatch_and_duplicate_rejected(self):
        s, q = self.start()
        path = self.callback(s, q)
        for bad in (self.callback(s, q, state="wrong"), s.redirect_uri+"?code=x",
                    path+"&state="+q["state"], path+"&code=other", path+"&client_id=other",
                    path+"&scope=x&scope=y", path+"&bad=%ZZ", path+"&bad=%ff"):
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(bad)
        self.flow.accept_callback(path)

    def test_new_registration_requires_issued_id(self):
        for bad in ("", "dynamic_agent_client", "oaiapp_", "oaiapp_test space"):
            s, q = self.start()
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(self.callback(s, q, client_id=bad))
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(self.callback(s, q))
        s, q = self.start()
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(s.redirect_uri+"?"+urlencode({"state":q["state"],"code":"fixture-code"}))

    def test_returning_client_matches_or_omitted(self):
        s, q = self.start(4, saved_client_id=ISSUED)
        self.assertEqual(q["client_id"], ISSUED)
        self.assertNotIn("agent_name_hint", q)
        e = self.flow.accept_callback(s.redirect_uri+"?"+urlencode({"state":q["state"],"code":"fixture-code"}))
        self.assertTrue(e.returning)
        self.assertEqual(e.client_id, ISSUED)
        s, q = self.start(4, saved_client_id=ISSUED)
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(self.callback(s, q, client_id="oaiapp_wrong"))
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(self.callback(s, q))

    def test_callback_scope_cannot_enable_inference(self):
        s, q = self.start(2)
        e = self.flow.accept_callback(self.callback(s, q, scope=SCOPES))
        self.assertFalse(hasattr(e, "scopes"))
        self.assertFalse(hasattr(e, "authorized"))
        self.assertFalse(hasattr(e, "access_token"))
        self.assertNotIn("scope", e.exchange_form())

    def test_returning_explicit_matching_client(self):
        s, q = self.start(5, saved_client_id=ISSUED)
        e = self.flow.accept_callback(self.callback(s, q))
        self.assertEqual(e.slot, 5)
        self.assertTrue(e.returning)
        self.assertEqual(e.client_id, ISSUED)

    def test_denied_error_and_missing_code_fail_closed(self):
        for changes in ({"error":"access_denied"}, {"error":"server_error"}, {"code":""},
                        {"code":"\n"}, {"error_description":"fixture-secret"}, {"unknown":"x"}):
            s, q = self.start()
            with self.assertRaises(AuthorizationError) as cm:
                self.flow.accept_callback(self.callback(s, q, **changes))
            self.assertNotIn("fixture-secret", str(cm.exception))
            with self.assertRaises(AuthorizationError):
                self.flow.accept_callback(self.callback(s, q))

    def test_expiry_and_cancel_invalidate_callback(self):
        s, q = self.start()
        self.now += 5
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(self.callback(s, q))
        s2, q2 = self.start()
        self.assertTrue(self.flow.cancel(1))
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(self.callback(s2, q2))
        s3, q3 = self.start()
        with self.assertRaises(AuthorizationError):
            self.flow.accept_callback(self.callback(s2, q2))
        self.flow.accept_callback(self.callback(s3, q3))

    def test_concurrent_replay_yields_only_one_candidate(self):
        s, q = self.start()
        cb = self.callback(s, q)
        def run(_):
            try:
                self.flow.accept_callback(cb)
                return True
            except AuthorizationError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(run, range(16))), 1)

    def test_invalid_configuration(self):
        for host in ("", "urn:uuid:12345678-1234-1234-8234-123456789abc", HOST.upper(), None):
            with self.assertRaises(AuthorizationError):
                AuthorizationAttempts(host)
        for ttl in (0, -1, 601, True):
            with self.assertRaises(AuthorizationError):
                AuthorizationAttempts(HOST, ttl_seconds=ttl)
        for slot in (0, 6, True, "1"):
            with self.assertRaises(AuthorizationError):
                self.start(slot)
        for port in (0, 80, 65536, True, "1455"):
            with self.assertRaises(AuthorizationError):
                self.start(port=port)
        with self.assertRaises(AuthorizationError):
            self.start(saved_client_id="dynamic_agent_client")


if __name__ == "__main__":
    unittest.main()
