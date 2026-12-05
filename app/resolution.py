"""Verdict resolution + grounding verification. Pure functions (no LLM) so the policy is auditable and testable."""
from __future__ import annotations
import json, re

RANK = {"REJECT": 0, "REVISE": 1, "ACCEPT": 2}
NAME = {v: k for k, v in RANK.items()}


def norm_verdict(v) -> str | None:
    s = str(v or "").upper()
    for k in ("ACCEPT", "REVISE", "REJECT"):
        if k in s:
            return k
    return None


def extract_json(text: str) -> dict | None:
    if not text:
        return None
    t = re.sub(r"```(?:json)?", "", str(text))
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    s = t[a:b + 1]
    for cand in (s, re.sub(r",\s*([}\]])", r"\1", s)):
        try:
            j = json.loads(cand)
            return j if isinstance(j, dict) else None
        except json.JSONDecodeError:
            continue
    return None


def rubric_score(scores: dict, rubric: dict) -> float | None:
    got = {k: v for k, v in scores.items() if k in rubric["criteria"] and isinstance(v, (int, float))}
    if len(got) < 3:
        return None
    wsum = sum(rubric["criteria"][k]["weight"] for k in got)
    return round(sum(rubric["criteria"][k]["weight"] * got[k] for k in got) / wsum, 2)


def rubric_verdict(score: float, rubric: dict) -> str:
    t = rubric["thresholds"]
    return "ACCEPT" if score >= t["accept"] else "REVISE" if score >= t["revise"] else "REJECT"


def resolve(votes: dict[str, str], violations: list[dict]) -> dict:
    """votes: {agent: verdict}. Policy:
    1. Median vote (lower median if only two) -> robust to one noisy reviewer.
    2. Spread of 2 (ACCEPT vs REJECT in the room) is an UNRESOLVED conflict -> human.
    3. Hard constraint violations CAP the result; a reviewer cannot argue past them."""
    notes: list[str] = []
    if len(votes) < 2:
        return {"verdict": "PENDING_HUMAN", "median_verdict": None, "votes": votes, "spread": None,
                "unresolved": True, "capped_by": [], "dissent": [], "notes": ["Fewer than two valid reviews."]}
    ranks = sorted(RANK[v] for v in votes.values())
    median = ranks[(len(ranks) - 1) // 2]
    spread = ranks[-1] - ranks[0]
    final = median
    caps = [(RANK[v["cap"]], v["code"]) for v in violations if v["severity"] == "hard" and v.get("cap")]
    capped_by: list[str] = []
    if caps:
        lowest = min(c for c, _ in caps)
        if lowest < final:
            final = lowest
            capped_by = [code for c, code in caps if c == lowest]
            notes.append(f"Constraint guard capped the verdict at {NAME[lowest]} ({', '.join(capped_by)}); reviewer votes cannot override hard limits.")
        for agent, v in votes.items():
            if RANK[v] > lowest:
                notes.append(f"{agent} voted {v}, which contradicts hard constraint(s); vote overruled.")
    dissent = [a for a, v in votes.items() if RANK[v] != final]
    if spread == 2:
        notes.append("Reviewers are split between ACCEPT and REJECT; this conflict is not resolved automatically.")
    elif spread == 1:
        notes.append(f"Reviewers differ by one level; median vote {NAME[median]} used.")
    return {"verdict": NAME[final], "median_verdict": NAME[median], "votes": votes, "spread": spread,
            "unresolved": spread == 2, "capped_by": capped_by, "dissent": dissent, "notes": notes}


def grounding(review: dict, valid_ids: set[str]) -> tuple[dict, dict]:
    """Strip evidence ids that were not actually retrieved (hallucinated citations) and measure how many findings are grounded."""
    r = json.loads(json.dumps(review))
    findings = []
    if isinstance(r.get("risks"), list):
        findings += r["risks"]
    if isinstance(r.get("scores"), dict):
        findings += [v for v in r["scores"].values() if isinstance(v, dict)]
    total = grounded = invalid = 0
    for f in findings:
        ids = f.get("evidence_ids") or []
        ids = ids if isinstance(ids, list) else [ids]
        good = [i for i in map(str, ids) if i in valid_ids]
        invalid += len(ids) - len(good)
        f["evidence_ids"] = good
        total += 1
        grounded += bool(good)
    return r, {"total": total, "grounded": grounded, "invalid_ids": invalid, "ratio": round(grounded / total, 2) if total else 0.0}
