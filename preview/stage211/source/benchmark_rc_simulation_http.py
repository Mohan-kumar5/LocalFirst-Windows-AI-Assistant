"""Actual loopback assistant RC runs, independently compared against SciPy.

SciPy is optional for this benchmark only, not a runtime dependency.
No model invocation, device operation, external service or real hardware.
"""
import json,math,re,statistics,tempfile,threading,time
from pathlib import Path
from urllib.request import Request,urlopen
from scipy.integrate import solve_ivp
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

def main():
    times=[];errors=[];invalid=0
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);project=root/"demo";project.mkdir()
        models=FakeModels();server=LocalServer(0,LocalFirst(root,models))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(params):
            body=json.dumps({"project":"demo","mode":"offline","prompt":"/simulate rc "+json.dumps(params)}).encode()
            req=Request(server.origin+"/api/chat",data=body,headers={"Content-Type":"application/json","X-LocalFirst-Token":server.token,"Origin":server.origin})
            start=time.perf_counter()
            with urlopen(req,timeout=5) as response:result=json.load(response)
            return result,(time.perf_counter()-start)*1000
        try:
            for r,c in [(10,1e-9),(330,47e-6),(1000,1e-6),(1e6,.001)]:
                for ratio in (.1,.5,1,2,5,20):
                    steps=max(20,math.ceil(ratio/.04));v=5 if ratio<2 else 12
                    spec={"resistance_ohm":r,"capacitance_f":c,"source_v":v,"duration_s":r*c*ratio,"steps":steps}
                    result,ms=request(spec);times.append(ms)
                    assert result["ok"] and result["route"]=="local numerical RC simulation"
                    lines=result["text"].splitlines()
                    rows=[tuple(map(float,line.split(", "))) for line in lines if re.fullmatch(r"[0-9.eE+-]+, [0-9.eE+-]+, [0-9.eE+-]+",line)]
                    assert len(rows)==11
                    picks=sorted({round(j*steps/10) for j in range(11)})
                    reference=solve_ivp(lambda t,y:[1-y[0]],(0,ratio),[0.0],rtol=1e-11,atol=1e-13,t_eval=[i*ratio/steps for i in picks])
                    assert reference.success
                    error=max(abs(a-v*ref) for (_,a,_),ref in zip(rows,reference.y[0]))
                    assert error<=v*1e-6;errors.append(error)
                    bad=spec|{"steps":4001}
                    denied,_=request(bad);assert not denied["ok"];invalid+=1
            assert not models.calls and not list(project.iterdir())
        finally:server.shutdown();server.server_close();thread.join(2)
    return {"scope":"Actual loopback HTTP, ideal RC numerical RK4, 24 valid runs and 24 invalid requests; independent scipy solve_ivp at 11 points per valid run; no hardware, model or MATLAB/SPICE.","valid_runs":len(times),"invalid_refused":invalid,"scipy_sample_comparisons":len(errors)*11,"max_error_vs_scipy_v":max(errors),"p50_http_ms":statistics.median(times),"max_http_ms":max(times)}
if __name__=="__main__":print(json.dumps(main(),indent=2))
