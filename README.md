# ProposalGuard — Multi-Agent Student Project Proposal Evaluator

A local-first system that evaluates student project proposals against a **rubric**, **resource limits** and **departmental guidelines**, using four cooperating agents, RAG with citations, an A2A specialist in a separate process, n8n for intake/recording/email, and a mandatory mentor approval gate. Everything runs on your machine with `qwen2.5-coder:3b` via Ollama.

```
 Student ──► n8n Form / Webhook ──► POST /submissions ──► LangGraph (shared state, checkpointed in SQLite)
                                                           │
   intake: Constraint Guard (limits read from the docs) + duplicate check + missing-field check
        │ incomplete? ──► skip LLMs ──► straight to human
        ▼
   retrieve (RAG: rubric / limits / guidelines, cited as file | § section or p.N)
        ├──► crew_review   CrewAI crew: Proposal Analyst ➜ Technical Reviewer      (in-process)
        └──► budget_review Budget Reviewer — separate process, reached over A2A    (own RAG + own CrewAI agent)
        ▼
   reconcile: grounding check · median vote · hard-constraint CAP · escalation rules
        ▼
   draft_report: Review Chair agent writes summary + "Path to ACCEPT"
        ▼
   mentor_gate  ⏸  interrupt() — graph is frozen until the mentor decides (Streamlit console)
        ▼
   finalize ► deliver ► n8n "Delivery" workflow ► real SMTP email ► Mailpit test inbox
                                                   ► n8n queries the inbox API to VERIFY receipt ► reports back to app
```

## Requirements → where they are met

| Requirement | Where |
|---|---|
| CrewAI collaborating agents | `app/agents.py` — Analyst→Technical share context in one crew; Budget Reviewer crew; Chair crew |
| ≥ 3 distinct agents | Proposal Analyst, Technical Reviewer, Budget Reviewer, Review Chair (4) |
| LangGraph routing + shared state | `app/graph.py` — conditional edges, parallel fan-out/join, reducers, interrupt, SQLite checkpoints |
| A2A to a specialist in another process | `app/a2a_budget_server.py` (port 9101) + `app/a2a_client.py` (Agent Card discovery, `message/send`) |
| n8n: trigger, record, email | `n8n/intake_workflow.json` (form + webhook → app → record log → mentor email), `n8n/delivery_workflow.json` (approved result → email → verify) |
| Real email + verified receipt | Mailpit SMTP inbox; n8n searches its API, a Code node checks recipient + subject token, `scripts/verify_receipt.py` re-checks independently and inspects the body |
| RAG over supplied docs, cited | `app/rag.py`, `docs/*.md` (PDF supported, cites `p.N`) — hybrid dense + BM25 |
| Escalate missing evidence / conflicts | `reconcile` + `intake` nodes (see "Escalation rules") |
| Mentor approval required | `mentor_gate` interrupt; API refuses to email anything before a decision |
| Local LLM | Ollama `qwen2.5-coder:3b` |
| GUI (optional) | Streamlit Mentor Console `ui/mentor_console.py` |

## Novel features (the parts that make it worth using)

1. **Constraint Guard** — hard limits (budget cap, GPU hours, duration, team size, ethics plan, prohibited work) are parsed *from the supplied policy documents* and checked in code. A small model can't talk its way past them: violations **cap** the verdict, and the report cites the rule via RAG.
2. **Auditable conflict resolution** — median vote of three independent judgements, then constraint cap; an ACCEPT-vs-REJECT split is *never* averaged away, it is escalated. Overruled votes are logged.
3. **Grounding verifier** — evidence ids the model invents are stripped; weakly grounded reviews trigger escalation.
4. **Fail-closed behaviour** — unparseable model output, an unreachable A2A agent, or uncovered rubric criteria become escalations, never silent guesses.
5. **Skip-the-LLM routing** — incomplete proposals go straight to a human (no wasted GPU time).
6. **Duplicate detector** — TF-IDF similarity against all earlier submissions.
7. **"Path to ACCEPT"** — an ordered, cited to-do list for the student, so a REVISE is actionable.
8. **Mentor accountability** — overrides require a verdict and notes; every decision lands in an audit trail; escalated items cannot be rubber-stamped.
9. **End-to-end proof of delivery** — receipt is verified in the inbox itself, including that the email carries the verdict, the mentor approval line and source citations.

