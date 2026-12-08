#!/usr/bin/env bash
# Starts Quirebook on the sandbox, at http://127.0.0.1:8799 (your real one stays on 8765).
set -euo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
QB_REPO="$(cd "${QB_REPO:-$TOOLS/../../..}" && pwd)"   # this repository, with its .venv (uv sync)
exec "$TOOLS/ns.sh" bash -c 'source "$1/env.sh"; exec "$2/.venv/bin/qb" serve --port 8799' _ "$TOOLS" "$QB_REPO"
