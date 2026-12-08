#!/usr/bin/env bash
# Rebuilds the sandbox from scratch (sandbox/home is emptied and refilled), inside tools/ns.sh.
set -euo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
QB_REPO="$(cd "${QB_REPO:-$TOOLS/../../..}" && pwd)"   # this repository, with its .venv (uv sync)
exec "$TOOLS/ns.sh" bash -c 'source "$1/env.sh"; export QB_VENV="$2/.venv"; exec "$QB_VENV/bin/python" -I "$1/make_demo.py"' _ "$TOOLS" "$QB_REPO"
