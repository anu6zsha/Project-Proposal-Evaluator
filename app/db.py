"""SQLite system of record + audit log (separate from LangGraph's checkpoint DB)."""
import json, sqlite3, threading, time
from . import config as C

_lock = threading.RLock()
_conn = sqlite3.connect(C.DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.executescript("""
CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, created_at REAL, updated_at REAL, title TEXT, student_email TEXT,
  mentor_email TEXT, status TEXT, verdict TEXT, escalated INTEGER DEFAULT 0, proposal TEXT, draft TEXT, final TEXT, receipt TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, ts REAL, event TEXT, detail TEXT);
""")
_JSON = ("proposal", "draft", "final", "receipt")


def create(sid: str, p: dict):
    with _lock:
        _conn.execute("INSERT OR REPLACE INTO records(id,created_at,updated_at,title,student_email,mentor_email,status,proposal) VALUES(?,?,?,?,?,?,?,?)",
                      (sid, time.time(), time.time(), p.get("title"), p.get("student_email"), p.get("mentor_email"), "RUNNING", json.dumps(p)))
        _conn.commit()
    audit(sid, "submitted", p.get("title", ""))


def update(sid: str, **f):
    f = {k: (json.dumps(v) if k in _JSON else v) for k, v in f.items()}
    with _lock:
        sets = ", ".join(f"{k}=?" for k in f) + ", updated_at=?"
        _conn.execute(f"UPDATE records SET {sets} WHERE id=?", (*f.values(), time.time(), sid))
        _conn.commit()


def _row(r):
    if r is None:
        return None
    d = dict(r)
    for k in _JSON:
        d[k] = json.loads(d[k]) if d.get(k) else None
    return d


def get(sid: str):
    with _lock:
        return _row(_conn.execute("SELECT * FROM records WHERE id=?", (sid,)).fetchone())


def list_records(status: str | None = None):
    with _lock:
        q, a = ("SELECT * FROM records WHERE status=? ORDER BY created_at DESC", (status,)) if status else ("SELECT * FROM records ORDER BY created_at DESC", ())
        return [_row(r) for r in _conn.execute(q, a).fetchall()]


def past_proposals(exclude: str):
    return [{"id": r["id"], "proposal": r["proposal"]} for r in list_records() if r["id"] != exclude and r["proposal"]]


def audit(sid: str, event: str, detail: str = ""):
    with _lock:
        _conn.execute("INSERT INTO audit(sid,ts,event,detail) VALUES(?,?,?,?)", (sid, time.time(), event, detail))
        _conn.commit()


def audit_log(sid: str):
    with _lock:
        return [dict(r) for r in _conn.execute("SELECT ts,event,detail FROM audit WHERE sid=? ORDER BY id", (sid,)).fetchall()]
