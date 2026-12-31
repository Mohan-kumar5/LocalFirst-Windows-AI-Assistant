"""Actual loopback socket requests to a synthetic gateway, no provider access.
Refuses if 20128 is in use; never run on an active OmniRoute instance.
"""
import json,statistics,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from localfirst_models import LoopbackModels,ModelError

def main():
    state={"scope":"good","code":200,"get":0,"post":0}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def answer(self,status,body,headers=None):
            raw=json.dumps(body).encode();self.send_response(status)
            for k,v in (headers or {}).items():self.send_header(k,v)
            self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            assert self.path=="/v1/models" and self.headers.get("Authorization")=="Bearer fixture"
            state["get"]+=1;self.answer(200,{"data":[{"id":"maus-free"}] if state["scope"]=="good" else [{"id":"maus-free"},{"id":"paid"}]})
        def do_POST(self):
            assert self.path=="/v1/chat/completions" and self.headers.get("Authorization")=="Bearer fixture"
            payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert payload["model"]=="maus-free" and len(payload["messages"])==2 and payload["messages"][1]["content"]=="synthetic public prompt"
            state["post"]+=1
            if state["code"]!=200:self.answer(state["code"],{},{"Retry-After":"125"});return
            self.answer(200,{"choices":[{"message":{"content":"fixture only"}}],"usage":{"completion_tokens":2}})
    server=ThreadingHTTPServer(("127.0.0.1",20128),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    times=[]
    try:
        m=LoopbackModels(key="fixture")
        for _ in range(20):
            start=time.perf_counter();r=m.complete("synthetic public prompt","gateway",allow_remote=True);times.append((time.perf_counter()-start)*1000)
            assert r.text=="fixture only"
        assert (state["get"],state["post"])==(20,20)
        state["scope"]="bad"
        try:m.complete("synthetic public prompt","gateway",allow_remote=True)
        except ModelError:pass
        else:raise AssertionError("scope mismatch accepted")
        assert (state["get"],state["post"])==(21,20)
        state["scope"]="good";state["code"]=429
        m=LoopbackModels(key="fixture")
        for _ in range(2):
            try:m.complete("synthetic public prompt","gateway",allow_remote=True)
            except ModelError:pass
            else:raise AssertionError("429 accepted")
        assert (state["get"],state["post"])==(22,21) and m.status()["gateway_retry_after_s"]>=124
        state["code"]=402;m=LoopbackModels(key="fixture")
        for _ in range(2):
            try:m.complete("synthetic public prompt","gateway",allow_remote=True)
            except ModelError:pass
            else:raise AssertionError("payment error accepted")
        assert (state["get"],state["post"])==(23,22) and m.status()["gateway_state"]=="operator review required"
        return {"scope":"Actual loopback TCP mock gateway; no provider, actual model or charge.",
         "success_requests":20,"catalog_checks":state["get"],"completion_posts":state["post"],"scope_mismatch_blocked":True,
         "429_retry_blocked":True,"402_retry_blocked":True,"median_ms":round(statistics.median(times),3),"max_ms":round(max(times),3)}
    finally:server.shutdown();server.server_close();thread.join(2)
if __name__=="__main__":print(json.dumps(main(),indent=2))
