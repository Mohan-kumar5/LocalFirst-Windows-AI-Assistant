"""Runs production browser decoder with actual Node Fetch against two mock loopback hops.
No real model or browser; fixed 11434 must be unused. Do not kill a running service.
"""
import json,os,subprocess,tempfile,threading
from pathlib import Path
from http.server import ThreadingHTTPServer
from benchmark_stream_fixture import Handler
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer

def main():
    with tempfile.TemporaryDirectory() as path,ThreadingHTTPServer(('127.0.0.1',11434),Handler) as upstream:
        (Path(path)/'demo'/'notes').mkdir(parents=True)
        with LocalServer(0,LocalFirst(Path(path),LoopbackModels(local_model='synthetic:1b',offline_confirmed=True))) as server:
            threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (upstream,server)]
            for t in threads:t.start()
            try:
                env={**os.environ,'LF_FIXTURE_ORIGIN':server.origin,'LF_FIXTURE_TOKEN':server.token}
                run=subprocess.run(['node','stream_client_fixture.js'],cwd=Path(__file__).resolve().parent,env=env,capture_output=True,text=True,timeout=20,check=True)
                print(json.dumps(json.loads(run.stdout),indent=2))
            finally:
                upstream.shutdown();server.shutdown()
                for t in threads:t.join()
if __name__=='__main__':main()
