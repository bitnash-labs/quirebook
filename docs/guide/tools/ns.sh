#!/usr/bin/env bash
# Runs a command in a private user + mount + hostname namespace, where the sandbox is mounted at
# /home/demo and the machine is called demo-pc: pages and screenshots then show no real user,
# path or machine name. Nothing changes outside the namespace.
set -euo pipefail
GUIDE="$(cd "$(dirname "$0")/.." && pwd)"
SANDBOX="$GUIDE/sandbox/home"
mkdir -p "$SANDBOX"
STASH="$(mktemp -d)"
exec unshare -rmu --propagation private bash -c '
  set -e
  hostname demo-pc
  mount --rbind /home "$1"                # keep the real /home reachable ...
  mount -t tmpfs none /home               # ... then hide it behind an empty one
  for d in "$1"/*/; do d="${d%/}"; mkdir "/home/${d##*/}"; mount --rbind "$d" "/home/${d##*/}"; done
  mkdir /home/demo && mount --bind "$2" /home/demo
  shift 2; exec "$@"' ns "$STASH" "$SANDBOX" "$@"
