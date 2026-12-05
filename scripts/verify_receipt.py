"""Independent receipt check (does NOT trust n8n's send-node status): queries the test inbox directly.
Usage: python scripts/verify_receipt.py PG-xxxxxxxx [--to student@x] [--mailpit http://localhost:8025]
Exit code 0 only if the message is physically in the inbox, addressed correctly, and contains a verdict and a source citation."""
import argparse, os, re, sys, time
import requests

ap = argparse.ArgumentParser()
ap.add_argument("sid")
ap.add_argument("--to")
ap.add_argument("--mailpit", default=os.getenv("MAILPIT_API", "http://localhost:8025"))
ap.add_argument("--wait", type=int, default=30)
a = ap.parse_args()

deadline, hit = time.time() + a.wait, None
while time.time() < deadline and not hit:
    res = requests.get(f"{a.mailpit}/api/v1/search", params={"query": f"subject:{a.sid}"}, timeout=10).json()
    for m in res.get("messages", []):
        if a.sid in m["Subject"] and (not a.to or any(x["Address"].lower() == a.to.lower() for x in m["To"])):
            hit = m
            break
    if not hit:
        time.sleep(2)
if not hit:
    print(f"FAIL: no message for {a.sid} in the test inbox"); sys.exit(1)
body = requests.get(f"{a.mailpit}/api/v1/message/{hit['ID']}", timeout=10).json()
text = body.get("Text", "")
checks = {"recipient": any(x["Address"] for x in hit["To"]),
          "verdict present": bool(re.search(r"FINAL VERDICT: (ACCEPT|REVISE|REJECT)", text)),
          "mentor approval stated": "APPROVED for release by your mentor" in text,
          "source citation present": bool(re.search(r"\.md \| (§|p\.)", text))}
print(f"Found: {hit['Subject']!r} -> {[x['Address'] for x in hit['To']]}")
for k, v in checks.items():
    print(f"  [{'x' if v else ' '}] {k}")
ok = all(checks.values())
print("PASS: receipt verified" if ok else "FAIL: message arrived but content checks failed")
sys.exit(0 if ok else 2)
