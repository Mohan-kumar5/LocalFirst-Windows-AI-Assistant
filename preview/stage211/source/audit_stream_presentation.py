"""Real authenticated local HTTP through production UI send/decoder in Node synthetic DOM.
No browser, model inference, provider requests, or executing fixture code."""
import json,os,subprocess,tempfile,threading,time
from pathlib import Path
from benchmark_hover_fixture_quality import DWT,LONG,TAG,DEST
from benchmark_hover_chat_quality import PROMPTS
from localfirst_core import LocalFirst
from localfirst_models import LoopbackModels
from localfirst_server import LocalServer
from test_stream_models import Opener,packet

def main():
    cut=DWT[:DWT.index("Dry run:")]
    chunks=[LONG[i:i+250] for i in range(0,len(LONG),250)]
    scripts=[[packet(x) for x in chunks[:-1]]+[packet(chunks[-1],True,done_reason="stop")],
             [packet(cut,True,done_reason="length")],[packet(cut),b"{bad\n"],
             [packet(cut),packet("LATE UNWANTED COMPLETION",True,done_reason="stop")],
             [packet("Fresh independent reply.",True,done_reason="stop")]]
    class Scripted:
        calls=[]
        def open(self,req,timeout):
            index=len(self.calls);op=Opener(scripts[index])
            if index==3:
                read=op.fixture.readline; reads=[0]
                def delayed(n):
                    reads[0]+=1
                    if reads[0]>1:time.sleep(0.7)
                    return read(n)
                op.fixture.readline=delayed
            result=op.open(req,timeout);self.calls.append(op)
            return result
    m=LoopbackModels(local_model=TAG,vision_model="",key="",offline_confirmed=True,local_port=11435)
    m._installed=lambda name:None if name==TAG else (_ for _ in ()).throw(AssertionError("unexpected model"))
    def refuse(*a,**k):raise AssertionError("No external call or action")
    m._http=refuse;m._verify_gateway_scope=refuse;m.opener=Scripted()
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);(root/"demo"/"notes").mkdir(parents=True)
        app=LocalFirst(root,models=m,launcher=refuse)
        with LocalServer(0,app) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                env={**os.environ,"LF_STREAM_AUDIT_ORIGIN":server.origin,"LF_STREAM_AUDIT_TOKEN":server.token,
                     "LF_STREAM_AUDIT_FIXTURE":json.dumps({"prompt":PROMPTS["dwt"],"long":LONG,"cut":cut})}
                run=subprocess.run(["node","ui_state_check.js"],cwd=Path(__file__).parent,env=env,capture_output=True,text=True,timeout=30)
                for op in m.opener.calls:
                    url,body,headers,_=op.calls[0];assert url==DEST+"/api/chat" and body["model"]==TAG and op.fixture.closed and "Authorization" not in headers
                assert not list((root/"demo"/"notes").iterdir())
                print(json.dumps({"exit_code":run.returncode,"stdout":run.stdout,"stderr":run.stderr,"actual_local_model_adapter_calls":len(m.opener.calls),"provider_routes":"refused","network":"loopback only"},indent=2))
                return run.returncode
            finally:server.shutdown();worker.join(3)
if __name__=="__main__":raise SystemExit(main())
