"""Explicit synthetic account lab, separate from all provider and chat APIs."""
from dataclasses import asdict
import secrets
import time
from threading import RLock
from hover_provider_session_fixture import MockProviderSessions, MockSessionError, transfer_excluded

PRIMARY=("claude","gpt","gemini")
MODES=("chat","fast")
MAX_SESSIONS=8
TTL=1800

class MockSelector:
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.lock=RLock();self.sessions={};self.stopped=False
    def stop(self):
        with self.lock:self.stopped=True;self.sessions.clear()
    def resume(self):
        with self.lock:self.stopped=False
    def _view(self,token,record):
        machine=record["machine"];view=machine.snapshot()
        history=[asdict(x) for x in machine.history()] if view["active_ready"] else []
        return {"ok":True,"session":token,"revision":record["revision"],"mock_only":True,"provider_requests":0,
                "route":view,"history":history,"review":record["review_view"]}
    def dispatch(self,data):
        # No credential fields or unknown command options accepted.
        with self.lock:
            try:return self._dispatch(data)
            except (MockSessionError,ValueError,TypeError,KeyError):return {"ok":False,"mock_only":True,"text":"Mock request refused; no provider request."}
    def _dispatch(self,data):
        now=self.clock()
        for token,r in list(self.sessions.items()):
            if now-r["last"]>=TTL:del self.sessions[token]
        if self.stopped:raise ValueError()
        if type(data) is not dict:raise ValueError()
        op=data.get("op")
        if op=="open":
            if set(data)!={"op","approved"} or data["approved"] is not True or len(self.sessions)>=MAX_SESSIONS:raise ValueError()
            token=secrets.token_hex(16);r={"machine":MockProviderSessions(),"revision":0,"last":now,"review":None,"review_view":None}
            self.sessions[token]=r;return self._view(token,r)
        fields={"connect":{"provider","slot","approved"},"select":{"provider","slot","mode"},
                "send":{"prompt"},"simulate_failure":{"reason"},"signout":{"provider","slot"},"cancel":set(),"close":set(),
                "review":{"provider","slot","indices"},"handoff":{"approved"}}
        if type(op) is not str or op not in fields:raise ValueError()
        expected={"op","session","revision"}|fields[op]
        if op=="handoff" and data.get("approved") is True:expected=expected|{"excerpts"}
        if set(data)!=expected:raise ValueError()
        token=data["session"]
        if type(token) is not str or len(token)!=32 or token not in self.sessions:raise ValueError()
        r=self.sessions[token]
        if type(data["revision"]) is not int or data["revision"]!=r["revision"]:raise ValueError()
        if "provider" in data and (type(data["provider"]) is not str or data["provider"] not in PRIMARY or type(data["slot"]) is not int or not 1<=data["slot"]<=5):raise ValueError()
        machine=r["machine"];receipt=None
        if op=="close":
            del self.sessions[token];return {"ok":True,"mock_only":True,"closed":True,"provider_requests":0}
        if op=="connect":machine.connect_mock(data["provider"],data["slot"],approved=data["approved"])
        elif op=="select":machine.select(data["provider"],data["slot"],data["mode"])
        elif op=="signout":machine.sign_out_mock(data["provider"],data["slot"])
        elif op=="cancel":machine.cancel()
        elif op=="send":
            ticket=machine.start(data["prompt"])
            # No real inference; no runtime provider or tools, no data forwarded.
            machine.complete(ticket,"Synthetic mock reply: "+ticket.route.model+"; prior scoped messages: "+str(len(ticket.context))+".")
        elif op=="simulate_failure":
            if data["reason"] not in ("rate-limited","unavailable","unauthorized"):raise ValueError()
            ticket=machine.start("synthetic failure test");machine.fail(ticket,data["reason"])
        elif op=="review":
            review=machine.preview_handoff(data["provider"],data["slot"],data["indices"])
            r["review"]=review
            r["review_view"]={"source":asdict(review.source),"destination":asdict(review.destination),"context":[{"role":v.role,"text":"","excluded":True} if transfer_excluded(v.text) else {"role":v.role,"text":v.text,"excluded":False} for v in review.context]}
        elif op=="handoff":
            if type(data["approved"]) is not bool or r["review"] is None:raise ValueError()
            review=r["review"];excerpts=data.get("excerpts")
            machine.finish_handoff(review,approved=data["approved"],excerpts=excerpts)
            if data["approved"]:
                kept=sum(bool(t) for t in excerpts)
                receipt={"schema":1,"kind":"synthetic-text-only","source":asdict(review.source),"destination":asdict(review.destination.scope),"model":review.destination.model,"selected":len(excerpts),"copied":kept,"omitted":len(excerpts)-kept,"trimmed":sum(bool(t) and t!=m.text for t,m in zip(excerpts,review.context)),"excluded_risky":sum(transfer_excluded(m.text) for m in review.context),"attachments":0,"tool_outputs":0,"pending_work":0,"provider_requests":0}
        if op!="review":r["review"]=None;r["review_view"]=None
        r["revision"]+=1;r["last"]=now
        view=self._view(token,r)
        if receipt is not None:view["transfer_receipt"]=receipt
        return view
