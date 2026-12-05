"""Constraint Guard: deterministic checks of hard limits, with limits read from the *supplied document*
(the fenced `limits` block in resource_limits.md), so the document stays the single source of truth."""
from __future__ import annotations
import json, re
from functools import lru_cache
from . import config as C

_FENCE = re.compile(r"```(\w+)\s*\n(.*?)```", re.S)


@lru_cache(maxsize=None)
def load_block(name: str) -> dict:
    for p in sorted(C.DOCS_DIR.glob("*.md")):
        for lang, body in _FENCE.findall(p.read_text(encoding="utf-8")):
            if lang == name:
                return json.loads(body)
    raise FileNotFoundError(f"fenced block '{name}' not found in {C.DOCS_DIR}")


def limits() -> dict:
    return load_block("limits")


def rubric() -> dict:
    return load_block("rubric")


def _num(x, default=0.0) -> float:
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(x)))
    except ValueError:
        return default


def parse_budget_lines(text: str) -> list[dict]:
    items = []
    for line in str(text).splitlines():
        parts = [p.strip() for p in re.split(r"\||;|\t", line) if p.strip()]
        if len(parts) >= 3:
            items.append({"item": parts[0], "category": parts[1].lower(), "cost": _num(parts[2])})
    return items


def normalize_proposal(raw: dict) -> dict:
    p = {k: (v.strip() if isinstance(v, str) else v) for k, v in raw.items()}
    for k in ("duration_weeks", "team_size"):
        p[k] = int(_num(p.get(k))) if p.get(k) not in (None, "") else None
    for k in ("gpu_hours", "budget_total"):
        p[k] = _num(p.get(k)) if p.get(k) not in (None, "") else None
    hs = p.get("human_subjects", False)
    p["human_subjects"] = hs if isinstance(hs, bool) else str(hs).strip().lower() in ("yes", "true", "1", "y")
    items = p.get("budget_items") or []
    if isinstance(items, str):
        items = parse_budget_lines(items)
    p["budget_items"] = [{"item": str(i.get("item", "")), "category": str(i.get("category", "")).lower(),
                          "cost": _num(i.get("cost"))} for i in items if isinstance(i, dict)]
    if isinstance(p.get("tech_stack"), list):
        p["tech_stack"] = ", ".join(map(str, p["tech_stack"]))
    return p


def missing_fields(p: dict, L: dict | None = None) -> list[str]:
    L = L or limits()
    out = []
    for f in L["required_fields"]:
        v = p.get(f)
        if v is None or v == "" or v == [] or (isinstance(v, str) and len(v.strip()) < 3):
            out.append(f)
    return out


def check_constraints(p: dict, L: dict | None = None) -> list[dict]:
    """Each violation: code, severity (hard|soft), cap (max verdict allowed: REVISE/REJECT/None), message, topic (used to RAG-cite the rule)."""
    L = L or limits()
    v: list[dict] = []

    def add(code, severity, cap, msg, topic):
        v.append({"code": code, "severity": severity, "cap": cap, "message": msg, "topic": topic})

    total = p.get("budget_total")
    items = p.get("budget_items") or []
    if total is not None and total > L["max_budget_inr"]:
        add("BUDGET_CAP", "hard", "REVISE", f"Total budget INR {total:,.0f} exceeds the cap of INR {L['max_budget_inr']:,}.", "maximum total project budget cap")
    if items and total:
        s = sum(i["cost"] for i in items)
        if abs(s - total) / max(total, 1) * 100 > L["budget_tolerance_pct"]:
            add("BUDGET_MISMATCH", "hard", "REVISE", f"Itemised budget sums to INR {s:,.0f} but the declared total is INR {total:,.0f}.", "itemised budget must add up to declared total")
        for cat, cap in L["category_caps_pct"].items():
            cs = sum(i["cost"] for i in items if i["category"] == cat)
            if s and cs / s * 100 > cap:
                add(f"CAT_CAP_{cat.upper()}", "hard", "REVISE", f"{cat.capitalize()} is {cs / s * 100:.0f}% of the budget; the limit is {cap}%.", "budget composition category caps hardware cloud software")
        cont = sum(i["cost"] for i in items if i["category"] == "contingency")
        if s and cont / s * 100 > L["max_contingency_pct"]:
            add("CONTINGENCY", "soft", None, f"Contingency is {cont / s * 100:.0f}% of the budget; the limit is {L['max_contingency_pct']}%.", "contingency limit percent")
        bad = sorted({i["category"] for i in items if i["category"] not in L["allowed_categories"]})
        if bad:
            add("BAD_CATEGORY", "soft", None, f"Unrecognised budget categories: {', '.join(bad)}.", "allowed budget categories")
    if p.get("gpu_hours") is not None and p["gpu_hours"] > L["max_gpu_hours"]:
        add("GPU_HOURS", "hard", "REVISE", f"Requests {p['gpu_hours']:.0f} GPU hours; the limit is {L['max_gpu_hours']} (exceptions need the Head of Department).", "GPU hours compute allocation")
    d = p.get("duration_weeks")
    if d is not None and not (L["min_duration_weeks"] <= d <= L["max_duration_weeks"]):
        add("DURATION", "hard", "REVISE", f"Duration of {d} weeks is outside {L['min_duration_weeks']}-{L['max_duration_weeks']} weeks.", "project duration weeks")
    t = p.get("team_size")
    if t is not None and not (L["min_team"] <= t <= L["max_team"]):
        add("TEAM_SIZE", "hard", "REVISE", f"Team size {t} is outside {L['min_team']}-{L['max_team']}.", "team size students")
    text = " ".join(str(p.get(k, "")) for k in ("title", "abstract", "objectives", "methodology", "tech_stack")).lower()
    if p.get("human_subjects") and not ("ethic" in text or ("consent" in text and "anonymi" in text)):
        add("ETHICS_PLAN", "hard", "REVISE", "Involves human subjects but describes no ethics plan (consent, anonymisation, retention).", "ethics human subjects consent plan")
    hits = [k for k in L["prohibited_keywords"] if k in text]
    if hits:
        add("PROHIBITED", "hard", "REJECT", f"Contains prohibited work: {', '.join(hits)}.", "prohibited work malware surveillance")
    return v
