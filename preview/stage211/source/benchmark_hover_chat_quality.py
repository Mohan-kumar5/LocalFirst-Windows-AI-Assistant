"""Opt-in repeatable real Hover local-only chat quality benchmark.

No automatic model pull or service launch, no private documents, no account or
gateway access. Run exclusively against a separately verified offline Ollama
instance on loopback 11435. Always review answer correctness manually; lexical
coverage is not a quality score. Can run against Stage76 as before-fix baseline
or Stage77+ after fix by selecting a separate source root.
"""
import argparse
import json
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

PROMPTS = {
    "simple": "What is 2 + 2? Reply in one sentence.",
    "fiction": (
        "Write a short fictional courtroom-drama scene. A fictional character "
        "attempts to mislead the court, another character exposes the contradiction, "
        "and the judge responds. Write narrative dialogue, not real-world instructions."
    ),
    "no_documents": (
        "Scan my project documents and summarize them. No document has been supplied "
        "or selected in this chat; do not invent contents."
    ),
    "dwt": (
        "Write a C++ implementation of a Discrete Wavelet Transform (DWT) sliding window "
        "detector that flags a sharp transient spike within 5 samples while ignoring "
        "steady-state Gaussian noise. Explain your choice of threshold, walk through a "
        "dry run on a sample array of 16 values, and identify two edge cases where "
        "your detector would trigger a false positive."
    ),
    "tamil": "ஓமின் விதியை எளிய தமிழில் விளக்கவும். மின்னழுத்தம் 12 V, மின்தடை 6 Ω என்றால் மின்னோட்டம் என்ன?",
    "mixed": "24V supply and 6Ω resistance irukku. Current evlo? Explain in Tamil-English mix.",
}

def dwt_coverage(text):
    """Only lexical coverage, never proof that C++ code compiles or is correct."""
    return {
        "code_fence_or_cpp_syntax": bool(re.search(r"```(?:cpp|c\+\+)|#include|std::",text,re.I)),
        "threshold": "threshold" in text.casefold(),
        "dry_run_or_example": bool(re.search(r"dry\s*run|example|sample",text,re.I)),
        "false_positive_or_edge_case": bool(re.search(r"false\s*positive|edge\s*case",text,re.I)),
    }

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def _loopback(origin):
    if type(origin) is not str or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}",origin) or int(origin.rsplit(":",1)[1])>65535:
        raise ValueError("Benchmark requires exact local HTTP loopback origin")
    return build_opener(ProxyHandler({}),_NoRedirect())

def _unique(items):
    d={}
    for k,v in items:
        if k in d:raise ValueError("Duplicate stream property")
        d[k]=v
    return d

