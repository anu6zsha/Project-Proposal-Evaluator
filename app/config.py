import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("OPENAI_API_KEY", "unused-local-ollama")   # CrewAI wants the var to exist; OpenAI is never called

DOCS_DIR = Path(os.getenv("DOCS_DIR", ROOT / "docs"))
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "proposalguard.db"
CHECKPOINT_DB = DATA_DIR / "checkpoints.db"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5-coder:3b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
A2A_BUDGET_URL = os.getenv("A2A_BUDGET_URL", "http://localhost:9101")
API_KEY = os.getenv("PG_API_KEY", "change-me-please")
N8N_APPROVED_WEBHOOK = os.getenv("N8N_APPROVED_WEBHOOK", "http://localhost:5678/webhook/pg-approved")

EVIDENCE_MIN = float(os.getenv("EVIDENCE_MIN", "0.2"))     # below this, a rubric criterion has no usable evidence
GROUNDING_MIN = float(os.getenv("GROUNDING_MIN", "0.6"))   # share of findings that must cite real evidence
DUPLICATE_MIN = float(os.getenv("DUPLICATE_MIN", "0.6"))   # similarity that triggers a duplicate escalation
