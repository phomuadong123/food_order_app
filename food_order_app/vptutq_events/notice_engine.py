"""Transport-independent durable delivery orchestration with explicit claims.

The store must durably record a claim before each adapter call and only accept
the matching attempt/step. Failure and ambiguous delivery are distinct; an
acknowledged step is never repeated. An interrupted sending attempt stays
unconfirmed until a human reconciliation; it is not automatically reset.
"""
from dataclasses import dataclass
from datetime import datetime
from . import domain as d
from .oa_contract import ACK, REJECTED, UNCERTAIN, Outcome


@dataclass(frozen=True)
class Step:
    name:str
    message:dict|None=None
    file_digest:str|None=None


@dataclass(frozen=True)
class Plan:
    receipt_key:str
    recipient:str
    steps:tuple[Step,...]
    file:tuple[str,bytes]|None=None
    send_before:datetime|None=None

    @property
    def fingerprint(self):
        # Store only a hash of the recipient/message context and file version,
        # never an external UID, file token, content or access token.
        return d.digest([self.receipt_key,self.recipient,self.send_before.isoformat() if self.send_before else None,[
            [step.name,step.message,step.file_digest] for step in self.steps]])


@dataclass(frozen=True)
class Claim:
    ref:tuple[str,str]
    attempt:int
    plan:Plan
    acknowledged:tuple[str,...]


def dispatch(store,ref,adapter,now,*,max_lateness_seconds,clock=None):
    """One bounded due notice, adapter explicitly supplied by trusted caller."""
    if adapter is None:
        return "disabled"
    if type(max_lateness_seconds) is not int or not 0<=max_lateness_seconds<=86400:
        raise ValueError("explicit catch-up policy required")
    current=clock or (lambda:now)
    claim=store.begin(ref,current(),max_lateness_seconds=max_lateness_seconds)
    if claim is None:
        return "not_claimed"
    plan=claim.plan
    names=tuple(step.name for step in plan.steps)
    if not names or len(set(names))!=len(names) or names[:len(claim.acknowledged)]!=claim.acknowledged:
        store.needs_review(claim,"invalid_progress")
        return "needs_review"
    for step in plan.steps[len(claim.acknowledged):]:
        # Never call the adapter without durable matching step ownership.
        claimed=store.claim_step(claim,step.name,current())
        if claimed is not True:
            return "needs_review" if claimed=="held" else "not_claimed"
        # The claim commit itself may have crossed the business deadline.
        # Check again immediately before the provider call, not only before
        # acquiring locks; this step was never invoked externally.
        if plan.send_before is not None and current()>=plan.send_before:
            store.needs_review(claim,"response_window_closed")
            return "needs_review"
        try:
            if step.file_digest:
                if not plan.file:
                    raise ValueError("missing pinned file")
                from hashlib import sha256
                filename,body=plan.file
                if sha256(body).hexdigest()!=step.file_digest:
                    raise ValueError("file drift")
                outcome=adapter.send_file(plan.recipient,filename,body)
            else:
                outcome=adapter.send(plan.recipient,step.message)
            if not isinstance(outcome,Outcome) or outcome.state not in (ACK,REJECTED,UNCERTAIN):
                outcome=Outcome(UNCERTAIN)
        except Exception:
            outcome=Outcome(UNCERTAIN)
        finish_outcome=getattr(type(store),"finish_outcome",None)
        finished=(store.finish_outcome(claim,step.name,outcome,current()) if callable(finish_outcome)
                  else store.finish_step(claim,step.name,outcome.state,current()))
        if not finished:return "needs_review"
        if outcome.state==REJECTED:
            return "failed"
        if outcome.state==UNCERTAIN:
            return "needs_review"
    return "pending_verification" if callable(getattr(type(store),"finish_outcome",None)) else "sent"


def run_due(store,adapter,now,*,max_lateness_seconds,limit=100,clock=None):
    if adapter is None:
        return {"disabled":True,"attempted":0}
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError("invalid due batch")
    refs=store.due(now,limit)
    if len(refs)>limit or len(set(refs))!=len(refs):
        raise ValueError("invalid due selection")
    counts={}
    for ref in refs:
        try:
            result=dispatch(store,ref,adapter,now,max_lateness_seconds=max_lateness_seconds,clock=clock)
        except Exception:
            isolate=getattr(type(store),"isolate_exception",None)
            if not callable(isolate):raise
            store.isolate_exception(ref)
            result="notice_worker_interrupted"
        counts[result]=counts.get(result,0)+1
    return {"disabled":False,"attempted":len(refs),"outcomes":counts}
