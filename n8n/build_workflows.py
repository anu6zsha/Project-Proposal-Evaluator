"""Generates the two n8n workflow JSON files + SMTP credential. Run: python n8n/build_workflows.py"""
import json, pathlib
OUT = pathlib.Path(__file__).parent
API = "http://host.docker.internal:8000"
SMTP = {"smtp": {"id": "pgsmtp0000000001", "name": "SMTP Mailpit"}}


def node(name, type_, params, pos, v=1, **extra):
    return {"id": name.lower().replace(" ", "-")[:30], "name": name, "type": f"n8n-nodes-base.{type_}", "typeVersion": v,
            "position": pos, "parameters": params, **extra}


def http(name, method, url, body_expr, pos, timeout=900000):
    return node(name, "httpRequest", {
        "method": method, "url": url, "sendHeaders": True,
        "headerParameters": {"parameters": [{"name": "X-API-Key", "value": "={{ $env.PG_API_KEY }}"}]},
        "sendBody": True, "specifyBody": "json", "jsonBody": body_expr, "options": {"timeout": timeout}}, pos, 4.2)


def email(name, to, subject, text, pos, cc=None):
    opts = {"ccEmail": cc} if cc else {}
    return node(name, "emailSend", {"fromEmail": "proposalguard@college.test", "toEmail": to, "subject": subject,
                                    "emailFormat": "text", "text": text, "options": opts}, pos, 2.1, credentials=SMTP)


def chain(*names):
    return {a: {"main": [[{"node": b, "type": "main", "index": 0}]]} for a, b in zip(names, names[1:])}


NORMALIZE = r"""
const f = $input.first().json;
return [{ json: {
  title: f['Project title'], student_name: f['Student name'], student_email: f['Student email'],
  mentor_name: f['Mentor name'], mentor_email: f['Mentor email'],
  abstract: f['Abstract'], objectives: f['Objectives'], methodology: f['Methodology'], tech_stack: f['Tech stack'],
  duration_weeks: f['Duration (weeks)'], team_size: f['Team size'], gpu_hours: f['GPU hours needed'],
  human_subjects: f['Involves human subjects?'], budget_total: f['Total budget (INR)'],
  budget_items: f['Budget items (one per line: item | category | cost)']
}}];
"""
RECORD = r"""
// "Record result": append one JSON line per evaluated submission (n8n-side system of record).
const fs = require('fs');
const r = $input.first().json;
const line = JSON.stringify({ at: new Date().toISOString(), id: r.submission_id, title: r.title, student: r.student_email,
                              verdict: r.verdict, escalated: r.escalated, status: r.status }) + '\n';
fs.appendFileSync('/files/results_log.jsonl', line);
return [{ json: r }];
"""
form_fields = [
    ("Project title", "text"), ("Student name", "text"), ("Student email", "email"), ("Mentor name", "text"), ("Mentor email", "email"),
    ("Abstract", "textarea"), ("Objectives", "textarea"), ("Methodology", "textarea"), ("Tech stack", "text"),
    ("Duration (weeks)", "number"), ("Team size", "number"), ("GPU hours needed", "number"),
    ("Involves human subjects?", "dropdown"), ("Total budget (INR)", "number"),
    ("Budget items (one per line: item | category | cost)", "textarea")]
fields = []
for label, t in form_fields:
    f = {"fieldLabel": label, "requiredField": True}
    if t != "text":
        f["fieldType"] = t
    if t == "dropdown":
        f["fieldOptions"] = {"values": [{"option": "No"}, {"option": "Yes"}]}
    fields.append(f)

