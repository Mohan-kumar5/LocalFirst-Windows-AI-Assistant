"""Repeatable, authenticated HTTP benchmark of fast deterministic routes.
No generative model, remote request, private file, or genuine app launch.
"""
from pathlib import Path
from urllib.request import Request, urlopen
import json, math, platform, random, statistics, tempfile, threading, time
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer

TARGET_MS=5000
def benchmark():
    rng=random.Random(2512)
    with tempfile.TemporaryDirectory() as dirname:
        root=Path(dirname); project=root/'bench';(project/'notes').mkdir(parents=True)
        for i in range(60):
            (project/f'doc-{i:02}.md').write_text(f'Synthetic document. Unique-tag-{i:02}. '+('sample context '*80),encoding='utf-8')
        models=LoopbackModels(key='',local_model='',vision_model='',offline_confirmed=False)
        app=LocalFirst(root,models,launcher=lambda _app:'Synthetic launch only')
        with LocalServer(0,app) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            groups={}
            def call(prompt):
                body=json.dumps({'project':'bench','prompt':prompt,'mode':'auto','allow_remote':False}).encode()
                req=Request(server.origin+'/api/chat',body,{'Content-Type':'application/json','Origin':server.origin,'X-LocalFirst-Token':server.token})
                start=time.perf_counter()
                with urlopen(req,timeout=6) as response:
                    data=json.load(response)
                return data,(time.perf_counter()-start)*1000
            def run(name,cases):
                latencies=[];correct=0
                for prompt,check in cases:
                    answer,ms=call(prompt)
                    latencies.append(ms);correct+=int(answer.get('ok',False) and check(answer))
                ordered=sorted(latencies);n=len(ordered)
                groups[name]={'n':n,'correct':correct,'p50_ms':round(statistics.median(ordered),3),
                    'p95_ms':round(ordered[math.ceil(n*.95)-1],3),'max_ms':round(max(ordered),3),
                    'within_5_seconds':sum(x<=TARGET_MS for x in latencies)}
                assert correct==n,name
            try:
                cases=[]
                for i in range(60):
                    a,b=rng.randint(1,999),rng.randint(1,999)
                    prompt=[f'/calc {a}*{b}',f'calculate {a}*{b}',f'what is {a} times {b}?'][i%3]
                    cases.append((prompt,lambda r,e=str(a*b):r['text']==e and r['route']=='local calculator'))
                run('calculator',cases)
                run('local_document_search',[(f'/find Unique-tag-{i:02}',lambda r,p=f'doc-{i:02}.md':r['route']=='local retrieval' and r['citations'][0]['path']==p) for i in range(30)])
                run('local_file_read',[(f'/read doc-{i:02}.md',lambda r,t=f'Unique-tag-{i:02}':r['route']=='local file read' and t in r['text']) for i in range(30)])
            finally:
                server.shutdown();worker.join(2)
    return {'scope':'Synthetic local loopback HTTP requests; excludes LLM, web, voice, live vision, real desktop actions and browser paint. No remote inference consent or enabled model.',
            'system':platform.system(),'python':platform.python_version(),'target_ms':TARGET_MS,'results':groups,
            'all_cases':sum(g['n'] for g in groups.values()),'all_correct':sum(g['correct'] for g in groups.values()),
            'all_within_5_seconds':sum(g['within_5_seconds'] for g in groups.values())}
if __name__=='__main__': print(json.dumps(benchmark(),indent=2))