### Escalation rules (all go to the mentor, who must then choose the verdict and write notes)
- required field missing · model output invalid · A2A agent unavailable
- a rubric criterion has no retrieved evidence · < 60% of findings cite real evidence
- reviewers split ACCEPT vs REJECT · possible duplicate (similarity ≥ 0.6)

---

# PART 1 — Step-by-step setup

### Step 0 — Prerequisites
Python 3.10–3.12, Docker (for n8n + Mailpit), [Ollama](https://ollama.com). ~8 GB RAM is enough for the 3B model.

### Step 1 — Models
```bash
ollama pull qwen2.5-coder:3b
ollama pull nomic-embed-text      # embeddings for RAG (system falls back to BM25-only if missing)
ollama serve                      # skip if already running
```

### Step 2 — Python environment
```bash
cd proposalguard
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # change PG_API_KEY to your own secret
python scripts/ingest.py "budget cap"                 # sanity check: should print "embeddings: ON" and cited passages
```

### Step 3 — Run the offline tests (no Ollama needed)
```bash
pytest -q        # 8 tests: RAG citation, constraint cap, escalation, approval gate, email-after-approval, A2A failure
```

### Step 4 — Start n8n and the test inbox
```bash
docker compose up -d
python n8n/build_workflows.py        # regenerate the workflow JSON (optional; already included)
docker compose exec n8n n8n import:credentials --input=/import/smtp_credential.json
docker compose exec n8n n8n import:workflow --input=/import/intake_workflow.json
docker compose exec n8n n8n import:workflow --input=/import/delivery_workflow.json
```
Open http://localhost:5678, create the owner account, then **for both workflows**: open it → check that email nodes use the credential **"SMTP Mailpit"** (if the CLI import of the credential failed, create it manually: SMTP, host `mailpit`, port `1025`, no user/password, SSL off) → toggle **Active**.
Mailpit inbox UI: http://localhost:8025.

> n8n node parameters change slightly between versions. If an imported node shows a warning, open it, re-select the option, save. The logic of each node is described in Part 2.

### Step 5 — Start the services
```bash
./scripts/start_all.sh        # A2A agent :9101, API :8000, Mentor Console :8501
```
Check: `curl localhost:9101/.well-known/agent-card.json` and `curl localhost:8000/health`.

### Step 6 — Submit a proposal through n8n
Either use the form at **http://localhost:5678/form/pg-intake**, or run the full automated demo:
```bash
python scripts/e2e_demo.py samples/good_proposal.json
```
The 3B model is slow on CPU: expect 2–6 minutes per evaluation.

### Step 7 — Mentor approval
Open **http://localhost:8501** → expand the submission → read the report, evidence and trace → choose **approve / override / discard**. Nothing is emailed before this.

### Step 8 — Verify the email really arrived
```bash
python scripts/verify_receipt.py PG-xxxxxxxx --to ananya@student.test
```
Passing means: message is in the inbox, addressed correctly, has a verdict, states mentor approval, and contains a `file | § section` citation. In the console's History tab you will see ✅ with n8n's own verification.

### Step 9 — Try the three scenarios
| Sample | What it demonstrates |
|---|---|
| `samples/good_proposal.json` | Clean path: ACCEPT/REVISE, cited, mentor approves, email verified |
| `samples/conflict_overbudget.json` | Strong technical idea but ₹85k budget, 200 GPU h, 20 weeks → Guard caps at REVISE; reviewers split → **escalation**; you must set the verdict (`--verdict REVISE`) |
| `samples/vague_incomplete.json` | Missing methodology and budget items, human subjects with no ethics plan → LLMs skipped, straight to human |

### Step 10 — Make it yours
- Replace files in `docs/` with your department's real documents (PDFs work; citations become `p.N`). Keep the fenced `limits` and `rubric` JSON blocks (or edit the numbers there) — the Guard and scoring read them.
- Swap Mailpit for a real inbox: change the SMTP credential in n8n; for verification use IMAP or the provider's API instead of the Mailpit search node.
- Tune `EVIDENCE_MIN`, `GROUNDING_MIN`, `DUPLICATE_MIN` in `.env`.

### Troubleshooting
| Symptom | Fix |
|---|---|
| `embeddings: OFF` | `ollama pull nomic-embed-text`; Ollama must be reachable at `OLLAMA_URL` |
| Every review lands in "model returned invalid JSON" | 3B models can ramble; retry, or try `LLM_MODEL=qwen2.5:7b` — the system is designed to escalate rather than guess |
| n8n cannot reach the app | Linux needs the `extra_hosts` entry (already in compose); confirm API on port 8000 |
| Delivery says `DELIVERY_FAILED` | Delivery workflow not **Active**, or `PG_API_KEY` differs between `.env` and n8n (compose reads it from `.env`) |
| Webhook returns 404 | Production URLs (`/webhook/...`) work only when the workflow is Active |
| First request slow | CrewAI + model warm-up; later runs are faster |

**Honest scope notes.** The offline tests stub the LLM, A2A and n8n calls; the live path (Ollama + CrewAI + n8n) needs your machine to confirm. The A2A server is a small, spec-shaped JSON-RPC implementation (Agent Card, `message/send`, Task/Artifact) rather than the `a2a-sdk` package, to avoid SDK version drift; it can be swapped for the SDK without changing the graph. The API serialises evaluations (one local LLM = one at a time).

---

# PART 2 — Knowledge: technologies, why, how they matter, real-world use

## Project file map
```
docs/                 supplied documents (rubric, resource limits, guidelines) = the RAG corpus + source of truth for limits
app/rag.py            chunking by section/page, hybrid search, citations
app/constraints.py    Constraint Guard (reads `limits` block from docs)
app/resolution.py     verdict policy + grounding verifier (pure functions)
app/agents.py         CrewAI agents, prompts, fail-closed parsers
app/a2a_*.py          A2A server (Budget Reviewer) and client
app/graph.py          LangGraph workflow
app/api.py, db.py     FastAPI service, SQLite record + audit trail
ui/mentor_console.py  Streamlit approval gate
n8n/                  workflows (generated by build_workflows.py)
scripts/              e2e demo, receipt verification, ingest, start
tests/                offline policy and routing tests
```

## Technologies

### Ollama + qwen2.5-coder:3b (local LLM)
- **What:** Ollama serves open-weight models over a local HTTP API; qwen2.5-coder:3b is a 3-billion-parameter model strong at structured/JSON output for its size.
- **Why here:** student proposals are private; no data leaves the machine, no API cost, reproducible for grading. Its small size is the reason the design leans on code-based guards and escalation rather than trusting the model.
- **Matters because:** small models make confident mistakes. Architecture (guards, grounding checks, human gate) is what makes them usable.
- **Real world:** hospitals and law firms run local models for confidential documents; edge devices run Ollama-style stacks offline.

### RAG — Retrieval-Augmented Generation (`app/rag.py`)
- **What:** instead of letting the model recall rules from memory, retrieve the relevant passages from your documents and make the model answer from them. Here: chunk by heading (or PDF page), score with **dense embeddings** (meaning) + **BM25** (exact keywords), return top passages with `source | § section`.
- **Why:** rubrics and limits change every semester and a 3B model can't memorise them; citations let the mentor verify every claim.
- **Matters because:** it cuts hallucination, makes answers auditable and lets you update policy by editing a document, not code.
- **Real world:** customer-support bots answering from help-centre articles; compliance assistants citing clause numbers; clinical assistants citing guidelines.
- **Hybrid note:** embeddings catch "price ceiling" ≈ "budget cap"; BM25 catches exact terms like "GPU hours". Together they beat either alone.

### CrewAI (multi-agent collaboration)
- **What:** a framework where each *agent* has a role, goal and backstory, and *tasks* are chained; a later task receives earlier outputs as context.
- **Why:** role separation gives each reviewer a focused prompt (better for small models); the Technical Reviewer reads the Analyst's output (`context=[t1]`) — genuine collaboration, not parallel monologues.
- **Matters because:** specialised, narrow agents are more reliable than one giant prompt, and disagreement between them is useful signal.
- **Real world:** research pipelines (researcher → writer → editor), sales-ops crews qualifying and drafting leads, code-review crews.

### LangGraph (routing, shared state, human-in-the-loop)
- **What:** models a workflow as a graph of nodes over a typed shared **state**, with conditional edges, parallel branches, **checkpointing** and `interrupt()` to pause for a human.
- **Why:** the process is not a straight line: incomplete proposals skip the LLMs, two reviews run in parallel and join, and the run must *sleep for hours* until a mentor acts. Checkpoints in SQLite make that survive restarts.
- **Matters because:** reliability — you can see which node ran, resume exactly where it stopped, and enforce "no email before approval" structurally, not by hoping a prompt obeys.
- **Real world:** loan-approval pipelines with manual review, customer-refund agents needing manager sign-off, incident-response bots.

### A2A — Agent2Agent protocol
- **What:** an open protocol for agents built by different teams/frameworks to talk. An agent publishes an **Agent Card** (name, skills, URL) at `/.well-known/agent-card.json`; clients send a JSON-RPC `message/send`; the result is a **Task** containing **Artifacts**.
- **Why:** the Budget Reviewer is a *separate process with its own RAG and agent* — as if the finance office ran it. The graph only knows its card and skill, not its internals.
- **Matters because:** agents become replaceable network services; you can scale, secure and upgrade them independently, and mix frameworks.
- **Real world:** a travel-booking agent calling an airline's agent; an HR agent delegating to a payroll vendor's agent; enterprise agents across departments.
- **Contrast with MCP:** MCP connects an agent to *tools/data*; A2A connects an agent to *other agents*.

### n8n (workflow automation)
- **What:** a visual automation platform (self-hostable) with triggers, HTTP calls, code, email and hundreds of integrations.
- **Why here:** it is the business-process layer — it *collects* submissions (Form/Webhook), *triggers* the app, *records* results to a log, *notifies* the mentor, *sends* the approved email and *verifies* receipt. Non-programmers (an admin office) can edit these steps without touching Python.
- **Matters because:** keeps integration glue out of AI code and makes the process visible and editable.
- **Real world:** lead capture → CRM → Slack alerts; invoice processing; onboarding emails; support-ticket routing.

### SMTP + Mailpit (real email, verifiable)
- **What:** SMTP is the protocol that sends email; Mailpit is a local SMTP server that *accepts and stores* all mail in an inbox with a web UI and API.
- **Why:** it is a real SMTP delivery into a real mailbox, but safe for testing. Because it has an API we can **prove receipt**: a "sent" status only proves the SMTP server accepted the message, not that it arrived at the right address with the right content.
- **Real world:** developers use Mailpit/MailHog/Mailtrap in staging; production systems verify delivery via provider webhooks (bounces, delivered events) or seed-inbox checks.

### FastAPI + Uvicorn
- **What:** a typed Python web framework (and ASGI server). **Why:** a clean HTTP boundary between n8n/mentor UI and the graph, with validation (Pydantic) and API-key auth. **Real world:** the standard way to expose ML services.

### SQLite
- **What:** a file-based SQL database. **Why:** zero setup; stores records, the audit trail and LangGraph checkpoints. **Real world:** phones, browsers and embedded devices; fine for single-node tools — swap for Postgres to scale.

### Streamlit
- **What:** turns Python scripts into web apps. **Why:** the mentor console in ~70 lines. **Real world:** internal dashboards and data tools.

### Docker / Docker Compose
- **What:** packages services in containers. **Why:** n8n and Mailpit start with one command, identical on every machine. **Real world:** how most teams deploy supporting services.

## Core concepts

- **Human-in-the-loop (HITL):** for decisions affecting people (grades, hiring, loans), AI drafts and a human decides. Here the gate is structural (`interrupt`) and the API rejects rubber-stamping of escalated items.
- **Escalation / fail-closed design:** when evidence is missing or agents disagree, the correct output is "ask a human", not a confident guess. Every escalation reason is printed in the report.
- **Grounding:** every claim should point to a retrieved passage; invented citations are stripped and measured.
- **Deterministic guard + probabilistic model:** use code for facts that can be computed (sum the budget, compare to the cap) and the LLM for judgement (is the scope realistic?). The guard's result *caps* the model, so verdict conflicts are resolved *without ignoring constraints*.
- **Median-vote conflict resolution:** with three judgements, the middle one is robust to one outlier; a two-level spread (ACCEPT vs REJECT) signals genuine disagreement and is escalated.
- **Reducers (LangGraph):** when parallel branches both append to a list (e.g. `escalations`), a reducer (`operator.add`) merges them safely.
- **Checkpointing:** the graph's state is saved at each step, so a mentor can approve tomorrow and processing resumes from the pause.
- **Proof of delivery:** "send succeeded" ≠ "recipient got it". Verify at the destination.

## Where this pattern is used in real life
University and grant-proposal screening; loan/insurance pre-underwriting with underwriter sign-off; contract review against a clause playbook; procurement approvals against spending policy; clinical-trial protocol checks against regulations; compliance review of marketing copy. The shape is always the same: **documents of rules → retrieve → specialist reviewers → reconcile under hard constraints → human approval → audited delivery.**
