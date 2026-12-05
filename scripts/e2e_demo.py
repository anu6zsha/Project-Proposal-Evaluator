"""End-to-end demo through every layer: n8n webhook -> API/LangGraph -> (CrewAI + A2A + RAG) -> mentor decision -> n8n email -> test-inbox verification.
Usage: python scripts/e2e_demo.py samples/good_proposal.json [--verdict REVISE --notes "..."]   (verdict/notes needed only if escalated)"""
import argparse, json, os, subprocess, sys, time, uuid
import requests
from dotenv import load_dotenv

load_dotenv()
API, N8N = "http://localhost:8000", "http://localhost:5678"
H = {"x-api-key": os.getenv("PG_API_KEY", "change-me-please")}
ap = argparse.ArgumentParser()
ap.add_argument("sample")
ap.add_argument("--verdict")
ap.add_argument("--notes", default="Reviewed the evidence and resolved the open points myself.")
ap.add_argument("--timeout", type=int, default=1500)
a = ap.parse_args()

p = json.load(open(a.sample))
sid = "PG-" + uuid.uuid4().hex[:8]
p["submission_id"] = sid
r = requests.post(f"{N8N}/webhook/pg-submit", json=p, timeout=30)
print(f"[1] n8n intake webhook -> {r.status_code}  (submission {sid})")
r.raise_for_status()

t0 = time.time()
while time.time() - t0 < a.timeout:
    rec = requests.get(f"{API}/records/{sid}", headers=H)
    if rec.ok and rec.json()["status"] == "PENDING_MENTOR":
        break
    time.sleep(5)
else:
    sys.exit("timed out waiting for evaluation (is Ollama running? is workflow 1 ACTIVE?)")
d = rec.json()["draft"]
print(f"[2] draft ready: verdict={d['verdict']} escalated={d['escalated']}")
for e in d["escalations"]:
    print("     escalation:", e)

body = {"mentor": "Dr. Mehta", "decision": "approve", "notes": a.notes}
if d["escalated"]:
    if not a.verdict:
        sys.exit("escalated: re-run with --verdict ACCEPT|REVISE|REJECT (a human must resolve it)")
    body["verdict"] = a.verdict
print("[3] mentor decision ->", requests.post(f"{API}/records/{sid}/decision", headers=H, json=body, timeout=120).json())

for _ in range(40):
    st = requests.get(f"{API}/records/{sid}", headers=H).json()
    if st["status"].startswith("DELIVER") and st["status"] != "DELIVERY_REQUESTED":
        break
    time.sleep(3)
print("[4] n8n reported receipt:", st["status"], (st["receipt"] or {}).get("detail"))
print("[5] independent inbox check:")
sys.exit(subprocess.call([sys.executable, "scripts/verify_receipt.py", sid, "--to", p["student_email"]]))
