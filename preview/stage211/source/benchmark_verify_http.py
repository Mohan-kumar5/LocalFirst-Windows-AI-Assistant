"""Benchmark the read-only multi-check workflow on synthetic local HTTP fixtures."""
import hashlib
import json
from pathlib import Path
import statistics
import tempfile
import threading
import time
from urllib.request import Request, urlopen

from localfirst_core import LocalFirst
from localfirst_server import LocalServer

def main():
    results=[]
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);p=root/"demo";p.mkdir()
        text="Fixture\nGridGuard test note\n"
        (p/"demo.md").write_bytes(text.encode())
        s=LocalServer(0,LocalFirst(root));t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        try:
            for i in range(60):
                success=i%2==0
                checks=[{"check":"calc","expression":f"{i}+9","equals":i+9 if success else i+10},
                        {"check":"contains","file":"demo.md","text":"GridGuard test note"},
                        {"check":"text_sha256","file":"demo.md","equals":hashlib.sha256(text.encode()).hexdigest()}]
                data=json.dumps({"project":"demo","prompt":"/verify "+json.dumps(checks),"mode":"offline"}).encode()
                req=Request(s.origin+"/api/chat",data=data,headers={"Content-Type":"application/json","X-LocalFirst-Token":s.token,"Origin":s.origin})
                begin=time.perf_counter()
                with urlopen(req,timeout=5) as r:body=json.load(r)
                elapsed=(time.perf_counter()-begin)*1000
                assert body["verification"]["complete"] and body["verification"]["passed"]==(3 if success else 2)
                assert body["ok"]==success
                results.append(elapsed)
            assert list(p.iterdir())==[p/"demo.md"] and (p/"demo.md").read_bytes()==text.encode()
        finally:s.shutdown();s.server_close();t.join(2)
    results.sort()
    return {"scope":"60 actual local HTTP jobs with three deterministic checks each, 30 deliberately failing one check; no AI/model, UI paint, external services or Windows.","jobs":len(results),"correct_jobs":len(results),"checks":len(results)*3,"expected_failure_jobs":30,"p50_ms":round(statistics.median(results),3),"p95_ms":round(results[56],3),"max_ms":round(max(results),3),"all_under_5s":all(x<5000 for x in results)}
if __name__=="__main__":print(json.dumps(main(),indent=2))
