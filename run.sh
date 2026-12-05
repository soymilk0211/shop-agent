#!/usr/bin/env bash
# One-line start: creates venv, installs deps, seeds the demo shop on first run, serves on :8000
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
exec .venv/bin/uvicorn shop_agent.main:app_factory --factory --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
