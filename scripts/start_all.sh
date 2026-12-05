#!/usr/bin/env bash
set -e

cd "$(dirname "$0")/.."
mkdir -p logs

PYTHON=".venv/Scripts/python.exe"

"$PYTHON" -m uvicorn app.a2a_budget_server:app --port 9101 > logs/a2a.log 2>&1 &
"$PYTHON" -m uvicorn app.api:app --port 8000 > logs/api.log 2>&1 &
"$PYTHON" -m streamlit run ui/mentor_console.py --server.port 8501 --server.headless true > logs/ui.log 2>&1 &

echo "A2A :9101 | API :8000 | Console :8501 (logs in ./logs)"
wait