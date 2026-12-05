"""FastAPI service: n8n submits here; mentors decide here; n8n reports email receipt here.
Run:  uvicorn app.api:app --port 8000"""
from __future__ import annotations
import re, threading, uuid
from fastapi import Depends, FastAPI, Header, HTTPException
from langgraph.types import Command
from pydantic import BaseModel
from . import config as C, db
from .constraints import normalize_proposal
from .graph import build_graph

app = FastAPI(title="ProposalGuard")
_graph = None
_lock = threading.Lock()          # one graph run at a time: a single local LLM is the bottleneck anyway


def graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def auth(x_api_key: str = Header(default="")):
    if x_api_key != C.API_KEY:
        raise HTTPException(401, "bad API key")


class Decision(BaseModel):
    mentor: str
    decision: str                   # approve | override | discard
    verdict: str | None = None      # required for override, or when the draft is escalated
    notes: str = ""


class Receipt(BaseModel):
    verified: bool
    message_id: str | None = None
    detail: str = ""


def _cfg(sid):
    return {"configurable": {"thread_id": sid}}


@app.get("/health")
def health():
    return {"ok": True, "model": C.LLM_MODEL}


@app.post("/submissions", dependencies=[Depends(auth)])
def submit(raw: dict):
    p = normalize_proposal(raw)
    sid = p.get("submission_id") if re.fullmatch(r"PG-[A-Za-z0-9]{4,16}", str(p.get("submission_id", ""))) else "PG-" + uuid.uuid4().hex[:8]
    db.create(sid, p)
    try:
        with _lock:
            graph().invoke({"submission_id": sid, "proposal": p, "escalations": [], "trace": []}, _cfg(sid))
            st = graph().get_state(_cfg(sid)).values
    except Exception as e:
        db.update(sid, status="FAILED")
        db.audit(sid, "failed", str(e))
        raise HTTPException(500, f"workflow failed: {e}")
    d = st["draft"]
    db.update(sid, status="PENDING_MENTOR", verdict=d["verdict"], escalated=int(d["escalated"]), draft={**d, "escalations": st.get("escalations", []), "trace": st["trace"],
              "evidence": {**st.get("evidence", {}), **st.get("budget_evidence", {})}, "constraints": st["constraints"]})
    db.audit(sid, "awaiting_mentor", f"verdict={d['verdict']} escalated={d['escalated']}")
    return {"submission_id": sid, "title": p["title"], "mentor_email": p["mentor_email"], "student_email": p["student_email"],
            "verdict": d["verdict"], "escalated": d["escalated"], "status": "PENDING_MENTOR"}


@app.get("/records", dependencies=[Depends(auth)])
def records(status: str | None = None):
    return [{k: r[k] for k in ("id", "title", "status", "verdict", "escalated", "student_email", "mentor_email", "created_at")} for r in db.list_records(status)]


@app.get("/records/{sid}", dependencies=[Depends(auth)])
def record(sid: str):
    r = db.get(sid)
    if not r:
        raise HTTPException(404)
    r["audit"] = db.audit_log(sid)
    return r


@app.post("/records/{sid}/decision", dependencies=[Depends(auth)])
def decide(sid: str, d: Decision):
    r = db.get(sid)
    if not r or r["status"] != "PENDING_MENTOR":
        raise HTTPException(409, "record is not awaiting a mentor decision")
    if d.decision not in ("approve", "override", "discard"):
        raise HTTPException(422, "decision must be approve | override | discard")
    escalated = bool(r["escalated"]) or r["verdict"] == "PENDING_HUMAN"
    if d.decision != "discard" and (d.decision == "override" or escalated):
        if d.verdict not in ("ACCEPT", "REVISE", "REJECT"):
            raise HTTPException(422, "an escalated or overridden evaluation needs your own verdict (ACCEPT/REVISE/REJECT)")
        if len(d.notes.strip()) < 10:
            raise HTTPException(422, "notes (min 10 chars) are required when you override or resolve an escalation")
    payload = {"mentor": d.mentor, "decision": "override" if (escalated and d.decision == "approve") else d.decision, "verdict": d.verdict, "notes": d.notes}
    with _lock:
        graph().invoke(Command(resume=payload), _cfg(sid))
        st = graph().get_state(_cfg(sid)).values
    db.audit(sid, f"mentor_{payload['decision']}", f"{d.mentor}: {d.notes}")
    if payload["decision"] == "discard":
        db.update(sid, status="DISCARDED")
        return {"status": "DISCARDED"}
    db.update(sid, status=st["status"], verdict=st["final"]["verdict"], final=st["final"])
    return {"status": st["status"], "verdict": st["final"]["verdict"]}


@app.post("/records/{sid}/receipt", dependencies=[Depends(auth)])
def receipt(sid: str, r: Receipt):
    if not db.get(sid):
        raise HTTPException(404)
    db.update(sid, status="DELIVERED_VERIFIED" if r.verified else "DELIVERY_UNVERIFIED", receipt=r.model_dump())
    db.audit(sid, "receipt", f"verified={r.verified} {r.detail}")
    return {"ok": True}
