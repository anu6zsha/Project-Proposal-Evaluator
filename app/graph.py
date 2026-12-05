"""LangGraph workflow: shared state, conditional routing, parallel fan-out/join, human-in-the-loop interrupt.

START -> intake --(complete)--> retrieve --+--> crew_review (Analyst+Technical, CrewAI) --+--> reconcile -> draft_report -> mentor_gate -> finalize -> deliver -> END
            \\--(incomplete)--> skip_reviews ------------------------------------------------>/ (to draft_report)   +--> budget_review (A2A, separate process) --+      \\--(discard)--> END
"""
from __future__ import annotations
import operator, sqlite3, time
from typing import Annotated, TypedDict
import httpx
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from . import config as C, db
from .a2a_client import A2AError, call_skill
from .agents import parse_analyst, parse_review, run_analyst_and_technical, run_chair
from .constraints import check_constraints, limits, missing_fields, rubric
from .rag import cite, get_retriever
from .resolution import RANK, grounding, resolve
from .similarity import find_duplicate


class S(TypedDict, total=False):
    submission_id: str
    proposal: dict
    constraints: list
    missing: list
    duplicate: dict
    evidence: dict
    coverage: dict
    analyst: dict
    technical: dict
    budget: dict
    budget_evidence: dict
    reconciliation: dict
    draft: dict
    human: dict
    final: dict
    status: str
    escalations: Annotated[list, operator.add]     # reducers: parallel branches may both append
    trace: Annotated[list, operator.add]


def T(node, msg):
    return {"ts": round(time.time(), 1), "node": node, "msg": msg}


# ------------------------------------------------------------------ nodes
def intake(s: S):
    p, L, R = s["proposal"], limits(), get_retriever()
    viol = check_constraints(p, L)
    for v in viol:                                   # every rule is cited from the RAG index, not hard-coded
        h = R.search(v["topic"], k=1)
        v["cite"] = cite(h[0]) if h else "no matching rule found"
    miss = missing_fields(p, L)
    dup = find_duplicate(p, db.past_proposals(s["submission_id"]))
    esc = []
    if miss:
        esc.append(f"Missing required information: {', '.join(miss)}. The system will not guess it.")
    if dup and dup["score"] >= C.DUPLICATE_MIN:
        esc.append(f"Possible duplicate of {dup['other_id']} ('{dup['other_title']}', similarity {dup['score']}).")
    return {"constraints": viol, "missing": miss, "duplicate": dup, "escalations": esc,
            "trace": [T("intake", f"{len(viol)} constraint finding(s), missing={miss}, duplicate={dup and dup['score']}")]}


def route_after_intake(s: S):
    return "skip" if s["missing"] else "retrieve"


def retrieve(s: S):
    R, p, ev, seen, cov = get_retriever(), s["proposal"], {}, {}, {}

    def add(hits):
        for h in hits:
            if h["id"] not in seen:
                seen[h["id"]] = f"E{len(seen) + 1}"
                ev[seen[h["id"]]] = {"source": h["source"], "locator": h["locator"], "text": h["text"], "score": h["score"]}
    for k, c in rubric()["criteria"].items():
        hits = R.search(f"{c['label']} rubric criterion scoring", k=2)
        cov[k] = hits[0]["score"] if hits else 0.0
        add(hits)
    for q in (f"technical feasibility technology policy {p.get('tech_stack', '')}", "GPU hours compute allocation",
              "project duration weeks team size", "evaluation baseline metric expectations", "ethics human subjects consent", "data and privacy licence"):
        add(R.search(q, k=2))
    return {"evidence": ev, "coverage": cov, "trace": [T("retrieve", f"{len(ev)} passages retrieved; weakest rubric coverage={min(cov.values()):.2f}")]}


def crew_review(s: S):
    try:
        a_raw, t_raw = run_analyst_and_technical(s["proposal"], s["evidence"], s["constraints"])
        return {"analyst": parse_analyst(a_raw), "technical": parse_review(t_raw), "trace": [T("crew_review", "Analyst + Technical Reviewer finished (CrewAI)")]}
    except Exception as e:
        err = {"error": f"{e.__class__.__name__}: {e}"}
        return {"analyst": err, "technical": err, "trace": [T("crew_review", f"failed: {e}")]}


def budget_review(s: S):
    try:
        r = call_skill("budget_review", {"proposal": s["proposal"]})
        d = r["data"]
        return {"budget": d["review"], "budget_evidence": d["evidence"],
                "trace": [T("budget_review", f"A2A agent '{r['agent']}' returned task {r['task_id'][:8]}")]}
    except A2AError as e:
        return {"budget": {"error": str(e)}, "budget_evidence": {}, "trace": [T("budget_review", f"A2A failure: {e}")]}


