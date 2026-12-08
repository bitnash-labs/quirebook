"""Makes an anonymised copy of a Claude Code session file, for tests/fixtures.

    python tests/fixtures/anonymize.py ~/.claude/projects/<project>/<id>.jsonl [--max-lines 400]

Keeps the structure Quirebook reads (record types, field names, numbers, booleans, timestamps,
models, versions, tool names) and replaces everything that could be personal:
  - text (prompts, answers, thinking, tool input and output, titles) with filler of a
    similar length, keeping a leading "<tag>" or "Caveat:" (they mark what is not a prompt);
  - ids (session, message, tool call, request uuids) with consistent fake ones, so that
    links between records (forks, requestSessionId, subagents) still hold;
  - paths with /work/app/...;
  - huge records (api-request-blob, attachment, ...) with a stub of their type only.
Long files keep their first and last lines (--max-lines). Then it checks that no string of
the original longer than 6 characters is left, except the allowed ones, and refuses otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SALT = "quirebook-fixture"
HEAVY = {"api-request-blob", "api-request-shape", "api-request", "api-request-route", "attachment",
         "file-history-snapshot", "data-flow-records", "data-flow-incomplete"}
# values kept as they are: they describe the format, not the person
KEEP_KEYS = {"type", "subtype", "role", "model", "version", "entrypoint", "via", "stop_reason",
             "stop_sequence", "timestamp", "level", "userType", "permissionMode", "mode", "operation",
             "speed", "service_tier", "kind", "media_type", "status", "outputStyle"}
PATH_KEYS = {"cwd", "file_path", "path", "notebook_path", "filePath"}
TOOL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]{0,40}$")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PREFIXED_ID = re.compile(r"\b(msg|toolu|req|srvtoolu|call)_[A-Za-z0-9]{8,}")
WORDS = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "
         "incididunt ut labore et dolore magna aliqua").split()


def _h(s: str, n: int) -> str:
    return hashlib.sha256((SALT + s).encode()).hexdigest()[:n]


def fake_uuid(u: str) -> str:
    h = _h(u, 32)
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def fake_ids(s: str) -> str:
    s = UUID.sub(lambda m: fake_uuid(m.group(0)), s)
    return PREFIXED_ID.sub(lambda m: f"{m.group(1)}_{_h(m.group(0), 20)}", s)


def filler(s: str) -> str:
    n = min(len(s), 80)
    m = re.match(r"^(<[a-z][a-z-]*>|Caveat:)", s)
    head = m.group(1) if m else ""
    words, i = [], int(_h(s, 4), 16)
    while len(" ".join(words)) < max(n - len(head), 1):
        words.append(WORDS[i % len(WORDS)])
        i += 7
    return head + " ".join(words)[: max(n - len(head), 1)]


def fake_path(p: str) -> str:
    if p == "" or "/" not in p:
        return filler(p) if p else p
    ext = Path(p).suffix if re.fullmatch(r"\.[A-Za-z0-9]{1,6}", Path(p).suffix or "") else ""
    return f"/work/app/{_h(p, 8)}{ext}"


def fake_key(k: str) -> str:
    """Field names are kept, but some records use data as keys: paths, ids, question texts."""
    if "/" in k:
        return fake_path(k)
    if UUID.search(k) or PREFIXED_ID.search(k):
        return fake_ids(k)
    return k if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-.]{0,60}", k) else filler(k)


def walk(x, key: str | None = None, parent: dict | None = None):
    if isinstance(x, dict):                          # a key can be a path or an id
        return {fake_key(k): walk(v, k, x) for k, v in x.items()}
    if isinstance(x, list):
        return [walk(v, key, parent) for v in x]
    if not isinstance(x, str):
        return x
    if key in KEEP_KEYS:
        return x
    if key == "name" and parent is not None and parent.get("type") == "tool_use" and TOOL_NAME.match(x):
        return x                                     # tool names: Edit, Bash, mcp__...
    if key in PATH_KEYS:
        return "/work/app" if key == "cwd" else fake_path(x)
    if key == "gitBranch":
        return "main"
    if UUID.fullmatch(x) or PREFIXED_ID.fullmatch(x):
        return fake_ids(x)
    if key in ("id", "uuid", "parentUuid", "sessionId", "requestSessionId", "tool_use_id", "leafUuid",
               "promptId", "requestId", "messageId", "started", "agentId", "sourceToolUseID"):
        return fake_ids(x) if (UUID.search(x) or PREFIXED_ID.search(x)) else filler(x)
    return filler(x)


def anonymize(src: Path, max_lines: int) -> tuple[str, str]:
    """Returns (new session id, new file content)."""
    lines = [l for l in src.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
    if len(lines) > max_lines:
        lines = lines[: max_lines * 3 // 4] + lines[-(max_lines // 4):]
    out = []
    for line in lines:
        m = re.match(r'^\{"type":"([a-z-]+)"', line)
        if m and m.group(1) in HEAVY:
            out.append(json.dumps({"type": m.group(1), "stub": True}, separators=(",", ":")))
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("type") in HEAVY:
            out.append(json.dumps({"type": rec["type"], "stub": True}, separators=(",", ":")))
            continue
        out.append(json.dumps(walk(rec), ensure_ascii=False, separators=(",", ":")))
    return fake_uuid(src.stem), "\n".join(out) + "\n"


ALLOWED = set(WORDS) | {"/work/app"}


def leaks(src: Path, text: str) -> list[str]:
    """Strings of the original (over 6 characters) still present in the copy, apart from the
    values that are kept on purpose (types, models, tool names...)."""
    kept: set[str] = set()
    found: set[str] = set()

    def collect(x, key=None, parent=None):
        if isinstance(x, dict):
            for k, v in x.items():
                if len(k) > 6:
                    found.add(k)
                collect(v, k, x)
        elif isinstance(x, list):
            for v in x:
                collect(v, key, parent)
        elif isinstance(x, str) and len(x) > 6:
            if key in KEEP_KEYS or (key == "name" and parent is not None and parent.get("type") == "tool_use"):
                kept.add(x)
            else:
                found.add(x)
    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            collect(json.loads(line))
        except ValueError:
            pass
    def harmless(s: str) -> bool:
        return (bool(re.fullmatch(r"\d{4}-\d\d-\d\d(T[\d:.]+Z?)?", s))      # dates: kept in timestamps
                or (bool(re.fullmatch(r"[A-Za-z0-9_\-.]{1,60}", s))                       # (part of) a field name
                    and re.search(r'"[A-Za-z0-9_\-.]*' + re.escape(s) + r'[A-Za-z0-9_\-.]*":', text) is not None))
    def in_kept(s: str) -> bool:                                             # part of e.g. "away_summary"
        return bool(re.fullmatch(r"[A-Za-z0-9_\-.]{1,60}", s)) and any(s in k for k in kept)
    return sorted(s for s in found - kept - ALLOWED if s in text and not harmless(s) and not in_kept(s))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("--max-lines", type=int, default=400)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "sessions")
    a = ap.parse_args()
    sid, text = anonymize(a.src, a.max_lines)
    bad = leaks(a.src, text)
    if bad:
        sys.exit(f"Refused: {len(bad)} strings of the original are still there, e.g. {bad[0][:40]!r}")
    a.out.mkdir(parents=True, exist_ok=True)
    dst = a.out / f"{sid}.jsonl"
    dst.write_text(text)
    print(f"{dst}  ({len(text.splitlines())} lines, {len(text) // 1024} KB)")


if __name__ == "__main__":
    main()
