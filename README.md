# ProposalGuard
### Multi-Agent Student Project Proposal Evaluation System

**ProposalGuard** is an intelligent, multi-agent system designed to automate and standardize the evaluation of student project proposals. It combines Large Language Models (LLMs), Retrieval-Augmented Generation (RAG), multi-agent collaboration, Agent-to-Agent (A2A) communication, and human-in-the-loop decision-making to deliver structured, evidence-backed evaluations.

---

## Overview

Evaluating student project proposals involves assessing technical feasibility, originality, methodology, budget, resource requirements, and compliance with institutional guidelines. Manual evaluation can be time-consuming and may lead to inconsistent assessments.

ProposalGuard addresses this problem through a coordinated AI evaluation pipeline that:

- Validates proposal completeness and checks predefined constraints.
- Retrieves relevant evaluation criteria from institutional documents.
- Uses specialized AI agents for independent reviews.
- Evaluates technical feasibility and budget requirements.
- Identifies conflicting decisions and handles uncertainty.
- Escalates proposals requiring human intervention.
- Generates actionable feedback and delivers final decisions through email.

**Design principle:** AI-assisted evaluation with human accountability. The system supports mentors rather than replacing their judgment.

---

## System Architecture

```mermaid
flowchart TD
    A["Student Submission"] --> B["n8n Intake Workflow"]
    B --> C["FastAPI Backend"]
    C --> D["LangGraph Orchestrator"]

    D --> E["Intake Validation"]
    E --> F{"Proposal Complete?"}

    F -->|No| M["Human Review"]
    F -->|Yes| G["RAG Retrieval"]

    G --> H["CrewAI Review Team"]
    G --> I["A2A Budget Reviewer"]

    H --> J["Proposal Analyst"]
    H --> K["Technical Reviewer"]

    J --> L["Decision Reconciliation"]
    K --> L
    I --> L

    L --> N["Grounding Verification"]
    N --> O["Review Chair"]
    O --> M

    M --> P["Mentor Decision"]
    P --> Q["Finalization"]
    Q --> R["n8n Delivery Workflow"]
    R --> S["Email Notification"]
```

### Evaluation Pipeline

| Stage | Description |
|---|---|
| Intake | Receives proposal submissions through n8n and FastAPI. |
| Validation | Checks required fields, duplicates and hard constraints. |
| Retrieval | Retrieves relevant rubric and guideline passages using RAG. |
| Parallel Review | Executes proposal, technical and budget reviews. |
| Reconciliation | Resolves reviewer disagreements and applies constraint rules. |
| Verification | Checks whether evaluation claims are grounded in retrieved evidence. |
| Report Generation | Produces the evaluation summary and improvement recommendations. |
| Human Review | Pauses for mentor approval, rejection or override. |
| Delivery | Sends the final decision through the n8n workflow. |

---

## Agent Architecture

ProposalGuard uses specialized agents with clearly defined responsibilities.

| Agent / Component | Responsibility |
|---|---|
| Proposal Analyst | Assesses problem clarity, objectives, novelty and project value. |
| Technical Reviewer | Evaluates technical feasibility, methodology and implementation approach. |
| Budget Reviewer | Independently assesses budget and resource requirements through A2A communication. |
| Review Chair | Reconciles evaluation results and prepares the final report. |
| Constraint Guard | Enforces predefined institutional and resource constraints. |
| Grounding Verifier | Validates evidence supporting generated evaluation claims. |
| Human Mentor | Makes the final approval or rejection decision. |

### Multi-Agent Coordination

- CrewAI manages the in-process proposal and technical review team.
- A separate A2A service handles budget evaluation.
- LangGraph coordinates the overall workflow, state transitions and human approval checkpoints.
- SQLite-backed checkpoints preserve workflow state across interruptions.

---

## Technology Stack

| Category | Technologies |
|---|---|
| Backend | Python, FastAPI |
| Agent Orchestration | LangGraph |
| Multi-Agent Framework | CrewAI |
| Agent Communication | A2A Protocol |
| LLM Runtime | Ollama |
| Language Model | Qwen 2.5 Coder 3B |
| Embedding Model | nomic-embed-text |
| Retrieval | RAG, vector retrieval |
| Workflow Automation | n8n |
| Persistence | SQLite |
| Mentor Interface | Streamlit |
| Email Testing | Mailpit |
| Containerization | Docker Compose |

---

## Repository Structure

```text
Project-Proposal-Evaluator/
│
├── app/
│   ├── agents.py
│   ├── api.py
│   ├── graph.py
│   ├── rag.py
│   ├── constraints.py
│   ├── resolution.py
│   ├── similarity.py
│   ├── db.py
│   ├── config.py
│   ├── a2a_client.py
│   └── a2a_budget_server.py
│
├── docs/
│   ├── rubric.md
│   ├── department_guidelines.md
│   └── resource_limits.md
│
├── n8n/
│   ├── intake_workflow.json
│   ├── delivery_workflow.json
│   └── build_workflows.py
│
├── samples/
│   ├── good_proposal.json
│   ├── conflict_overbudget.json
│   └── vague_incomplete.json
│
├── scripts/
│   ├── e2e_demo.py
│   ├── ingest.py
│   ├── start_all.sh
│   └── verify_receipt.py
│
├── tests/
│   └── test_pipeline.py
│
├── ui/
│   └── mentor_console.py
│
├── data/
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── README.md
```