def reconcile(s: S):
    esc, votes = [], {}
    ids = set(s.get("evidence", {})) | set(s.get("budget_evidence", {}))
    cleaned = {}
    for name in ("analyst", "technical", "budget"):
        r = s.get(name) or {}
        if r.get("error") or r.get("parse_failed"):
            esc.append(f"{name.capitalize()} review unavailable ({r.get('error') or 'model returned invalid JSON'}); cannot be replaced by a guess.")
            cleaned[name] = r
            continue
        r, g = grounding(r, ids)
        r["grounding"] = g
        cleaned[name] = r
        votes[name] = r["verdict"]
        if g["total"] == 0 or g["ratio"] < C.GROUNDING_MIN:
            esc.append(f"{name.capitalize()} findings are weakly grounded ({g['grounded']}/{g['total']} cite retrieved evidence).")
    weak = [k for k, v in (s.get("coverage") or {}).items() if v < C.EVIDENCE_MIN]
    if weak:
        esc.append(f"No usable rubric evidence retrieved for: {', '.join(weak)}.")
    rec = resolve(votes, s.get("constraints", []))
    if rec["unresolved"] and len(votes) >= 2:
        esc.append("Unresolved reviewer conflict: " + ", ".join(f"{a}={v}" for a, v in votes.items()) + ".")
    return {**cleaned, "reconciliation": rec, "escalations": esc,
            "trace": [T("reconcile", f"votes={votes} -> {rec['verdict']} (capped_by={rec['capped_by']})")]}


def skip_reviews(s: S):
    rec = {"verdict": "PENDING_HUMAN", "median_verdict": None, "votes": {}, "spread": None, "unresolved": True, "capped_by": [],
           "dissent": [], "notes": ["Reviews skipped: the proposal is incomplete, so LLM reviewers were not run."]}
    return {"reconciliation": rec, "evidence": {}, "budget_evidence": {}, "trace": [T("skip_reviews", "routed straight to human: incomplete proposal")]}


def _cites(ids, ev):
    return "; ".join(f"[{i}] {ev[i]['source']} | {ev[i]['locator']}" for i in ids if i in ev)


def draft_report(s: S):
    p, rec, ev = s["proposal"], s["reconciliation"], {**s.get("evidence", {}), **s.get("budget_evidence", {})}
    esc = s.get("escalations", [])
    changes, risks = [], []
    for name in ("technical", "budget"):
        r = s.get(name) or {}
        changes += r.get("required_changes", [])
        risks += [(name, x) for x in r.get("risks", [])]
    digest = "\n".join([f"Rubric score {s.get('analyst', {}).get('weighted_score')}", *[f"{n}: {x['issue']}" for n, x in risks],
                        *[f"Constraint: {v['message']}" for v in s["constraints"]]])
    summary, path = "", []
    if not s["missing"]:
        try:
            from .resolution import extract_json
            j = extract_json(run_chair(p, rec, digest)) or {}
            summary, path = str(j.get("executive_summary", "")), [str(x) for x in j.get("path_to_accept", [])]
        except Exception as e:
            summary = f"(Chair agent unavailable: {e})"
    if not path:   # deterministic fallback so the student always gets a usable plan
        path = list(dict.fromkeys([v["message"] for v in s["constraints"] if v["severity"] == "hard"] + changes))
    if s["missing"]:
        path = [f"Provide the missing field: {m}" for m in s["missing"]] + path

    md = [f"# Evaluation Draft: {p.get('title')}", f"*Submission {s['submission_id']} · {p.get('student_name')} · mentor {p.get('mentor_name')}*", "",
          f"## System recommendation: **{rec['verdict']}**" + ("  ⚠ ESCALATED TO MENTOR" if esc else ""), summary, ""]
    if esc:
        md += ["### Why a human must decide", *[f"- {e}" for e in esc], ""]
    a = s.get("analyst") or {}
    if a.get("scores"):
        md += [f"### Rubric (weighted {a['weighted_score']}/5 → {a['verdict']})", "| Criterion | Score | Evidence | Reason |", "|---|---|---|---|"]
        for k, v in a["scores"].items():
            md.append(f"| {rubric()['criteria'][k]['label']} | {v['score']:g} | {_cites(v['evidence_ids'], ev) or '—'} | {v['reason']} |")
        md.append("")
    md += ["### Constraint guard (deterministic)"]
    md += [f"- **{v['severity'].upper()}** {v['message']} — _{v['cite']}_" for v in s["constraints"]] or ["- No violations."]
    md += ["", "### Reviewer panel and conflict resolution", "| Agent | Verdict |", "|---|---|"]
    md += [f"| {k} | {v} |" for k, v in rec["votes"].items()] or ["| — | — |"]
    md += ["", *[f"- {n}" for n in rec["notes"]], ""]
    if risks:
        md += ["### Key risks"] + [f"- ({n}) {x['issue']} — {_cites(x['evidence_ids'], ev) or '_no citation_'}" for n, x in risks] + [""]
    md += ["### Path to ACCEPT", *[f"{i}. {x}" for i, x in enumerate(path, 1)], "", "### Evidence appendix"]
    used = sorted({i for r in (a, s.get("technical") or {}, s.get("budget") or {}) for f in (list(r.get("scores", {}).values()) + r.get("risks", [])) for i in f.get("evidence_ids", [])})
    md += [f"- **[{i}]** {ev[i]['source']} | {ev[i]['locator']}: {ev[i]['text'][:160].strip()}…" for i in used if i in ev] or ["- (none cited)"]
    return {"draft": {"verdict": rec["verdict"], "escalated": bool(esc), "report_md": "\n".join(md), "path_to_accept": path,
                      "citations": [f"{ev[i]['source']} | {ev[i]['locator']}" for i in used if i in ev]},
            "trace": [T("draft_report", f"draft ready, escalated={bool(esc)}")]}


