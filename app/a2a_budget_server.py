"""Budget Reviewer as an independent A2A (Agent2Agent) server -- its own process, own RAG, own CrewAI agent.
Implements the A2A JSON-RPC binding: Agent Card at /.well-known/agent-card.json, `message/send` -> Task with artifacts, `tasks/get`.
Run:  uvicorn app.a2a_budget_server:app --port 9101"""
from __future__ import annotations
import datetime as dt, uuid
from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from . import config as C
from .agents import parse_review, run_budget
from .constraints import check_constraints, normalize_proposal
from .rag import Retriever, cite

PORT = 9101
app = FastAPI(title="ProposalGuard Budget Reviewer (A2A)")
CARD = {
    "protocolVersion": "0.3.0", "name": "Budget Reviewer Agent",
    "description": "Reviews a student project budget against departmental resource limits, with cited evidence retrieved from the supplied policy documents.",
    "url": f"http://localhost:{PORT}/", "preferredTransport": "JSONRPC", "version": "1.0.0",
    "capabilities": {"streaming": False, "pushNotifications": False},
    "defaultInputModes": ["application/json"], "defaultOutputModes": ["application/json"],
    "skills": [{"id": "budget_review", "name": "Budget review",
                "description": "Input: data part {skill:'budget_review', proposal:{...}}. Output: artifact 'budget_review' with verdict, risks, required_changes, evidence, violations.",
                "tags": ["budget", "policy", "rag"], "examples": ["Review the budget of this proposal"]}],
}
TASKS: dict[str, dict] = {}
_R: Retriever | None = None


def _retriever():
    global _R
    if _R is None:
        _R = Retriever()
    return _R


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def budget_table(p: dict) -> str:
    items = p.get("budget_items", [])
    s = sum(i["cost"] for i in items)
    cats: dict[str, float] = {}
    for i in items:
        cats[i["category"]] = cats.get(i["category"], 0) + i["cost"]
    lines = [f"declared total = {p.get('budget_total')}", f"sum of items = {s}"]
    lines += [f"{c}: INR {v:,.0f} ({(v / s * 100 if s else 0):.0f}% of itemised)" for c, v in cats.items()]
    return "\n".join(lines)


def do_review(p: dict) -> dict:
    p = normalize_proposal(p)
    R = _retriever()
    ev: dict[str, dict] = {}
    seen: dict[str, str] = {}
    queries = ["maximum total project budget cap", "budget composition category caps hardware cloud software contingency",
               "hardware procurement justification", "commercial APIs and software cost policy", "GPU hours compute allocation"]
    for q in queries:
        for h in R.search(q, k=2):
            if h["id"] not in seen:
                seen[h["id"]] = f"B{len(seen) + 1}"
                ev[seen[h["id"]]] = {"source": h["source"], "locator": h["locator"], "text": h["text"], "score": h["score"]}
    viol = [v for v in check_constraints(p) if v["code"].startswith(("BUDGET", "CAT_CAP", "CONTINGENCY", "BAD_CAT", "GPU"))]
    for v in viol:
        top = R.search(v["topic"], k=1)
        v["cite"] = cite(top[0]) if top else "n/a"
    review = parse_review(run_budget(p, ev, viol, budget_table(p)))
    return {"review": review, "evidence": ev, "violations": viol}


def _err(rid, code, msg):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": msg}}


@app.get("/.well-known/agent-card.json")
@app.get("/.well-known/agent.json")
def card():
    return CARD


@app.post("/")
async def rpc(req: Request):
    body = await req.json()
    rid, method = body.get("id"), body.get("method")
    if method == "tasks/get":
        t = TASKS.get((body.get("params") or {}).get("id"))
        return {"jsonrpc": "2.0", "id": rid, "result": t} if t else _err(rid, -32001, "Task not found")
    if method != "message/send":
        return _err(rid, -32601, f"Method not found: {method}")
    msg = (body.get("params") or {}).get("message") or {}
    data = next((p.get("data") for p in msg.get("parts", []) if p.get("kind") == "data"), None)
    if not data or data.get("skill") != "budget_review" or "proposal" not in data:
        return _err(rid, -32602, "Expected a data part: {skill:'budget_review', proposal:{...}}")
    task_id, ctx = str(uuid.uuid4()), msg.get("contextId") or str(uuid.uuid4())
    task = {"kind": "task", "id": task_id, "contextId": ctx, "history": [msg]}
    try:
        out = await run_in_threadpool(do_review, data["proposal"])
        task["status"] = {"state": "completed", "timestamp": _now()}
        task["artifacts"] = [{"artifactId": str(uuid.uuid4()), "name": "budget_review", "parts": [{"kind": "data", "data": out}]}]
    except Exception as e:
        task["status"] = {"state": "failed", "timestamp": _now(),
                          "message": {"kind": "message", "role": "agent", "messageId": str(uuid.uuid4()), "parts": [{"kind": "text", "text": f"{e.__class__.__name__}: {e}"}]}}
    TASKS[task_id] = task
    return {"jsonrpc": "2.0", "id": rid, "result": task}
