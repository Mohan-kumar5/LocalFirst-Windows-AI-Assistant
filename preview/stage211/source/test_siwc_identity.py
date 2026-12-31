import base64
import json
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

try:
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    HAVE_JOSE = True
except ImportError:
    HAVE_JOSE = False

from localfirst_siwc import ExchangeCandidate
from localfirst_siwc_identity import IdentityError, ISSUER, _verify_offline, verify_identity

CANDIDATE = ExchangeCandidate(3, "oaiapp_fixture", "http://127.0.0.1:1455/auth/callback",
                              "synthetic-code", "synthetic-verifier", "synthetic-nonce")
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"


class DependencyGateTests(unittest.TestCase):
    def test_unpatched_version_refused_before_verification(self):
        with patch("localfirst_siwc_identity.version", side_effect=["2.13.0", "50.0.0"]):
            with self.assertRaisesRegex(IdentityError, "security update"):
                verify_identity(CANDIDATE, "synthetic", issuer_jwks_json=b"{}", granted_scope=SCOPE)


    def test_old_crypto_or_unknown_future_version_refused(self):
        for versions in (["2.15.1","50.0.0"], ["9.0.0","51.0.1"]):
            with patch("localfirst_siwc_identity.version", side_effect=versions):
                with self.assertRaises(IdentityError):
                    verify_identity(CANDIDATE, "synthetic", issuer_jwks_json=b"{}", granted_scope=SCOPE)


