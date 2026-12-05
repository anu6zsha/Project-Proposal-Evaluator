"""Hybrid RAG over the supplied documents (.md/.txt by section, .pdf by page).
Dense embeddings (Ollama) + BM25 lexical scoring; falls back to BM25 alone if embeddings are unavailable.
Every hit carries source + locator so answers can cite 'file | § Section' or 'file | p.N'."""
from __future__ import annotations
import hashlib, math, re, threading
from collections import Counter
from pathlib import Path
import httpx
import numpy as np
from . import config as C

_TOK = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    return _TOK.findall(text.lower())


def _split_long(text: str, limit: int = 900) -> list[str]:
    out, cur = [], ""
    for p in [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]:
        if cur and len(cur) + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}".strip()
    if cur:
        out.append(cur)
    return out


def chunk_markdown(path: Path) -> list[dict]:
    heads: list[str] = []
    buf: list[str] = []
    chunks: list[dict] = []
    in_fence = False

    def flush():
        body = "\n".join(buf).strip()
        if not body:
            return
        h = heads[1:] or heads
        loc = "§ " + " > ".join(h[-2:]) if h else "§ Preamble"
        for part in _split_long(body):
            chunks.append({"source": path.name, "locator": loc, "text": part})

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            flush()
            buf.clear()
            level = len(m.group(1))
            heads[:] = heads[: level - 1] + [m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    return chunks


def chunk_pdf(path: Path) -> list[dict]:
    from pypdf import PdfReader
    out = []
    for i, page in enumerate(PdfReader(str(path)).pages, start=1):
        for part in _split_long(page.extract_text() or ""):
            out.append({"source": path.name, "locator": f"p.{i}", "text": part})
    return out


def load_chunks(docs_dir: Path) -> list[dict]:
    chunks: list[dict] = []
    for p in sorted(docs_dir.iterdir()):
        if p.suffix.lower() in (".md", ".txt"):
            chunks += chunk_markdown(p)
        elif p.suffix.lower() == ".pdf":
            chunks += chunk_pdf(p)
    for n, c in enumerate(chunks):
        c["id"] = f"{c['source']}#{n}"
    return chunks


def embed(texts: list[str]) -> np.ndarray:
    vecs = []
    for i in range(0, len(texts), 32):
        r = httpx.post(f"{C.OLLAMA_URL}/api/embed", json={"model": C.EMBED_MODEL, "input": texts[i:i + 32]}, timeout=120)
        r.raise_for_status()
        vecs += r.json()["embeddings"]
    return np.array(vecs, dtype=np.float32)


def cite(hit: dict) -> str:
    return f"{hit['source']} | {hit['locator']}"


class Retriever:
    def __init__(self, docs_dir: Path | None = None, use_embeddings: bool = True):
        self.docs_dir = Path(docs_dir or C.DOCS_DIR)
        self.chunks = load_chunks(self.docs_dir)
        if not self.chunks:
            raise RuntimeError(f"No documents found in {self.docs_dir}")
        self._init_bm25()
        self.emb = self._load_embeddings() if use_embeddings else None

    # ---- lexical ----
    def _init_bm25(self):
        self.tf = [Counter(tokens(c["text"] + " " + c["locator"])) for c in self.chunks]
        self.dl = np.array([sum(t.values()) for t in self.tf], dtype=float)
        self.avg = float(self.dl.mean()) or 1.0
        df: Counter = Counter()
        for t in self.tf:
            df.update(t.keys())
        n = len(self.tf)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def _bm25(self, q: list[str]) -> np.ndarray:
        s = np.zeros(len(self.tf))
        for i, tf in enumerate(self.tf):
            for t in set(q):
                f = tf.get(t, 0)
                if f:
                    s[i] += self.idf[t] * f * 2.5 / (f + 1.5 * (0.25 + 0.75 * self.dl[i] / self.avg))
        return s

    # ---- dense ----
    def _load_embeddings(self):
        fp = hashlib.sha1((C.EMBED_MODEL + "".join(c["text"] for c in self.chunks)).encode()).hexdigest()[:12]
        cache = C.DATA_DIR / f"emb_{fp}.npy"
        try:
            if cache.exists():
                m = np.load(cache)
            else:
                m = embed([c["text"] for c in self.chunks])
                np.save(cache, m)
            return m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)
        except Exception as e:  # Ollama down / model not pulled -> lexical only
            print(f"[rag] embeddings unavailable ({e.__class__.__name__}); using BM25 only")
            return None

    def search(self, query: str, k: int = 4) -> list[dict]:
        bm = self._bm25(tokens(query))
        score = bm / bm.max() if bm.max() > 0 else bm
        if self.emb is not None:
            try:
                qv = embed([query])[0]
                qv = qv / (np.linalg.norm(qv) + 1e-9)
                score = 0.6 * np.clip(self.emb @ qv, 0, 1) + 0.4 * score
            except Exception:
                pass
        idx = np.argsort(-score)[:k]
        return [{**self.chunks[i], "score": round(float(score[i]), 3)} for i in idx if score[i] > 0]


_R: Retriever | None = None
_L = threading.Lock()


def get_retriever() -> Retriever:
    global _R
    with _L:
        if _R is None:
            _R = Retriever()
        return _R
