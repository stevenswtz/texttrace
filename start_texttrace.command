#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif [ -x "/Volumes/DevSSD/ai_detector_mvp/.venv/bin/python" ]; then
  PY="/Volumes/DevSSD/ai_detector_mvp/.venv/bin/python"
else
  PY="python3"
fi

echo "Starting TextTrace at http://127.0.0.1:8080 ..."
exec "$PY" texttrace_server.py --host 127.0.0.1 --port 8080 --open
