"""No private data: verify the already-configured scoped free gateway using synthetic prompts."""
import json,os,statistics,time
from localfirst_models import LoopbackModels,ModelError
from localfirst_policy import sensitive
MATRIX=[("Return only the integer result of 19 multiplied by 23.","437"),
        ("What is the next integer in the sequence 2, 4, 8, 16? Answer with only the integer.","32"),
        ("All Lumes are Veks. All Veks are Zans. Are all Lumes Zans? Respond only YES or NO.","YES")]
def evaluate():
    m=LoopbackModels(timeout=35)
    if not m.key:return {"status":"not configured","tests":[]}
    # Validate the existing token is restricted to the intended free combo before a completion.
    try:
        catalog=m._http("http://127.0.0.1:20128/v1/models",key=m.key,timeout=8)
        ids=[r.get("id") for r in catalog.get("data",[]) if isinstance(r,dict)]
        if ids!=["maus-free"]:return {"status":"scope mismatch; no request sent","tests":[]}
    except ModelError as e:return {"status":"scope verification failed","tests":[],"reason":str(e)}
    records=[]
    for prompt,expected in MATRIX:
        try:
            r=m.complete(prompt,"gateway",allow_remote=True)
            actual=r.text.strip()
            # Only record exact short expected replies when matched; never save unexpected provider text.
            exact=actual.casefold()==expected.casefold()
            records.append({"task":prompt,"expected":expected,"exact":exact,"latency_ms":round(r.latency_ms,2),"completion_tokens":r.tokens,"route":r.model})
        except ModelError as e:
            records.append({"task":prompt,"exact":False,"error":str(e)})
            break
    durations=[r["latency_ms"] for r in records if "latency_ms" in r]
    return {"status":"completed" if len(records)==len(MATRIX) and all("latency_ms" in r for r in records) else "partial",
            "evidence":"Synthetic prompts to existing loopback free-only route; not local-model inference and not a frontier model comparison.",
            "tests":records,"exact_count":sum(r["exact"] for r in records),"latency_median_ms":round(statistics.median(durations),2) if durations else None}
if __name__=="__main__":print(json.dumps(evaluate(),indent=2))

