"""Pre-build the RAG index and print what was indexed (also a quick way to test Ollama embeddings)."""
import sys; sys.path.insert(0, ".")
from app.rag import Retriever
r = Retriever()
print(f"{len(r.chunks)} chunks | embeddings: {'ON' if r.emb is not None else 'OFF (BM25 only - run: ollama pull nomic-embed-text)'}")
for c in r.chunks:
    print(f" - {c['source']} | {c['locator']}")
for h in r.search(sys.argv[1] if len(sys.argv) > 1 else "maximum budget cap", k=3):
    print(f"\nscore {h['score']}  {h['source']} | {h['locator']}\n  {h['text'][:200]}")
