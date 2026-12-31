"""Full loopback transport: fake model -> adapter -> validated core -> HTTP NDJSON.
No model inference, network outside loopback, or real personal data.
Never run on a machine with a real Ollama service on port 11434.
"""
import json,tempfile,threading,time,statistics
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import Request,urlopen
from benchmark_stream_fixture import Handler
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer

def main():
    with tempfile.TemporaryDirectory() as path, ThreadingHTTPServer(('127.0.0.1',11434),Handler) as upstream:
        (Path(path)/'demo'/'notes').mkdir(parents=True)
        assistant=LocalFirst(Path(path),LoopbackModels(local_model='synthetic:1b',offline_confirmed=True))
        with LocalServer(0,assistant) as server:
            threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (upstream,server)]
            for t in threads:t.start()
            try:
                rows=[]
                for _ in range(5):
                    body=json.dumps({'project':'demo','prompt':'synthetic fixture message','mode':'local'}).encode()
                    headers={'X-LocalFirst-Token':server.token,'Origin':server.origin,'Content-Type':'application/json'}
                    began=time.perf_counter()
                    with urlopen(Request(server.origin+'/api/chat-stream',data=body,headers=headers),timeout=5) as r:
                        first=json.loads(r.readline());first_ms=1000*(time.perf_counter()-began)
                        second=json.loads(r.readline());final=json.loads(r.readline());total_ms=1000*(time.perf_counter()-began)
                        assert first=={'type':'delta','text':'FIRST '} and second=={'type':'delta','text':'SECOND'}
                        assert final['type']=='final' and final['result']['ok'] and final['result']['text']=='FIRST SECOND'
                        assert r.readline()==b'' and total_ms-first_ms>=150
                    rows.append({'first_fragment_ms':round(first_ms,2),'final_result_ms':round(total_ms,2)})
                print(json.dumps({'fixture':'actual two-hop loopback HTTP; delayed mock model, no inference','cases':rows,'correct':len(rows),'median_first_fragment_ms':statistics.median(x['first_fragment_ms'] for x in rows),'median_final_result_ms':statistics.median(x['final_result_ms'] for x in rows)},indent=2))
            finally:
                upstream.shutdown();server.shutdown()
                for t in threads:t.join()
if __name__=='__main__':main()
