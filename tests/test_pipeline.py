"""Offline tests: LLM / A2A / n8n are stubbed so the policy, routing, interrupt and approval rules are verified without Ollama.
Run: pytest -q"""
import json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PG_API_KEY"] = "test-key"
tmp = tempfile.mkdtemp()

import app.config as C
C.DATA_DIR = Path(tmp); C.DB_PATH = Path(tmp) / "t.db"; C.CHECKPOINT_DB = Path(tmp) / "c.db"
import app.rag as rag
rag.C.DATA_DIR = Path(tmp)
rag.embed = lambda texts: (_ for _ in ()).throw(RuntimeError("no ollama in tests"))    # force BM25 path
from fastapi.testclient import TestClient
from app import graph as G, api, constraints as K
from app.resolution import resolve, grounding

H = {"x-api-key": "test-key"}
def load(n): return json.load(open(ROOT / "samples" / n))


def fake_crew(verdict_t, scores):
    def f(p, ev, viol):
        e = next(iter(ev))
        a = {"summary": "s", "scores": {k: {"score": v, "evidence_ids": [e], "reason": "r"} for k, v in scores.items()}, "missing_info": []}
        t = {"verdict": verdict_t, "risks": [{"issue": "scope", "evidence_ids": [e]}], "required_changes": ["trim scope"]}
        return json.dumps(a), json.dumps(t)
    return f

GOOD = dict(problem_clarity=4.5, novelty_value=4, technical_feasibility=4, methodology=4.5, deliverables_impact=4)

def stub(monkeypatch, tech, budget, scores=GOOD):
    monkeypatch.setattr(G, "run_analyst_and_technical", fake_crew(tech, scores))
    monkeypatch.setattr(G, "run_chair", lambda *a: json.dumps({"executive_summary": "ok", "path_to_accept": ["do X"]}))
    monkeypatch.setattr(G, "call_skill", lambda *a, **k: {"agent": "Budget Reviewer Agent", "task_id": "t" * 12, "data": {
        "review": {"verdict": budget, "risks": [{"issue": "budget", "evidence_ids": ["B1"]}], "required_changes": ["cut hardware"]},
        "evidence": {"B1": {"source": "resource_limits.md", "locator": "§ Budget Cap", "text": "cap", "score": 1}}, "violations": []}})
    sent = []
    monkeypatch.setattr(G.httpx, "post", lambda url, **k: sent.append(k["json"]) or type("R", (), {"raise_for_status": lambda s: None})())
    return sent


def test_rag_cites_section():
    r = rag.Retriever(use_embeddings=False)
    h = r.search("maximum total project budget cap", k=1)[0]
    assert h["source"] == "resource_limits.md" and "Budget Cap" in h["locator"]


def test_constraints_cap_beats_reviewers():
    v = K.check_constraints(K.normalize_proposal(load("conflict_overbudget.json")))
    out = resolve({"analyst": "ACCEPT", "technical": "ACCEPT", "budget": "ACCEPT"}, v)
    assert out["verdict"] == "REVISE" and "BUDGET_CAP" in out["capped_by"]


def test_prohibited_rejects():
    p = K.normalize_proposal(load("good_proposal.json")); p["abstract"] += " Includes a keylogger."
    assert resolve({"a": "ACCEPT", "b": "ACCEPT"}, K.check_constraints(p))["verdict"] == "REJECT"


def test_grounding_strips_fake_ids():
    r, g = grounding({"risks": [{"issue": "x", "evidence_ids": ["E1", "E99"]}, {"issue": "y", "evidence_ids": []}]}, {"E1"})
    assert g["invalid_ids"] == 1 and g["ratio"] == 0.5


def test_happy_path_needs_mentor_then_emails(monkeypatch):
    sent = stub(monkeypatch, "ACCEPT", "ACCEPT")
    c = TestClient(api.app)
    r = c.post("/submissions", json=load("good_proposal.json"), headers=H).json()
    assert r["status"] == "PENDING_MENTOR" and r["verdict"] == "ACCEPT" and not r["escalated"] and not sent   # nothing sent before approval
    d = c.post(f"/records/{r['submission_id']}/decision", json={"mentor": "Dr. Mehta", "decision": "approve"}, headers=H).json()
    assert d["status"] == "DELIVERY_REQUESTED" and sent[0]["subject"].startswith(f"[{r['submission_id']}]")
    c.post(f"/records/{r['submission_id']}/receipt", json={"verified": True, "message_id": "m1"}, headers=H)
    assert c.get(f"/records/{r['submission_id']}", headers=H).json()["status"] == "DELIVERED_VERIFIED"


def test_conflict_escalates_and_mentor_must_decide(monkeypatch):
    stub(monkeypatch, "ACCEPT", "REJECT")
    c = TestClient(api.app)
    r = c.post("/submissions", json=load("conflict_overbudget.json"), headers=H).json()
    assert r["escalated"] and r["verdict"] == "REVISE"
    bad = c.post(f"/records/{r['submission_id']}/decision", json={"mentor": "m", "decision": "approve"}, headers=H)
    assert bad.status_code == 422
    ok = c.post(f"/records/{r['submission_id']}/decision", json={"mentor": "m", "decision": "approve", "verdict": "REVISE", "notes": "Trim scope and budget."}, headers=H)
    assert ok.status_code == 200


def test_incomplete_routes_to_human_without_llm(monkeypatch):
    sent = stub(monkeypatch, "ACCEPT", "ACCEPT")
    monkeypatch.setattr(G, "run_analyst_and_technical", lambda *a: (_ for _ in ()).throw(AssertionError("LLM must not run")))
    c = TestClient(api.app)
    r = c.post("/submissions", json=load("vague_incomplete.json"), headers=H).json()
    assert r["verdict"] == "PENDING_HUMAN" and r["escalated"]


def test_a2a_down_is_escalated(monkeypatch):
    stub(monkeypatch, "ACCEPT", "ACCEPT")
    def boom(*a, **k): raise G.A2AError("connection refused")
    monkeypatch.setattr(G, "call_skill", boom)
    r = TestClient(api.app).post("/submissions", json=load("good_proposal.json"), headers=H).json()
    assert r["escalated"]
