#!/usr/bin/env bash
# Opens a shell on the sandbox (inside tools/ns.sh): there `qb` sees only /home/demo. exit to leave.
set -euo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
QB_REPO="$(cd "${QB_REPO:-$TOOLS/../../..}" && pwd)"   # this repository, with its .venv (uv sync)
exec "$TOOLS/ns.sh" bash -c 'source "$1/env.sh"; export PATH="$2/.venv/bin:$PATH" PS1="(sandbox) \w \$ "; exec bash --norc -i' _ "$TOOLS" "$QB_REPO"
