"""Repeatable local-tool benchmark. No screen capture, private files or network."""
import json,random,statistics,tempfile,time,platform,os
from pathlib import Path
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels

def metrics(samples):
    s=sorted(samples)
    return {"n":len(s),"p50_ms":round(statistics.median(s),4),"p95_ms":round(s[max(0,int(.95*len(s)+.999)-1)],4),"max_ms":round(s[-1],4)}

def run():
    rng=random.Random(2412)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);project=root/'bench';(project/'notes').mkdir(parents=True)
        for i in range(60):
            (project/f'doc-{i:02}.md').write_text(f'Public synthetic document. Unique-tag-{i:02}. Facts about sample electrical equipment. '+('context text '*50),encoding='utf-8')
        a=LocalFirst(root,LoopbackModels(key='',local_model='',vision_model='',offline_confirmed=False),launcher=lambda app:"synthetic launch")
        results={}
        times=[]; correct=0
        for i in range(100):
            x,y=rng.randint(1,999),rng.randint(1,999);t=time.perf_counter()
            r=a.chat('bench',f'/calc {x}*{y}');times.append((time.perf_counter()-t)*1000);correct+=int(r['ok'] and r['text']==str(x*y))
        results["calculator"]=dict(metrics(times),correct=correct)
        times=[];correct=0
        for i in range(60):
            t=time.perf_counter();r=a.chat('bench',f'/find Unique-tag-{i:02}');times.append((time.perf_counter()-t)*1000)
            correct+=int(r['ok'] and r.get('citations') and r['citations'][0]['path']==f'doc-{i:02}.md')
        results["retrieval_60_synthetic_documents"]=dict(metrics(times),correct=correct)
        times=[];correct=0
        for i in range(30):
            p=a.chat('bench','/open calculator')['proposal'];t=time.perf_counter()
            r=a.approve('bench',p['id'],p['digest'],True);times.append((time.perf_counter()-t)*1000);correct+=int(r['ok'])
        results["mock_approved_action"]=dict(metrics(times),correct=correct)
        return {"evidence":"Synthetic local tool benchmark, no LLM inference or genuine app launch measured",
                "python":platform.python_version(),"system":platform.system(),"logical_cpu_count":os.cpu_count(),"results":results}
if __name__=="__main__":print(json.dumps(run(),indent=2))

