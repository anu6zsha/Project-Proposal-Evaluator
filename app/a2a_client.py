"""A2A client: discover the agent via its Agent Card, verify the skill, send message/send, read the artifact."""
import uuid
import httpx
from . import config as C


class A2AError(RuntimeError):
    pass


def call_skill(skill: str, payload: dict, base: str | None = None, timeout: float = 900) -> dict:
    base = (base or C.A2A_BUDGET_URL).rstrip("/")
    try:
        card = httpx.get(f"{base}/.well-known/agent-card.json", timeout=10).json()
    except Exception as e:
        raise A2AError(f"cannot reach A2A agent at {base}: {e}") from e
    if skill not in [s["id"] for s in card.get("skills", [])]:
        raise A2AError(f"agent '{card.get('name')}' does not advertise skill '{skill}'")
    req = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
           "params": {"message": {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                                  "parts": [{"kind": "data", "data": {"skill": skill, **payload}}]}}}
    try:
        r = httpx.post(card.get("url") or base + "/", json=req, timeout=timeout).json()
    except Exception as e:
        raise A2AError(f"A2A call failed: {e}") from e
    if "error" in r:
        raise A2AError(f"A2A error: {r['error']}")
    task = r["result"]
    if task["status"]["state"] != "completed":
        raise A2AError(f"A2A task {task['status']['state']}: {task['status'].get('message')}")
    art = next(a for a in task["artifacts"] if a["name"] == skill)
    data = next(p["data"] for p in art["parts"] if p["kind"] == "data")
    return {"agent": card["name"], "task_id": task["id"], "data": data}