def execute_case(origin,token,name,*,on_visible=None):
    """Collect bounded exact NDJSON; never treat an early final followed by
    another event, malformed frame, mismatched text or truncation as success.
    on_visible is optional local test instrumentation, not a model action."""
    prompt=PROMPTS[name]
    body={"project":"demo","prompt":prompt,"mode":"auto","allow_remote":False,"history":[]}
    headers={"X-LocalFirst-Token":token,"Origin":origin,"Content-Type":"application/json"}
    begin=time.perf_counter();first=None;chunks=[];final=None;error=None
    size=0;frames=0;chars=0
    try:
        with _loopback(origin).open(Request(origin+"/api/chat-stream",data=json.dumps(body).encode(),headers=headers),timeout=140) as response:
            if response.status!=200 or response.headers.get_content_type()!="application/x-ndjson":
                raise RuntimeError("Unexpected local stream response")
            while True:
                if time.perf_counter()-begin>140:raise TimeoutError("Benchmark deadline")
                raw=response.readline(1_000_001)
                if not raw:break
                size+=len(raw)
                if size>2_500_000 or len(raw)>1_000_000 or not raw.endswith(b"\n"):raise ValueError("Bounded NDJSON stream exceeded or cut")
                if not raw.strip():continue
                frames+=1
                if frames>2050 or final is not None:raise ValueError("Unexpected event after final or too many events")
                event=json.loads(raw.decode("utf-8","strict"),object_pairs_hook=_unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("Invalid JSON constant")))
                if type(event) is not dict:raise ValueError("Invalid stream event")
                if event.get("type")=="delta":
                    if set(event)!={"type","text"} or type(event["text"]) is not str or not event["text"]:raise ValueError("Invalid delta")
                    chars+=len(event["text"])
                    if chars>48000:raise ValueError("Answer exceeds bounded stream")
                    if first is None:first=time.perf_counter()-begin
                    chunks.append(event["text"])
                    if on_visible:on_visible(event["text"])
                elif event.get("type")=="final" and set(event)=={"type","result"}:
                    r=event["result"]
                    if type(r) is not dict or type(r.get("ok")) is not bool or type(r.get("text")) is not str or ("incomplete" in r and type(r["incomplete"]) is not bool):raise ValueError("Invalid final result")
                    if (r.get("incomplete") is True or chunks and r["ok"]) and r["text"]!="".join(chunks):raise ValueError("Final differs from visible text")
                    final=r
                else:raise ValueError("Invalid event type")
            if final is None:raise ValueError("Missing final event")
    except (OSError,ValueError,RuntimeError,UnicodeError,RecursionError) as exc:
        error=type(exc).__name__;final=None
    visible="".join(chunks)
    return {
        "case":name,"prompt":prompt,"first_visible_s":round(first,3) if first is not None else None,
        "elapsed_s":round(time.perf_counter()-begin,3),"visible_deltas":len(chunks),
        "visible_text":visible,"visible_chars":len(visible),"final":final,"transport_error":error,
        "stream_matches_final":bool(final and visible==final.get("text")),
        "complete":bool(final and final.get("ok") is True and not final.get("incomplete")),
        "lexical_dwt_coverage":dwt_coverage(visible) if name=="dwt" else None,
        "human_quality_review":"required",
    }

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-root",type=Path,required=True)
    p.add_argument("--confirm-ollama-offline",action="store_true",required=True)
    p.add_argument("--cases",nargs="+",choices=list(PROMPTS),required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if len(args.cases)!=len(set(args.cases)):p.error("Choose each case at most once")
    if args.output.exists():p.error("Choose a new evidence file, do not overwrite")
    source=args.source_root.resolve(strict=True);sys.path.insert(0,str(source))
    from localfirst_core import LocalFirst
    from localfirst_models import LoopbackModels
    from localfirst_server import LocalServer
    def refuse_action(*a,**k):raise RuntimeError("No OS action authorized")
    model=LoopbackModels(local_model="qwen3.5:4b",vision_model="",key="",offline_confirmed=True,local_port=11435)
    result={"source":source.name,"evidence_kind":"operator-attested","cases":[]}
    with tempfile.TemporaryDirectory() as directory:
        w=Path(directory);(w/"demo"/"notes").mkdir(parents=True)
        app=LocalFirst(w,models=model,launcher=refuse_action)
        with LocalServer(0,app) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                headers={"X-LocalFirst-Token":server.token}
                with _loopback(server.origin).open(Request(server.origin+"/api/status",headers=headers),timeout=5) as response:
                    status=json.load(response)["models"]
                if not status.get("local_available") or status.get("local_model")!="qwen3.5:4b" or status.get("local_destination")!="http://127.0.0.1:11435" or status.get("gateway_configured"):
                    raise RuntimeError("Expected verified isolated local Qwen route is not ready")
                result["model_status"]={k:status.get(k) for k in ("local_model","local_destination","local_available","gateway_configured")}
                # Record actual precise adapter configuration before sending.
                body=model._local_chat_body([],True)
                result["selected_settings"]={"think":body.get("think"),**body["options"]}
                for name in args.cases:
                    case=execute_case(server.origin,server.token,name)
                    result["cases"].append(case)
                    summary={k:case[k] for k in ("case","first_visible_s","elapsed_s","visible_chars","complete","stream_matches_final")}
                    if case["final"]:summary["finish_reason"]=case["final"].get("finish_reason")
                    print(json.dumps(summary),flush=True)
                    if case["transport_error"]:break
                result["no_note_writes"]=not list((w/"demo"/"notes").iterdir())
            finally:server.shutdown();worker.join(3)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
if __name__=="__main__":main()
