"""Real loopback socket transport test against an intentionally delayed fake model.
Does not use an LLM or real provider. Refuses to run if fixed port is occupied.
"""
import json,threading,time,statistics
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from localfirst_models import LoopbackModels

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path!='/api/tags':self.send_error(404);return
        blob=json.dumps({'models':[{'name':'synthetic:1b'}]}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(blob)));self.end_headers();self.wfile.write(blob)
    def do_POST(self):
        if self.path!='/api/chat':self.send_error(404);return
        obj=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if obj.get('model')!='synthetic:1b' or obj.get('stream') is not True or self.headers.get('Authorization'):
            self.send_error(400);return
        self.send_response(200);self.send_header('Content-Type','application/x-ndjson');self.end_headers()
        for content,done in [('FIRST ',False),('SECOND',True)]:
            if done:time.sleep(.25)
            self.wfile.write(json.dumps({'message':{'content':content},'done':done,'eval_count':2}).encode()+b'\n');self.wfile.flush()

def main():
    # No attaching/reusing an arbitrary already-listening service.
    with ThreadingHTTPServer(('127.0.0.1',11434),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            model=LoopbackModels(local_model='synthetic:1b',offline_confirmed=True)
            rows=[]
            for _ in range(5):
                began=time.perf_counter();seen=[]
                result=model.complete_local_stream('synthetic transport fixture',on_delta=lambda part:seen.append((part,1000*(time.perf_counter()-began))))
                elapsed=1000*(time.perf_counter()-began)
                assert result.text=='FIRST SECOND' and [x[0] for x in seen]==['FIRST ','SECOND']
                assert elapsed-seen[0][1]>=150,'first fragment was not delivered ahead of final result'
                rows.append({'first_fragment_ms':round(seen[0][1],2),'final_result_ms':round(elapsed,2)})
            print(json.dumps({'fixture':'actual loopback TCP, deliberately delayed mock Ollama; no inference','cases':rows,'correct':len(rows),'median_first_fragment_ms':statistics.median(r['first_fragment_ms'] for r in rows),'median_final_result_ms':statistics.median(r['final_result_ms'] for r in rows)},indent=2))
        finally:server.shutdown();thread.join()
if __name__=='__main__':main()