def mentor_gate(s: S):
    """Pauses the graph. State is checkpointed; resumes when the mentor decision arrives via the API."""
    d = s["draft"]
    decision = interrupt({"submission_id": s["submission_id"], "verdict": d["verdict"], "escalated": d["escalated"], "escalations": s.get("escalations", [])})
    return {"human": decision, "trace": [T("mentor_gate", f"mentor {decision.get('mentor')} decided: {decision.get('decision')}")]}


def route_after_gate(s: S):
    return "discard" if s["human"]["decision"] == "discard" else "finalize"


def finalize(s: S):
    h, d, p = s["human"], s["draft"], s["proposal"]
    verdict = h["verdict"] if h["decision"] == "override" or d["verdict"] == "PENDING_HUMAN" else d["verdict"]
    sid = s["submission_id"]
    cites = "\n".join(f"  - {c}" for c in dict.fromkeys(d["citations"])) or "  - (see report)"
    text = (f"Dear {p.get('student_name')},\n\nYour project proposal \"{p.get('title')}\" ({sid}) has been evaluated and APPROVED for release by your mentor {h['mentor']}.\n\n"
            f"FINAL VERDICT: {verdict}\n\nMentor note: {h.get('notes') or '(none)'}\n\nPath to ACCEPT:\n" +
            "\n".join(f"  {i}. {x}" for i, x in enumerate(d["path_to_accept"], 1)) +
            f"\n\nRules applied (source | section):\n{cites}\n\n— ProposalGuard")
    final = {"verdict": verdict, "mentor": h["mentor"], "notes": h.get("notes", ""), "decision": h["decision"], "approved_at": time.time(),
             "overrode_system": verdict != d["verdict"], "to": p["student_email"], "cc": p["mentor_email"],
             "subject": f"[{sid}] ProposalGuard result: {verdict} - {p.get('title')}", "text": text,
             "report_md": d["report_md"] + f"\n\n---\n### Mentor decision\n**{h['mentor']}** — {h['decision']} → **{verdict}**. {h.get('notes', '')}"}
    return {"final": final, "trace": [T("finalize", f"final verdict {verdict}, overrode_system={final['overrode_system']}")]}


def deliver(s: S):
    f = s["final"]
    try:
        r = httpx.post(C.N8N_APPROVED_WEBHOOK, headers={"X-PG-Secret": C.API_KEY}, timeout=30,
                       json={"submission_id": s["submission_id"], **{k: f[k] for k in ("to", "cc", "subject", "text", "verdict", "mentor")}})
        r.raise_for_status()
        return {"status": "DELIVERY_REQUESTED", "trace": [T("deliver", "n8n delivery webhook accepted the job")]}
    except Exception as e:
        return {"status": "DELIVERY_FAILED", "trace": [T("deliver", f"n8n webhook failed: {e}")]}


def build_graph():
    g = StateGraph(S)
    for n, f in [("intake", intake), ("retrieve", retrieve), ("crew_review", crew_review), ("budget_review", budget_review), ("reconcile", reconcile),
                 ("skip_reviews", skip_reviews), ("draft_report", draft_report), ("mentor_gate", mentor_gate), ("finalize", finalize), ("deliver", deliver)]:
        g.add_node(n, f)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", route_after_intake, {"retrieve": "retrieve", "skip": "skip_reviews"})
    g.add_edge("retrieve", "crew_review")
    g.add_edge("retrieve", "budget_review")          # parallel fan-out
    g.add_edge(["crew_review", "budget_review"], "reconcile")   # join
    g.add_edge("reconcile", "draft_report")
    g.add_edge("skip_reviews", "draft_report")
    g.add_edge("draft_report", "mentor_gate")
    g.add_conditional_edges("mentor_gate", route_after_gate, {"finalize": "finalize", "discard": END})
    g.add_edge("finalize", "deliver")
    g.add_edge("deliver", END)
    conn = sqlite3.connect(C.CHECKPOINT_DB, check_same_thread=False)
    return g.compile(checkpointer=SqliteSaver(conn))
