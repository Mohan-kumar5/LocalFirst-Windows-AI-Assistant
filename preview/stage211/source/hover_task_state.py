"""Bounded, real server-session task lifecycle; never stores prompts or credentials.

This records the existing real chat/tool pipeline. It neither grants permission
nor executes model-proposed operations. ApprovalStore is still authoritative.
"""
from collections import OrderedDict
from dataclasses import dataclass
from threading import RLock
import secrets
import time

TERMINAL=frozenset({"done","failed","cancelled","unverified"})
MODES=frozenset({"auto","offline","local","gateway"})
EVIDENCE=frozenset({"pending","answer_unverified","tool_result","verified","handoff_only","unverified","denied","failed","cancelled"})

@dataclass
class Task:
    ident:str
    mode:str
    started:float
    state:str="active"
    evidence:str="pending"
    route:str=""
    ended:float|None=None
    proposal:str|None=None
    action:str|None=None
    expires:float|None=None

class TaskLedger:
    def __init__(self,capacity=40,clock=time.monotonic):
        if not 1<=capacity<=100:raise ValueError("Invalid task capacity")
        self.capacity=capacity;self.clock=clock;self.lock=RLock()
        self._rows=OrderedDict();self._proposals={}
    def _public(self,row):
        end=row.ended if row.ended is not None else self.clock()
        return {"id":row.ident,"requested_mode":row.mode,"state":row.state,
                "evidence":row.evidence,"route":row.route,
                "elapsed_ms":round(max(0,end-row.started)*1000,2)}
    def _detach(self,row):
        if row.proposal:self._proposals.pop(row.proposal,None)
        row.proposal=None;row.action=None;row.expires=None
    def _end(self,row,state,evidence,route=None):
        if row.state in TERMINAL:return
        self._detach(row);row.state=state;row.evidence=evidence;row.ended=self.clock()
        if route:row.route=route[:120]
    def _expire(self):
        now=self.clock()
        for row in self._rows.values():
            if row.state=="waiting_for_user" and row.expires is not None and now>=row.expires:
                self._end(row,"cancelled","cancelled","approval expired")
    def start(self,mode):
        with self.lock:
            self._expire()
            while len(self._rows)>=self.capacity:
                old=next((k for k,r in self._rows.items() if r.state in TERMINAL),None)
                if old is None:return None
                self._rows.pop(old)
            ident=secrets.token_hex(12)
            self._rows[ident]=Task(ident,mode if isinstance(mode,str) and mode in MODES else "invalid",self.clock())
            return ident
    def wait(self,ident,proposal,action,expires):
        with self.lock:
            row=self._rows.get(ident)
            if not row or row.state!="active":return None
            if proposal in self._proposals:raise ValueError("Duplicate proposal")
            row.state="waiting_for_user";row.route="approval required"
            row.proposal=proposal;row.action=action;row.expires=expires
            self._proposals[proposal]=ident
            return self._public(row)
    def claim_approval(self,proposal):
        # Called only AFTER the actual ApprovalStore has validated and consumed
        # its exact one-use proposal. This ledger is not a permission check.
        with self.lock:
            ident=self._proposals.get(proposal);row=self._rows.get(ident)
            if not row or row.state!="waiting_for_user":return None
            self._detach(row);row.state="verifying";row.route="approved action"
            return ident
    def finish(self,ident,result):
        with self.lock:
            row=self._rows.get(ident)
            if not row:return None
            if row.state in TERMINAL:return self._public(row)
            route=result.get("route","")
            if not isinstance(route,str):route=""
            if route=="denied":state,evidence="cancelled","denied"
            elif route in {"approved app launch request","approved app launch uncertain","approved file write uncertain"}:
                state,evidence="unverified","unverified"
            elif result.get("ok") is not True:state,evidence="failed","failed"
            elif route=="approved file write" and result.get("postcondition",{}).get("status")=="verified":
                state,evidence="done","verified"
            elif route=="local verified checks" and result.get("verification",{}).get("complete") is True:
                state,evidence="done","verified"
            elif route.startswith("local Ollama") or route=="opt-in free gateway (may use cloud)":
                state,evidence="done","answer_unverified"
            elif route=="browser search handoff":state,evidence="done","handoff_only"
            elif route=="approved file write":state,evidence="unverified","unverified"
            else:state,evidence="done","tool_result"
            self._end(row,state,evidence,route)
            return self._public(row)
    def cancel(self,ident,route="request cancelled"):
        with self.lock:
            row=self._rows.get(ident)
            if not row:return None
            self._end(row,"cancelled","cancelled",route)
            return self._public(row)
    def cancel_all(self):
        with self.lock:
            for row in self._rows.values():self._end(row,"cancelled","cancelled","emergency stop")
    def revoke_actions(self,actions):
        with self.lock:
            for row in self._rows.values():
                if row.state=="waiting_for_user" and row.action in actions:
                    self._end(row,"cancelled","cancelled","approval revoked")
    def snapshot(self):
        with self.lock:
            self._expire()
            return [self._public(r) for r in reversed(list(self._rows.values()))]
