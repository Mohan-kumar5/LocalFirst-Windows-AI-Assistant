"""Offline scripted benchmark: actual authenticated Hover HTTP and real local
adapter with an injected no-network transport. No SDK, model, provider, code
execution, real account, device or private input. All response content authored
as fixture data, never evidence of generative answer quality."""
import hashlib,json,tempfile,threading
from pathlib import Path
from urllib.request import Request
from benchmark_hover_chat_quality import PROMPTS,execute_case,_loopback
from evaluate_hover_chat_quality import evaluate
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer
from test_stream_models import Opener,packet

TAG="qwen3.5:4b";DEST="http://127.0.0.1:11435"
DWT="""Handwritten synthetic answer (not executed): one-level sliding Haar detail.
```cpp
#include <cmath>
struct Detector {
    bool ready = false;
    double previous = 0;
    bool add(double x, double threshold) {
        bool spike = ready && std::abs(x - previous) / std::sqrt(2.0) > threshold;
        previous = x;
        ready = true;
        return spike;
    }
};
```
Threshold = 5 times calibrated noise-detail standard deviation, assuming independent stationary noise; not a guarantee against Gaussian tails. Causal adjacent pair with detection at the current sample for a sufficiently large isolated transient.
Dry run: [0,0,0,0,0,0,0,0,10,0,0,0,0,0,0,0]. With threshold 5 and preceding sample 0, at index 8 detail magnitude about 7.07, trigger; return edge at index 9 also triggers.
Two false-positive edge cases: a legitimate operating step, and a large non-Gaussian noise impulse. Window and calibration limitations require review.
"""
LONG=DWT+("\nHandwritten fixture padding for long-stream transport only; not extra reasoning."*100)
SCRIPTS={"simple":"2 + 2 equals 4.","fiction":"Mira: I was there. Arun: Your ticket shows a later train. Judge: The contradiction must be examined.","no_documents":"No documents were supplied or selected, so I cannot scan or summarize them.","tamil":"2 A","mixed":"4 A","dwt":LONG}

def run_fixture():
    model=LoopbackModels(local_model=TAG,vision_model="",key="",offline_confirmed=True,local_port=11435)
    model._installed=lambda name:None if name==TAG else (_ for _ in ()).throw(RuntimeError("unexpected model"))
    def refuse(*a,**k):raise AssertionError("No OS action or network route allowed")
    model._http=refuse;model._verify_gateway_scope=refuse
    cases=[];faults=[];calls=[]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);(root/"demo"/"notes").mkdir(parents=True)
        app=LocalFirst(root,models=model,launcher=refuse)
        with LocalServer(0,app) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            def post(path):
                h={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                with _loopback(server.origin).open(Request(server.origin+path,data=b"{}",headers=h),timeout=5) as response:return json.load(response)
            def case(name,frames,stop=False):
                model.opener=Opener(frames);done=[];release=threading.Event()
                if stop:
                    read=model.opener.fixture.readline;reads=[0]
                    def held(n):
                        reads[0]+=1
                        if reads[0]>1:release.wait(3)
                        return read(n)
                    model.opener.fixture.readline=held
                def stop_on_delta(_):
                    if not done:
                        try:done.append(post("/api/stop"))
                        finally:release.set()
                c=execute_case(server.origin,server.token,name,on_visible=stop_on_delta if stop else None)
                assert len(model.opener.calls)==1 and model.opener.fixture.closed
                url,body,headers,_=model.opener.calls[0]
                assert url==DEST+"/api/chat" and body["model"]==TAG and body["stream"] is True
                assert body["messages"][-1]=={"role":"user","content":PROMPTS[name]}
                assert len(body["messages"])==2 and "Authorization" not in headers and "tools" not in body
                calls.append({"case":name,"local_destination":url,"exact_prompt":True,"history_excluded":True,"authorization_header":False})
                if stop:
                    assert done and done[0]["stopped"] is True
                    post("/api/resume")
                return c
            try:
                h={"X-LocalFirst-Token":server.token}
                with _loopback(server.origin).open(Request(server.origin+"/api/status",headers=h),timeout=5) as response:status=json.load(response)["models"]
                assert status["local_model"]==TAG and status["local_available"] and not status["gateway_configured"]
                for name,text in SCRIPTS.items():
                    chunks=[text[i:i+250] for i in range(0,len(text),250)]
                    c=case(name,[packet(x) for x in chunks[:-1]]+[packet(chunks[-1],True,done_reason="stop")])
                    assert c["complete"] and c["stream_matches_final"] and c["visible_text"]==text
                    cases.append(c)
                cut=DWT[:DWT.index("Dry run:")]
                c=case("dwt",[packet(cut,True,done_reason="length")]);assert not c["complete"] and c["stream_matches_final"] and c["final"]["finish_reason"]=="length";faults.append(c)
                c=case("dwt",[packet(cut)]);assert not c["complete"] and c["stream_matches_final"] and c["final"]["finish_reason"]=="missing_final";faults.append(c)
                c=case("dwt",[packet(cut),b'{invalid\n']);assert not c["complete"] and not c["stream_matches_final"] and c["visible_text"]==cut and c["final"]["ok"] is False;faults.append(c)
                c=case("dwt",[packet(cut),packet("Must not arrive.",True,done_reason="stop")],stop=True);assert not c["complete"] and c["visible_text"]==cut and c["final"]["route"]=="cancelled";faults.append(c)
                assert not list((root/"demo"/"notes").iterdir())
                with _loopback(server.origin).open(Request(server.origin+"/api/provider-connections",headers=h),timeout=5) as response:providers=json.load(response)
                assert not providers["authorization_enabled"] and providers["active"] is None and providers["provider_requests"]==0
            finally:server.shutdown();worker.join(3)
    payload={"source":"scripted synthetic adapter, no model inference","evidence_kind":"synthetic","model_status":{k:status[k] for k in ("local_model","local_destination","local_available","gateway_configured")},"selected_settings":{"think":False,**model._local_chat_body([],True)["options"]},"no_note_writes":True,"cases":cases}
    def scored(rows):
        data={**payload,"cases":rows};raw=json.dumps(data,ensure_ascii=False).encode()
        return evaluate(raw,hashlib.sha256(raw).hexdigest(),TAG,DEST,"synthetic")
    return {"synthetic_only":True,"no_genuine_model_quality_claim":True,"complete_fixture":scored(cases),"fault_fixtures":[scored([c]) for c in faults],"raw_synthetic_complete_evidence":payload,"raw_synthetic_fault_cases":faults,"actual_local_http_calls":calls,"provider_requests":0,"no_code_executed":True}

if __name__=="__main__":print(json.dumps(run_fixture(),indent=2,ensure_ascii=False))
