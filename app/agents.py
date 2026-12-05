"""CrewAI agents. Local LLM only (Ollama). Four distinct agents in the system:
  Proposal Analyst + Technical Reviewer (one collaborating crew, in-process),
  Budget Reviewer (own crew, runs in a SEPARATE process behind A2A),
  Review Chair (synthesises the narrative and 'path to accept').
All prompts demand JSON; anything unparseable is surfaced as parse_failed and escalated, never guessed."""
from __future__ import annotations
from . import config as C
from .constraints import rubric as load_rubric
from .resolution import extract_json, norm_verdict, rubric_score, rubric_verdict


def _llm():
    from crewai import LLM
    return LLM(model=f"ollama/{C.LLM_MODEL}", base_url=C.OLLAMA_URL, temperature=0.1)


def _safe(s) -> str:           # CrewAI treats {x} in task text as a template variable
    return str(s).replace("{", "(").replace("}", ")")


def fmt_proposal(p: dict) -> str:
    items = "\n".join(f"  - {i['item']} | {i['category']} | INR {i['cost']:,.0f}" for i in p.get("budget_items", [])) or "  (none)"
    return _safe(
        f"Title: {p.get('title')}\nAbstract: {p.get('abstract')}\nObjectives: {p.get('objectives')}\n"
        f"Methodology: {p.get('methodology') or '(missing)'}\nTech stack: {p.get('tech_stack')}\n"
        f"Duration: {p.get('duration_weeks')} weeks | Team: {p.get('team_size')} | GPU hours: {p.get('gpu_hours')} | "
        f"Human subjects: {p.get('human_subjects')}\nTotal budget: INR {p.get('budget_total')}\nBudget items:\n{items}")


def fmt_evidence(ev: dict) -> str:
    return _safe("\n".join(f"[{k}] ({v['source']} | {v['locator']}) {v['text'][:600]}" for k, v in ev.items()))


def fmt_violations(viol: list[dict]) -> str:
    if not viol:
        return "None found."
    return _safe("\n".join(f"- [{v['severity'].upper()}] {v['message']} (cite: {v.get('cite', 'n/a')})" for v in viol))


def _agent(role, goal, backstory):
    from crewai import Agent
    return Agent(role=role, goal=goal, backstory=backstory, llm=_llm(), allow_delegation=False, verbose=False)


def _run(agents, tasks):
    from crewai import Crew, Process
    Crew(agents=agents, tasks=tasks, process=Process.sequential, verbose=False).kickoff()
    return [t.output.raw if t.output else "" for t in tasks]


REVIEW_SCHEMA = ('Return ONLY JSON: {"verdict": "ACCEPT or REVISE or REJECT", '
                 '"risks": [{"issue": "short sentence", "evidence_ids": ["E1"]}], '
                 '"required_changes": ["specific change the student must make"]}. '
                 'Cite evidence ids that appear in the EVIDENCE list; never invent ids. '
                 'A hard constraint violation means the verdict can NOT be ACCEPT.')


def run_analyst_and_technical(p, evidence, violations):
    from crewai import Task
    R = load_rubric()
    crit = ", ".join(f'"{k}" ({v["label"]})' for k, v in R["criteria"].items())
    ex = '{"summary": "2 sentences", "scores": {"problem_clarity": {"score": 3, "evidence_ids": ["E1"], "reason": "..."}}, "missing_info": ["..."]}'
    analyst = _agent("Proposal Analyst", "Score the proposal fairly against the departmental rubric using only the retrieved evidence.",
                     "A meticulous academic programme officer who has read thousands of student proposals and never scores without evidence.")
    tech = _agent("Technical Reviewer", "Judge whether the technical plan is feasible within the limits and cite the rules.",
                  "A senior engineer who mentors capstone teams and spots over-ambitious scope immediately.")
    t1 = Task(description=(f"Score this proposal on each rubric criterion (0-5): {crit}.\n\nPROPOSAL:\n{fmt_proposal(p)}\n\n"
                           f"EVIDENCE (the only allowed source of rules):\n{fmt_evidence(evidence)}\n\n"
                           f"CONSTRAINT GUARD FINDINGS (facts, not opinions):\n{fmt_violations(violations)}\n\n"
                           f"Return ONLY JSON shaped like: {ex}. Include all five criteria."),
              expected_output="A single JSON object with summary, scores and missing_info.", agent=analyst)
    t2 = Task(description=(f"Using the analyst's output as context, review TECHNICAL feasibility: stack vs team skill, scope vs duration, "
                           f"compute vs limits, evaluation plan.\n\nPROPOSAL:\n{fmt_proposal(p)}\n\nEVIDENCE:\n{fmt_evidence(evidence)}\n\n"
                           f"CONSTRAINT GUARD FINDINGS:\n{fmt_violations(violations)}\n\n{REVIEW_SCHEMA}"),
              expected_output="A single JSON object with verdict, risks, required_changes.", agent=tech, context=[t1])
    return _run([analyst, tech], [t1, t2])


