"""Duplicate-proposal detector: TF-IDF cosine against earlier submissions (prevents recycled or double-submitted projects)."""
import math
from collections import Counter
from .rag import tokens

STOP = set("a an the and or of to in for on with by is are we our this that it as be from at will using use".split())


def _vec(text):
    return Counter(t for t in tokens(text) if t not in STOP and len(t) > 2)


def proposal_text(p: dict) -> str:
    return " ".join(str(p.get(k, "")) for k in ("title", "abstract", "objectives", "methodology", "tech_stack"))


def find_duplicate(p: dict, past: list[dict]) -> dict | None:
    if not past:
        return None
    docs = [_vec(proposal_text(p))] + [_vec(proposal_text(q["proposal"])) for q in past]
    n = len(docs)
    df = Counter()
    for d in docs:
        df.update(d.keys())
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}

    def w(d):
        return {t: f * idf[t] for t, f in d.items()}

    def cos(a, b):
        num = sum(a[t] * b.get(t, 0) for t in a)
        den = math.sqrt(sum(x * x for x in a.values())) * math.sqrt(sum(x * x for x in b.values()))
        return num / den if den else 0.0

    me = w(docs[0])
    best = max(((cos(me, w(d)), q) for d, q in zip(docs[1:], past)), key=lambda x: x[0])
    return {"score": round(best[0], 3), "other_id": best[1]["id"], "other_title": best[1]["proposal"].get("title", "")}
