"""Mentor Console (Streamlit): the human approval gate. Run: streamlit run ui/mentor_console.py"""
import os
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
API = os.getenv("PG_API_URL", "http://localhost:8000")
H = {"x-api-key": os.getenv("PG_API_KEY", "change-me-please")}
st.set_page_config(page_title="ProposalGuard - Mentor Console", layout="wide")
st.title("ProposalGuard · Mentor Console")


def get(path):
    r = requests.get(f"{API}{path}", headers=H, timeout=30)
    r.raise_for_status()
    return r.json()


pending, history = st.tabs(["Awaiting my approval", "History and delivery status"])
with pending:
    rows = get("/records?status=PENDING_MENTOR")
    if not rows:
        st.info("Nothing waiting.")
    for row in rows:
        rec = get(f"/records/{row['id']}")
        d = rec["draft"]
        with st.expander(f"{'⚠ ' if row['escalated'] else ''}{row['id']} · {row['title']} · system says {row['verdict']}", expanded=len(rows) == 1):
            if row["escalated"]:
                st.error("Escalated: automation could not settle this. YOU must choose the verdict.\n\n" + "\n".join(f"- {e}" for e in d["escalations"]))
            st.markdown(d["report_md"])
            with st.expander("Retrieved evidence (RAG)"):
                for k, v in d["evidence"].items():
                    st.markdown(f"**[{k}]** `{v['source']} | {v['locator']}` (score {v['score']})\n\n> {v['text'][:400]}")
            with st.expander("Workflow trace (LangGraph)"):
                st.json(d["trace"])
            with st.form(f"f-{row['id']}"):
                mentor = st.text_input("Your name", value=rec["proposal"]["mentor_name"])
                options = ["approve", "override", "discard"]
                choice = st.radio("Decision", options, horizontal=True,
                                  help="approve = send the system verdict; override = send your own; discard = send nothing")
                verdict = st.selectbox("Your verdict (required for override or escalated items)", ["", "ACCEPT", "REVISE", "REJECT"])
                notes = st.text_area("Notes to the student (required for override or escalated items)")
                if st.form_submit_button("Submit decision"):
                    r = requests.post(f"{API}/records/{row['id']}/decision", headers=H, timeout=120,
                                      json={"mentor": mentor, "decision": choice, "verdict": verdict or None, "notes": notes})
                    (st.success if r.ok else st.error)(r.text)
with history:
    for row in get("/records"):
        rec = get(f"/records/{row['id']}")
        rc = rec.get("receipt") or {}
        st.markdown(f"**{row['id']}** · {row['title']} · `{row['status']}` · verdict {row['verdict']}  \n"
                    f"{'✅ ' if rc.get('verified') else ''}{rc.get('detail', '')}")
        with st.expander("Audit trail"):
            st.table(rec["audit"])