def run_budget(p, evidence, violations, table: str):
    from crewai import Task
    a = _agent("Budget Reviewer", "Decide whether the budget is justified, itemised correctly and inside departmental limits.",
               "A university finance officer who checks every line against the resource-limits policy.")
    t = Task(description=(f"Review the BUDGET only.\n\nPROPOSAL:\n{fmt_proposal(p)}\n\nCOMPUTED BUDGET TABLE (exact, trust these numbers):\n{_safe(table)}\n\n"
                          f"EVIDENCE (ids start with B):\n{fmt_evidence(evidence)}\n\nCONSTRAINT GUARD FINDINGS:\n{fmt_violations(violations)}\n\n{REVIEW_SCHEMA.replace('E1', 'B1')}"),
             expected_output="A single JSON object with verdict, risks, required_changes.", agent=a)
    return _run([a], [t])[0]


def run_chair(p, rec, reviews_digest: str):
    from crewai import Task
    a = _agent("Review Chair", "Write a clear, fair executive summary and an ordered path for the student to reach ACCEPT.",
               "A department chair who writes feedback students actually act on: specific, kind, ordered by impact.")
    t = Task(description=(f"Final system recommendation: {rec['verdict']}. Notes: {_safe(' '.join(rec['notes']))}\n\nPROPOSAL TITLE: {_safe(p.get('title'))}\n\n"
                          f"REVIEW DIGEST:\n{_safe(reviews_digest)}\n\n"
                          'Return ONLY JSON: {"executive_summary": "3 sentences max", "path_to_accept": ["ordered, concrete step", "..."]}'),
             expected_output="A single JSON object.", agent=a)
    return _run([a], [t])[0]


# ---------- parsing (fail closed) ----------
def parse_analyst(raw: str) -> dict:
    R = load_rubric()
    j = extract_json(raw)
    if not j or not isinstance(j.get("scores"), dict):
        return {"parse_failed": True, "raw": (raw or "")[:300]}
    scores, clean = {}, {}
    for k, v in j["scores"].items():
        if k in R["criteria"] and isinstance(v, dict):
            try:
                s = max(0.0, min(5.0, float(v.get("score"))))
            except (TypeError, ValueError):
                continue
            scores[k] = s
            clean[k] = {"score": s, "evidence_ids": v.get("evidence_ids") or [], "reason": str(v.get("reason", ""))[:300]}
    total = rubric_score(scores, R)
    if total is None:
        return {"parse_failed": True, "raw": (raw or "")[:300]}
    return {"summary": str(j.get("summary", "")), "scores": clean, "weighted_score": total,
            "verdict": rubric_verdict(total, R), "missing_info": j.get("missing_info") or [],
            "unscored": [k for k in R["criteria"] if k not in scores]}


def parse_review(raw: str) -> dict:
    j = extract_json(raw)
    v = norm_verdict(j.get("verdict")) if j else None
    if not v:
        return {"parse_failed": True, "raw": (raw or "")[:300]}
    risks = [{"issue": str(r.get("issue", r)) if isinstance(r, dict) else str(r),
              "evidence_ids": (r.get("evidence_ids") or []) if isinstance(r, dict) else []} for r in (j.get("risks") or [])]
    return {"verdict": v, "risks": risks, "required_changes": [str(x) for x in (j.get("required_changes") or [])]}
