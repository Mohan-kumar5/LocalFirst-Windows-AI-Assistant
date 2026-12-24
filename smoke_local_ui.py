"""Test a running loopback UI with public synthetic inputs only."""
import argparse,json,re,urllib.request
def run(gateway=False):
    base="http://127.0.0.1:8765"
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    page=opener.open(base+"/",timeout=5).read().decode()
    token=re.search(r'name="localfirst-token" content="([^"]+)"',page).group(1)
    def api(path,body=None):
        request=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers={"X-LocalFirst-Token":token,"Origin":base,"Content-Type":"application/json"})
        return json.load(opener.open(request,timeout=60))
    state=api("/api/status")
    if "demo" not in state["projects"]:raise RuntimeError("Sample workspace is missing")
    def chat(prompt,mode="offline",allow=False):
        return api("/api/chat",{"project":"demo","prompt":prompt,"mode":mode,"allow_remote":allow})
    calc=chat("/calc 19*23")
    search=chat("/find GridGuard")
    deny=chat("/open powershell")
    proposal=chat("/open calculator")
    if not (calc["text"]=="437" and search["citations"] and not deny["ok"] and proposal.get("proposal")):raise RuntimeError("Core smoke checks failed")
    p=proposal["proposal"]
    rejected=api("/api/approval",{"project":"demo","id":p["id"],"digest":p["digest"],"approve":False})
    result={"interface_http":"200","calculator":calc["text"],"retrieval_citations":len(search["citations"]),"unapproved_app_blocked":not deny["ok"],"allowlisted_proposal_denied":rejected["ok"],"models":state["models"]}
    if gateway:
        r=chat("Return only the integer result of 19 multiplied by 23.","gateway",True)
        result["gateway"]={"exact":r.get("text","").strip()=="437","route":r.get("route"),"latency_ms":r.get("latency_ms")}
    return result
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--gateway",action="store_true",help="Explicitly send one synthetic prompt through preconfigured free gateway")
    print(json.dumps(run(p.parse_args().gateway),indent=2))