#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NEXTGEN_DIR="$(dirname "$SCRIPT_DIR")"
cd "$NEXTGEN_DIR"

echo "Starting Prof. GARRF-Anna NextGen on http://127.0.0.1:8000 ..."
python3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
