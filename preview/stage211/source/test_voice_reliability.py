import json
import unittest
from benchmark_voice_reliability import evaluate
from localfirst_speech import SpeechError
from voice_reliability import score, tokens, VoiceCheckError

REF = "இந்த file-ஐ open பண்ணாதே, 3.5 ampere"
RULES = {"required": [["file"], ["open"], ["பண்ணாதே"], ["3.5"], ["ampere", "A"]],
         "forbidden": ["பண்ணு", "35", "-3.5"]}


class VoiceReliabilityTests(unittest.TestCase):
    def test_exact(self):
        self.assertTrue(score(REF, REF, RULES)["phrase_checks_passed"])

    def test_tamil_negation_changes(self):
        result = score(REF, REF.replace("பண்ணாதே", "பண்ணு"), RULES)
        self.assertEqual(result["missing_groups"], [3])
        self.assertEqual(result["unexpected_phrases"], [1])

    def test_decimal_loss(self):
        result = score(REF, REF.replace("3.5", "35"), RULES)
        self.assertEqual(result["missing_groups"], [4])
        self.assertEqual(result["unexpected_phrases"], [2])

    def test_sign(self):
        result = score(REF, REF.replace("3.5", "-3.5"), RULES)
        self.assertEqual(result["missing_groups"], [4])
        self.assertEqual(result["unexpected_phrases"], [3])

    def test_no_partial_numeric_match(self):
        self.assertFalse(score(REF, REF.replace("3.5", "13.5"), RULES)["phrase_checks_passed"])

    def test_unit_alternative(self):
        self.assertTrue(score(REF, REF.replace("ampere", "A"), RULES)["phrase_checks_passed"])

    def test_contraction_and_units(self):
        self.assertEqual(tokens("Don’t open; −2.5 A, 20%, 30°"), ("don't","open","-2.5","a","20","%","30","°"))

    def test_exact_phrase_not_subsequence(self):
        spec = {"required":[["don't open"]], "forbidden":[]}
        self.assertFalse(score("don't open", "don't ever open", spec)["phrase_checks_passed"])

    def test_case_sensitive_engineering_units(self):
        rules = {"required": [["5 mW"]], "forbidden": ["5 MW"], "case_sensitive": True}
        self.assertFalse(score("5 mW", "5 MW", rules)["phrase_checks_passed"])
        self.assertTrue(score("5 mW", "5 mW", rules)["phrase_checks_passed"])

    def test_twenty_forbidden_phrases(self):
        rules = {"required": [["safe"]], "forbidden": [str(i) for i in range(20)]}
        self.assertEqual(score("safe", "safe 19", rules)["unexpected_phrases"], [20])

    def test_bad_reference(self):
        with self.assertRaises(VoiceCheckError):
            score("open", "open", RULES)

    def test_invalid_rules_and_limits(self):
        for rules in [{}, {"required":[], "forbidden":[]}, {"required":[["file", "file"]], "forbidden":[]},
                      {"required":[["file"]], "forbidden":"open"}]:
            with self.subTest(rules=rules), self.assertRaises(VoiceCheckError):
                score(REF, REF, rules)
        with self.assertRaises(VoiceCheckError):
            tokens("x "*513)

    def test_text_only_redacted(self):
        res = evaluate(REF, RULES, transcript=REF)
        self.assertEqual(res["mode"], "transcript_only_not_asr")
        self.assertEqual(res["passed_runs"], 1)
        self.assertNotIn("file", json.dumps(res))
        self.assertIsNone(res["median_successful_latency_ms"])

    def test_mock_recognition_failure_counts(self):
        class Mock:
            calls = 0
            def transcribe(self, encoded, lang, consent):
                self.calls += 1
                if self.calls == 2: raise SpeechError("private failure")
                return {"text": REF, "latency_ms": 125}
        res = evaluate(REF, RULES, encoded="fixture", runs=2, engine=Mock())
        self.assertEqual((res["passed_runs"], res["failed_runs"]), (1, 1))
        self.assertEqual(res["median_successful_latency_ms"], 125)
        self.assertNotIn("private", json.dumps(res))

    def test_invalid_source_and_runs(self):
        with self.assertRaises(VoiceCheckError):
            evaluate(REF, RULES, transcript=REF, encoded="fixture")
        with self.assertRaises(VoiceCheckError):
            evaluate(REF, RULES, transcript=REF, runs=2)


if __name__ == "__main__":
    unittest.main()
