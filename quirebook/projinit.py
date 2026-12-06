"""Project initialisation from templates.

A template is a folder with:
  template.json   description, first message for Claude, lines for .gitignore
  files/          the files to create, with placeholders {{name}}, {{description}}, {{date}}, {{project_id}}
Built-in templates live in quirebook/templates/projects/; your own ones in
~/.config/quirebook/project-templates/ (with the same name they replace the built-in ones).

Rules: an existing file is never overwritten (it is skipped); .gitignore is only
completed with the missing lines; .quirebook/project.json gives the project a stable identifier
that travels with git (needed for multiple machines and for the team) and is never changed.
"""
from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .paths import config_dir

BUILTIN = Path(__file__).parent / "templates" / "projects"


def user_templates_dir() -> Path:
    d = config_dir() / "project-templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def team_template_dirs() -> list[Path]:
    """Folders of shared templates (e.g. a team git repository), from quirebook's settings.json."""
    from .archive import settings
    return [Path(p).expanduser() for p in settings().get("team_templates", [])]


def set_team_template_dirs(dirs: list[str]) -> list[str]:
    from .archive import _settings_path, settings
    clean = []
    for d in dirs:
        p = Path(d).expanduser().resolve()
        if not p.is_dir():
            raise ValueError(f"{p} is not a folder")
        clean.append(str(p))
    s = settings()
    s["team_templates"] = clean
    _settings_path().write_text(json.dumps(s, indent=2))
    return clean


def list_templates() -> dict[str, dict]:
    """Built-in, then team, then yours: a later one with the same name wins."""
    out: dict[str, dict] = {}
    sources = [(BUILTIN, "builtin")] + [(d, "team") for d in team_template_dirs()] + \
        [(user_templates_dir(), "user")]
    for base, origin in sources:
        if not base.is_dir():
            continue
        for d in sorted(p for p in base.iterdir() if (p / "template.json").exists()):
            meta = json.loads((d / "template.json").read_text())
            files = sorted(str(f.relative_to(d / "files")) for f in (d / "files").rglob("*") if f.is_file()) \
                if (d / "files").exists() else []
            out[d.name] = {**meta, "name": d.name, "origin": origin, "path": str(d), "files": files}
    return out


def _render(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


@dataclass
class Plan:
    target: str
    template: str
    project_id: str
    values: dict
    steps: list[dict] = field(default_factory=list)   # {path, action, detail}
    first_prompt: str = ""

    def to_dict(self) -> dict:
        return {"target": self.target, "template": self.template, "project_id": self.project_id,
                "name": self.values["name"], "steps": public_steps(self),
                "first_prompt": self.first_prompt}


def read_project_meta(root: str | Path) -> dict | None:
    p = Path(root) / ".quirebook" / "project.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def plan(target: str, template: str = "base", name: str | None = None,
         description: str = "", git: bool = True) -> Plan:
    """What would be done, without touching anything."""
    tpls = list_templates()
    if template not in tpls:
        raise LookupError(f"Template '{template}' not found. Available: {', '.join(tpls)}")
    tpl = tpls[template]
    root = Path(target).expanduser().resolve()
    home = Path.home().resolve()
    if root != home and home not in root.parents and not str(root).startswith("/mnt/"):
        raise ValueError(f"For safety, the project must be inside your home ({home})")
    if root.exists() and not root.is_dir():
        raise ValueError(f"{root} exists and is not a folder")
    meta = read_project_meta(root)
    pid = (meta or {}).get("id") or str(uuid.uuid4())
    name = (name or "").strip() or (meta or {}).get("name") or root.name
    description = description.strip() or "_(describe the project goal here)_"
    values = {"name": name, "description": description, "project_id": pid,
              "date": datetime.now().strftime("%Y-%m-%d")}
    p = Plan(target=str(root), template=template, project_id=pid, values=values)

    if not root.exists():
        p.steps.append({"path": str(root), "action": "create", "detail": "project folder"})
    files_dir = Path(tpl["path"]) / "files"
    for rel in tpl["files"]:
        dest = root / rel
        if dest.exists():
            p.steps.append({"path": rel, "action": "skip", "detail": "already exists, leaving it alone"})
        else:
            p.steps.append({"path": rel, "action": "create", "detail": "from the template",
                            "_src": str(files_dir / rel)})
    gi = root / ".gitignore"
    have = set(gi.read_text().splitlines()) if gi.exists() else set()
    missing = [l for l in tpl.get("gitignore", []) if l not in have]
    if missing:
        p.steps.append({"path": ".gitignore", "action": "merge" if gi.exists() else "create",
                        "detail": ", ".join(missing), "_lines": missing})
    if meta:
        p.steps.append({"path": ".quirebook/project.json", "action": "skip",
                        "detail": f"project already initialised (id {pid[:8]})"})
    else:
        p.steps.append({"path": ".quirebook/project.json", "action": "create",
                        "detail": "new stable project identifier"})
    if git and not (root / ".git").exists():
        p.steps.append({"path": ".git", "action": "create", "detail": "git init (no commits)"})
    p.first_prompt = _render(tpl.get("first_prompt", ""), values)
    return p


def apply(p: Plan) -> Plan:
    root = Path(p.target)
    root.mkdir(parents=True, exist_ok=True)
    for st in p.steps:
        if st["action"] == "skip":
            continue
        if st["path"] == ".gitignore":
            gi = root / ".gitignore"
            text = gi.read_text() if gi.exists() else ""
            if text and not text.endswith("\n"):
                text += "\n"
            gi.write_text(text + "\n".join(st["_lines"]) + "\n")
        elif st["path"] == ".quirebook/project.json":
            (root / ".quirebook").mkdir(exist_ok=True)
            (root / ".quirebook" / "project.json").write_text(json.dumps({
                "id": p.project_id, "name": p.values["name"], "template": p.template,
                "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "description": p.values["description"]}, indent=2, ensure_ascii=False) + "\n")
        elif st["path"] == ".git":
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
        elif "_src" in st:
            dest = root / st["path"]
            if dest.exists():                     # appeared in the meantime: do not overwrite
                st["action"] = "skip"
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(_render(Path(st["_src"]).read_text(), p.values))
    return p


def public_steps(p: Plan) -> list[dict]:
    return [{k: v for k, v in s.items() if not k.startswith("_")} for s in p.steps]