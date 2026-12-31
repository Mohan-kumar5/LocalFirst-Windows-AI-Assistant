"""Real loopback HTTP CSV verification with generated non-sensitive data."""
import hashlib,json,statistics,tempfile,threading,time
from pathlib import Path
from urllib.request import Request,urlopen
from localfirst_core import LocalFirst
from localfirst_server import LocalServer

def main():
    timings=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);project=root/"demo";project.mkdir()
        # Separately computable fixture: integers 1..200, sum 20100, mean 100.5.
        raw=("sample,voltage\n"+"".join(f"{i},{i}\n" for i in range(1,201))).encode()
        path=project/"output.csv";path.write_bytes(raw)
        server=LocalServer(0,LocalFirst(root));t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            for i in range(60):
                success=i%2==0
                checks=[{"check":"csv_rows","file":"output.csv","equals":200},
                    *[{"check":"csv_metric","file":"output.csv","column":"voltage","metric":k,"equals":v}
                      for k,v in [("sum",20100 if success else 20101),("mean",100.5),("min",1),("max",200)]]]
                body=json.dumps({"project":"demo","mode":"offline","prompt":"/verify "+json.dumps(checks)}).encode()
                req=Request(server.origin+"/api/chat",data=body,headers={"Content-Type":"application/json","X-LocalFirst-Token":server.token,"Origin":server.origin})
                start=time.perf_counter()
                with urlopen(req,timeout=5) as response:r=json.load(response)
                timings.append((time.perf_counter()-start)*1000)
                assert r["ok"]==success and r["verification"]["complete"] and r["verification"]["passed"]==(5 if success else 4)
                assert hashlib.sha256(raw).hexdigest() in r["text"]
            assert list(project.iterdir())==[path] and path.read_bytes()==raw
        finally:server.shutdown();server.server_close();t.join(2)
    return {"scope":"Actual loopback HTTP, synthetic 200-row CSV, five checks per job, 30 intentional mismatches; no AI inference, simulation or Windows test.",
        "jobs":len(timings),"correct_jobs":len(timings),"checks":len(timings)*5,"p50_ms":round(statistics.median(timings),3),
        "max_ms":round(max(timings),3),"all_under_5s":all(x<5000 for x in timings)}
if __name__=="__main__":print(json.dumps(main(),indent=2))