@unittest.skipUnless(HAVE_JOSE, "optional JOSE dependency not installed")
class SyntheticIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        cls.jwk.update(kid="fixture-key", alg="RS256", use="sig")

    def claims(self, **changes):
        now = int(time.time())
        data = dict(iss=ISSUER, aud=CANDIDATE.client_id, sub="fixture-subject",
                    iat=now-1, exp=now+300, nonce=CANDIDATE.nonce, email="fixture@example.invalid",
                    email_verified=True)
        data.update(changes)
        return data

    def token(self, claims=None, headers=None, key=None, algorithm="RS256"):
        return jwt.encode(claims if claims is not None else self.claims(),
                          key or self.key, algorithm=algorithm, headers=headers or {"kid":"fixture-key"})

    def verify(self, token=None, keys=None, scope=SCOPE, candidate=CANDIDATE, expected=None):
        return _verify_offline(candidate, token if token is not None else self.token(),
                               json.dumps({"keys":[self.jwk] if keys is None else keys}).encode(),
                               scope, expected)

    def test_signed_claims_and_exact_scope(self):
        r = self.verify()
        self.assertEqual((r.slot,r.client_id,r.subject,r.email), (3,CANDIDATE.client_id,
                         "fixture-subject","fixture@example.invalid"))
        self.assertTrue(r.plan_scope_granted)
        self.assertNotIn(r.email,repr(r))
        self.assertNotIn(r.subject,repr(r))
        for scope in ("", "openid profile email", "resource.invoke", "chatgpt.tokens.use.direct",
                      "resource.invoke chatgpt.tokens.use.direct.extra"):
            self.assertFalse(self.verify(scope=scope).plan_scope_granted)

    def test_callback_claimed_scope_or_unverified_email_not_trusted(self):
        c = self.claims(email_verified=False, scope=SCOPE)
        r = self.verify(self.token(c), scope="openid")
        self.assertIsNone(r.email)
        self.assertFalse(r.plan_scope_granted)
        for v in ("true", 1, None):
            self.assertIsNone(self.verify(self.token(self.claims(email_verified=v))).email)

    def test_signature_wrong_key_and_tamper(self):
        for t in (self.token(key=self.other), self.token().rsplit(".",1)[0]+".AAAA"):
            with self.assertRaises(IdentityError):
                self.verify(t)

    def test_no_algorithm_confusion(self):
        for t in (self.token(key="fixture-hmac-secret-32-bytes-xxxx", algorithm="HS256"),
                  jwt.encode(self.claims(), key="", algorithm="none", headers={"kid":"fixture-key"})):
            with self.assertRaises(IdentityError):
                self.verify(t)

    def test_issuer_audience_nonce_subject_and_date(self):
        now = int(time.time())
        cases = [dict(iss="https://untrusted.invalid"),dict(aud="oaiapp_other"),
                 dict(nonce="other"),dict(sub=""),dict(sub=2),dict(sub="\ud800"),dict(nonce="\ud800"),dict(exp=now-60,iat=now-120),
                 dict(iat=now+100),dict(exp=now+10,iat=now+20),dict(exp=str(now+300)),
                 dict(iat=True),dict(nbf=now+100),dict(sid="")]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(IdentityError):
                self.verify(self.token(self.claims(**changes)))
        for name in ("iss","aud","sub","iat","exp","nonce"):
            c=self.claims();del c[name]
            with self.assertRaises(IdentityError):
                self.verify(self.token(c))

    def test_returning_identity_isolation(self):
        c = replace(CANDIDATE, returning=True)
        self.assertEqual(self.verify(candidate=c, expected="fixture-subject").subject,"fixture-subject")
        for expected in (None, "another-subject"):
            with self.assertRaises(IdentityError):
                self.verify(candidate=c, expected=expected)
        with self.assertRaises(IdentityError):
            self.verify(candidate=CANDIDATE, expected="fixture-subject")

    def test_authorized_party_multi_audience(self):
        audiences=[CANDIDATE.client_id,"oaiapp_other"]
        self.verify(self.token(self.claims(aud=audiences,azp=CANDIDATE.client_id)))
        for c in (self.claims(aud=audiences),self.claims(aud=audiences,azp="other"),
                  self.claims(azp="other"),self.claims(aud=[CANDIDATE.client_id]*2)):
            with self.assertRaises(IdentityError):
                self.verify(self.token(c))

    def test_key_selection_rejects_invalid_public_keys(self):
        cases=[[],[dict(self.jwk,kid="unknown")],[self.jwk,self.jwk],
               [dict(self.jwk,kty="oct")],[dict(self.jwk,alg="HS256")],
               [dict(self.jwk,use="enc")],[dict(self.jwk,key_ops=["sign"])],
               [dict(self.jwk,d="AAAA")],[dict(self.jwk,n="AA")],[dict(self.jwk,e="Ag")]]
        for keys in cases:
            with self.assertRaises(IdentityError):
                self.verify(keys=keys)
        self.verify(keys=[dict(self.jwk,kid="different"),self.jwk])

    def test_untrusted_header_key_material_never_used(self):
        for name,value in (("jku","https://untrusted.invalid"),("x5u","https://untrusted.invalid"),
                           ("jwk",self.jwk),("x5c",["fixture"]),("crit",["fixture"])):
            with self.assertRaises(IdentityError):
                self.verify(self.token(headers={"kid":"fixture-key",name:value}))
        with self.assertRaises(IdentityError):
            self.verify(self.token(headers={"kid":"other"}))

    def test_bounds_invalid_json_and_duplicate_fields(self):
        for token in ("", "x"*65537, "not-a-jwt", "e30.e30.AA", "e30=.e30.AA"):
            with self.assertRaises(IdentityError):
                self.verify(token)
        enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip("=")
        for raw in (b'{"alg":"RS256","alg":"RS256","kid":"fixture-key"}',
                    b'{"alg":"RS256","kid":"fixture-key","deep":'+b'['*2000+b'0'+b']'*2000+b'}'):
            with self.assertRaises(IdentityError):
                self.verify(enc(raw)+".e30.AA")
        for keys in (b'{"keys":[],"keys":[]}',b" "*262145,b"[]"):
            with self.assertRaises(IdentityError):
                _verify_offline(CANDIDATE,self.token(),keys,SCOPE)
        for scope in ("openid  email","openid\nemail","x"*4097):
            with self.assertRaises(IdentityError):
                self.verify(scope=scope)

    def test_public_gate_passes_only_when_dependency_reviewed_fixture(self):
        with patch("localfirst_siwc_identity.version", side_effect=["2.15.1", "51.0.1"]):
            self.assertTrue(verify_identity(CANDIDATE,self.token(),
                issuer_jwks_json=json.dumps({"keys":[self.jwk]}).encode(),
                granted_scope=SCOPE).plan_scope_granted)


if __name__=="__main__":
    unittest.main()