---

## Key Features

### 1. Constraint-Based Validation
- Validates mandatory proposal fields.
- Checks budget, GPU hours, project duration and team size.
- Identifies missing ethics plans where human subjects are involved.
- Prevents incomplete proposals from unnecessarily entering the AI review pipeline.

### 2. Retrieval-Augmented Generation
- Uses institutional documents as the knowledge source.
- Retrieves relevant evaluation criteria and guidelines.
- Supports citation-backed evaluation reports.
- Improves transparency by connecting reviewer feedback to source documents.

### 3. Multi-Agent Evaluation
- Performs independent proposal, technical and budget assessments.
- Coordinates agents through CrewAI and A2A.
- Separates specialized review responsibilities.

### 4. Decision Reconciliation
- Combines reviewer decisions using a median-voting mechanism.
- Applies hard-constraint caps.
- Detects conflicting ACCEPT and REJECT decisions.
- Escalates uncertain or insufficiently grounded evaluations.

### 5. Human-in-the-Loop Approval
- Uses LangGraph interruption and checkpointing.
- Provides a Streamlit mentor console.
- Supports approval, rejection and override decisions.
- Records mentor notes and decision history.

### 6. Automated Delivery
- Integrates with n8n for workflow automation.
- Sends final evaluation notifications through email.
- Uses Mailpit for local email testing and verification.

---

## Installation and Setup

### Prerequisites

- Python 3.11+
- Git
- Docker Desktop
- Ollama

### 1. Clone the Repository

```bash
git clone <REPOSITORY_URL>
cd Project-Proposal-Evaluator
```

### 2. Create a Virtual Environment

**Windows:**

```powershell
python -m venv .venv
.venv\Scripts\activate
```

**Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Update `.env` with the required local configuration.

### 5. Download Required Models

```bash
ollama pull qwen2.5-coder:3b
ollama pull nomic-embed-text
```

Ensure the Ollama service is running.

### 6. Start Supporting Services

```bash
docker compose up -d
```

### 7. Start the Application

Run the startup script using Git Bash or another Bash-compatible terminal:

```bash
bash scripts/start_all.sh
```

---

## Configuration

The application uses environment variables for service configuration.

| Variable | Purpose |
|---|---|
| `OLLAMA_URL` | Ollama service endpoint |
| `LLM_MODEL` | LLM used for proposal evaluation |
| `EMBED_MODEL` | Embedding model for document retrieval |
| `A2A_BUDGET_URL` | Budget Reviewer A2A endpoint |
| `PG_API_KEY` | FastAPI authentication key |
| `N8N_APPROVED_WEBHOOK` | n8n delivery webhook |
| `MAILPIT_API` | Mailpit API endpoint |

See `.env.example` for the configuration template.

**Security:** Actual credentials, API keys and local environment files must never be committed to the repository.

---

## Application Endpoints

| Service | Endpoint |
|---|---|
| n8n | `http://localhost:5678` |
| Mailpit | `http://localhost:8025` |
| Mentor Console | `http://localhost:8501` |
| FastAPI | `http://localhost:8000` |
| FastAPI Swagger UI | `http://localhost:8000/docs` |
| Budget Reviewer A2A | `http://localhost:9101` |
| A2A Agent Card | `http://localhost:9101/.well-known/agent-card.json` |

---

## Sample Data and Evaluation Scenarios

The repository includes sample documents and proposals for demonstrating different evaluation paths.

| Sample | Scenario |
|---|---|
| `good_proposal.json` | Complete proposal evaluation. |
| `conflict_overbudget.json` | Budget concerns and conflicting reviewer decisions. |
| `vague_incomplete.json` | Missing information and human escalation. |

Reference documents in `docs/`:

- `rubric.md` — Evaluation criteria and scoring guidelines.
- `department_guidelines.md` — Institutional project guidelines.
- `resource_limits.md` — Resource and budget constraints.

---

## Testing

Run the automated test suite:

```bash
pytest -q
```

The test suite validates core pipeline functionality and decision-handling behavior.

---

## Demonstration and Evidence

The following evidence is included or will be provided with the project submission.

| Evidence | Demonstrates |
|---|---|
| RAG retrieval citations | Retrieved institutional sources supporting evaluations. |
| A2A communication logs | Actual Budget Reviewer request and response exchange. |
| Conflict resolution trace | Disagreement between reviewers and reconciliation outcome. |
| Mentor Console | Human approval, rejection or override. |
| Mailpit inbox | Receipt of the final decision email. |
| Incomplete proposal trace | Missing-field detection and skipped AI review. |

Screenshots and sanitized execution logs are organized in the `evidence/` directory.

---

## Future Scope

- Improve retrieval quality and evidence-grounding accuracy.
- Expand evaluation criteria and institutional policy support.
- Introduce richer evaluation analytics and reporting.
- Improve proposal similarity detection.
- Enhance mentor feedback and notification workflows.

---

## Conclusion

ProposalGuard demonstrates a practical application of multi-agent AI systems in academic proposal evaluation.

By combining specialized agents, retrieval-grounded reasoning, inter-agent communication, deterministic constraints and human oversight, it aims to make proposal evaluation more structured, explainable and consistent.

**Built with a human-in-the-loop approach to responsible AI-assisted evaluation.**
