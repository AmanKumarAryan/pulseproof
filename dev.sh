#!/usr/bin/env bash
# Start (or restart) the API on :8000 and the website on :5173. Logs go to logs/.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs
for port in 8000 5173; do
  pid=$(ss -ltnpH "sport = :$port" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2 || true)
  [ -n "${pid:-}" ] && kill "$pid" 2>/dev/null || true
done
sleep 1
(cd backend && GLOG_minloglevel=2 PYTHONPATH=. nohup .venv/bin/uvicorn pulseproof.api:app --host 127.0.0.1 --port 8000 > ../logs/api.log 2>&1 &)
(cd frontend && nohup npx vite --host 127.0.0.1 --port 5173 > ../logs/web.log 2>&1 &)
sleep 5
curl -s http://127.0.0.1:8000/api/health && echo
echo "Website: http://127.0.0.1:5173"
