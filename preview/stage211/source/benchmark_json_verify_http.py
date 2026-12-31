"""Actual loopback checks against independent, synthetic JSON fixture."""
import hashlib,json,statistics,tempfile,threading,time
from pathlib import Path
from urllib.request import Request,urlopen
from localfirst_core import LocalFirst
from localfirst_server import LocalServer

def main():
    timings=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);project=root/"demo";project.mkdir()
        raw=json.dumps({"samples":list(range(1,201)),"summary":{"count":200,"mean":100.5,"status":True}},separators=(",",":")).encode()
        path=project/"output.json";path.write_bytes(raw)
        digest=hashlib.sha256(raw).hexdigest()
        server=LocalServer(0,LocalFirst(root));t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            for i in range(60):
                success=i%2==0
                checks=[{"check":"json_count","file":"output.json","pointer":"/samples","equals":200},
                    *[{"check":"json_scalar","file":"output.json","pointer":k,"equals":v}
                      for k,v in [("/summary/mean",100.5 if success else 101),("/summary/status",True),("/samples/199",200)]],
                    {"check":"text_sha256","file":"output.json","equals":digest}]
                body=json.dumps({"project":"demo","mode":"offline","prompt":"/verify "+json.dumps(checks)}).encode()
                req=Request(server.origin+"/api/chat",data=body,headers={"Content-Type":"application/json","X-LocalFirst-Token":server.token,"Origin":server.origin})
                start=time.perf_counter()
                with urlopen(req,timeout=5) as response:r=json.load(response)
                timings.append((time.perf_counter()-start)*1000)
                assert r["ok"]==success and r["verification"]["complete"] and r["verification"]["passed"]==(5 if success else 4)
                assert all(digest in row["detail"] for row in r["verification"]["checks"])
            assert list(project.iterdir())==[path] and path.read_bytes()==raw
        finally:server.shutdown();server.server_close();t.join(2)
    return {"scope":"Actual loopback HTTP, synthetic 200-sample JSON, five checks per job, 30 intentional mismatches; no AI inference, simulation or Windows test.",
        "jobs":len(timings),"correct_jobs":len(timings),"checks":len(timings)*5,"p50_ms":round(statistics.median(timings),3),
        "max_ms":round(max(timings),3),"all_under_5s":all(x<5000 for x in timings)}
if __name__=="__main__":print(json.dumps(main(),indent=2))
