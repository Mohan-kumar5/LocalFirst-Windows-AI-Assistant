"""Offline, phrase-level dictation evaluation. Not an intent parser or executor."""
import unicodedata

from benchmark_speech import distance


class VoiceCheckError(ValueError):
    pass


def tokens(text, *, case_sensitive=False):
    """Retain Tamil combining marks, signed decimals, contractions and units."""
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise VoiceCheckError("Expected nonempty transcript of at most 4000 characters")
    source = unicodedata.normalize("NFC", text).replace("’", "'").replace("−", "-")
    if not case_sensitive:
        source = unicodedata.normalize("NFC", source.casefold())
    items = []
    word = ""
    for i, ch in enumerate(source):
        previous = source[i-1] if i else ""
        following = source[i+1] if i+1 < len(source) else ""
        signed = ch in "+-" and following.isdecimal() and not word
        decimal = ch == "." and previous.isdecimal() and following.isdecimal()
        apostrophe = ch == "'" and previous.isalpha() and following.isalpha()
        if unicodedata.category(ch)[0] in "LMN" or decimal or apostrophe or signed:
            word += ch
        else:
            if word:
                items.append(word)
                word = ""
            if ch in "%°":
                items.append(ch)
    if word:
        items.append(word)
    if not items or len(items) > 512:
        raise VoiceCheckError("Expected 1–512 transcript tokens")
    return tuple(items)


def contains(sequence, phrase):
    return any(sequence[i:i+len(phrase)] == phrase
               for i in range(len(sequence)-len(phrase)+1))


def _compile_rules(spec):
    if not isinstance(spec, dict) or not {"required", "forbidden"} <= set(spec) <= {"required", "forbidden", "case_sensitive"}:
        raise VoiceCheckError("Rules need required and forbidden lists, with optional case_sensitive")
    required, forbidden = spec["required"], spec["forbidden"]
    case_sensitive = spec.get("case_sensitive", False)
    if type(case_sensitive) is not bool:
        raise VoiceCheckError("case_sensitive must be a boolean")
    if not isinstance(required, list) or not 1 <= len(required) <= 20:
        raise VoiceCheckError("Choose 1–20 required phrase groups")
    if not isinstance(forbidden, list) or len(forbidden) > 20:
        raise VoiceCheckError("Choose at most 20 forbidden phrases")
    def group(values, limit=10):
        if not isinstance(values, list) or not 1 <= len(values) <= limit:
            raise VoiceCheckError("Invalid phrase group size")
        result = tuple(tokens(value, case_sensitive=case_sensitive) for value in values)
        if any(len(p) > 20 for p in result) or len(set(result)) != len(result):
            raise VoiceCheckError("Phrases must be distinct and at most 20 tokens")
        return result
    return tuple(group(g) for g in required), group(forbidden, 20) if forbidden else (), case_sensitive


def _check(sequence, required, forbidden):
    missing = [i+1 for i, group in enumerate(required)
               if not any(contains(sequence, p) for p in group)]
    unexpected = [i+1 for i, phrase in enumerate(forbidden) if contains(sequence, phrase)]
    return missing, unexpected


def score(reference, transcript, spec):
    """Return only counts and numbered rule failures, never the text or phrases."""
    required, forbidden, case_sensitive = _compile_rules(spec)
    ref = tokens(reference, case_sensitive=case_sensitive)
    actual = tokens(transcript, case_sensitive=case_sensitive)
    if any(_check(ref, required, forbidden)):
        raise VoiceCheckError("Reference fails its own phrase checks")
    missing, unexpected = _check(actual, required, forbidden)
    chars_ref, chars_actual = "".join(ref), "".join(actual)
    return {"phrase_checks_passed": not (missing or unexpected),
            "case_sensitive": case_sensitive, "required_groups": len(required), "missing_groups": missing,
            "forbidden_phrases": len(forbidden), "unexpected_phrases": unexpected,
            "word_error_rate": round(distance(ref, actual)/len(ref), 4),
            "codepoint_character_error_rate": round(distance(chars_ref, chars_actual)/len(chars_ref), 4)}