intake_nodes = [
    node("Submission Form", "formTrigger", {"path": "pg-intake", "formTitle": "Project Proposal Submission",
         "formDescription": "Submit your proposal. It is evaluated against the rubric, resource limits and guidelines; your mentor approves the result before you are emailed.",
         "formFields": {"values": fields}, "options": {}}, [0, 0], 2.2, webhookId="pg-intake-form"),
    node("Normalize form", "code", {"jsCode": NORMALIZE}, [260, 0], 2),
    node("API Trigger", "webhook", {"httpMethod": "POST", "path": "pg-submit", "responseMode": "onReceived", "options": {}}, [0, 200], 2, webhookId="pg-submit-hook"),
    node("Unwrap body", "code", {"jsCode": "return [{ json: $input.first().json.body }];"}, [260, 200], 2),
    http("Evaluate with ProposalGuard", "POST", f"{API}/submissions", "={{ JSON.stringify($json) }}", [540, 100]),
    node("Record result", "code", {"jsCode": RECORD}, [800, 100], 2),
    email("Notify mentor", "={{ $json.mentor_email }}", "=Approval needed: {{ $json.title }} [{{ $json.submission_id }}]",
          "=A proposal evaluation is waiting for your approval.\n\nSubmission: {{ $json.submission_id }}\nSystem recommendation: {{ $json.verdict }}\nEscalated (needs your judgement): {{ $json.escalated }}\n\nOpen the Mentor Console: http://localhost:8501\n", [1060, 100]),
]
c = chain("Submission Form", "Normalize form", "Evaluate with ProposalGuard", "Record result", "Notify mentor")
c.update(chain("API Trigger", "Unwrap body", "Evaluate with ProposalGuard"))
(OUT / "intake_workflow.json").write_text(json.dumps({"name": "PG 1 - Intake: collect, evaluate, record, notify mentor", "nodes": intake_nodes, "connections": c, "active": False, "settings": {}}, indent=2))

BUILD = r"""
const h = $input.first().json;
if (h.headers['x-pg-secret'] !== $env.PG_API_KEY) throw new Error('Bad shared secret - refusing to send mail');
const b = h.body;
return [{ json: { submission_id: b.submission_id, token: b.submission_id, to: b.to, cc: b.cc, subject: b.subject, text: b.text, verdict: b.verdict } }];
"""
VERIFY = r"""
// Receipt verification: ask the TEST INBOX (Mailpit API) whether the message really arrived, for the right recipient.
const b = $('Build email').first().json;
const res = $input.first().json;
const msgs = res.messages || [];
const hit = msgs.find(m => (m.To || []).some(x => (x.Address || '').toLowerCase() === b.to.toLowerCase()) && (m.Subject || '').includes(b.token));
return [{ json: { submission_id: b.submission_id, verified: !!hit, message_id: hit ? hit.ID : null,
  detail: hit ? `Found in inbox: "${hit.Subject}" -> ${b.to}` : `NOT FOUND: token ${b.token} for ${b.to} (inbox total=${res.total})` } }];
"""
FAIL = r"""
const v = $('Verify receipt').first().json;
if (!v.verified) throw new Error('Email receipt NOT verified: ' + v.detail);
return $input.all();
"""
deliver_nodes = [
    node("Approved Webhook", "webhook", {"httpMethod": "POST", "path": "pg-approved", "responseMode": "onReceived", "options": {}}, [0, 0], 2, webhookId="pg-approved-hook"),
    node("Build email", "code", {"jsCode": BUILD}, [240, 0], 2),
    email("Send email", "={{ $json.to }}", "={{ $json.subject }}", "={{ $json.text }}", [480, 0], cc="={{ $json.cc }}"),
    node("Wait for delivery", "wait", {"resume": "timeInterval", "amount": 3, "unit": "seconds"}, [720, 0], 1.1, webhookId="pg-wait-hook"),
    node("Search test inbox", "httpRequest", {"method": "GET", "url": "http://mailpit:8025/api/v1/search", "sendQuery": True,
         "queryParameters": {"parameters": [{"name": "query", "value": "={{ 'subject:' + $('Build email').first().json.token }}"}]}, "options": {}}, [960, 0], 4.2),
    node("Verify receipt", "code", {"jsCode": VERIFY}, [1200, 0], 2),
    http("Report receipt to app", "POST", "={{ '" + API + "/records/' + $json.submission_id + '/receipt' }}",
         "={{ JSON.stringify({ verified: $json.verified, message_id: $json.message_id, detail: $json.detail }) }}", [1440, 0], 30000),
    node("Fail loudly if missing", "code", {"jsCode": FAIL}, [1680, 0], 2),
]
(OUT / "delivery_workflow.json").write_text(json.dumps({"name": "PG 2 - Delivery: send approved result and verify receipt", "nodes": deliver_nodes,
    "connections": chain("Approved Webhook", "Build email", "Send email", "Wait for delivery", "Search test inbox", "Verify receipt", "Report receipt to app", "Fail loudly if missing"),
    "active": False, "settings": {}}, indent=2))

(OUT / "smtp_credential.json").write_text(json.dumps([{"id": "pgsmtp0000000001", "name": "SMTP Mailpit", "type": "smtp",
    "data": {"user": "", "password": "", "host": "mailpit", "port": 1025, "secure": False, "disableStarttls": True}}], indent=2))
print("wrote intake_workflow.json, delivery_workflow.json, smtp_credential.json")
