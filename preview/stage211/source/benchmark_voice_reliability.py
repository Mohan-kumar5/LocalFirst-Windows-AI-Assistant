"""Local-only evaluation of an authorized recording or supplied transcript."""
import argparse
import base64
import json
import statistics
from pathlib import Path
from localfirst_speech import LocalSpeech, SpeechError, MAX_WAV
from voice_reliability import score, VoiceCheckError


def read_small(path, limit):
    with path.open("rb") as stream:
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise VoiceCheckError("Input file exceeds benchmark size limit")
    return raw


def evaluate(reference, rules, *, transcript=None, encoded=None,
             language="auto", runs=1, engine=None):
    score(reference, reference, rules)  # validate before accessing audio
    if (transcript is None) == (encoded is None):
        raise VoiceCheckError("Supply exactly one recording or transcript")
    if not 1 <= runs <= 5 or (transcript is not None and runs != 1):
        raise VoiceCheckError("Choose 1–5 audio runs or one transcript-only run")
    results = []
    if transcript is not None:
        results.append(score(reference, transcript, rules))
    else:
        engine = engine or LocalSpeech()
        for i in range(runs):
            try:
                result = engine.transcribe(encoded, language, True)
                results.append({"run": i+1, "latency_ms": result["latency_ms"],
                                **score(reference, result["text"], rules)})
            except (SpeechError, VoiceCheckError):
                results.append({"run": i+1, "recognition_failed": True,
                                "phrase_checks_passed": False})
    latencies = [r["latency_ms"] for r in results if "latency_ms" in r]
    return {"mode": "transcript_only_not_asr" if encoded is None else "local_recording_asr",
            "language": language if encoded is not None else None,
            "runs": results, "passed_runs": sum(r["phrase_checks_passed"] for r in results),
            "failed_runs": sum(not r["phrase_checks_passed"] for r in results),
            "median_successful_latency_ms": statistics.median(latencies) if latencies else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--wav", type=Path, help="Authorized canonical 16kHz mono PCM WAV")
    src.add_argument("--transcript", type=Path, help="Text-only scorer; not real speech accuracy")
    parser.add_argument("--lang", choices=["en-IN", "en-US", "ta-IN", "auto"], default="auto")
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    try:
        reference = read_small(args.reference, 16000).decode("utf-8-sig")
        rules = json.loads(read_small(args.rules, 32000).decode("utf-8-sig"))
        transcript = read_small(args.transcript, 16000).decode("utf-8-sig") if args.transcript else None
        encoded = base64.b64encode(read_small(args.wav, MAX_WAV)).decode("ascii") if args.wav else None
        print(json.dumps(evaluate(reference, rules, transcript=transcript, encoded=encoded,
                                  language=args.lang, runs=args.runs), indent=2))
    except (OSError, UnicodeError, ValueError):
        # Never print private path/content in an error/benchmark report.
        parser.exit(2, "Invalid input, rules, or recording; check the benchmark requirements.\n")


if __name__ == "__main__":
    main()
