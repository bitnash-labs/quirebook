"""Project initialisation from templates."""
import json
import subprocess

import pytest


def test_init_creates_files_and_identity(env):
    from quirebook import projinit
    target = env.work / "nuovo"
    p = projinit.apply(projinit.plan(str(target), "python", "Expenses", "Monthly expense analysis"))
    claude_md = (target / "CLAUDE.md").read_text()
    assert claude_md.startswith("# Expenses") and "Monthly expense analysis" in claude_md and "{{" not in claude_md
    assert "Bash(uv run *)" in json.loads((target / ".claude" / "settings.json").read_text())["permissions"]["allow"]
    meta = json.loads((target / ".quirebook" / "project.json").read_text())
    assert meta["id"] == p.project_id and meta["template"] == "python"
    assert (target / ".git").is_dir()
    assert "Monthly expense analysis" in p.first_prompt


def test_init_never_overwrites_and_merges_gitignore(env):
    from quirebook import projinit
    target = env.proj_a
    (target / "CLAUDE.md").write_text("mio")
    (target / ".gitignore").write_text("node_modules/\n.env")          # no trailing newline
    p = projinit.plan(str(target), "web", git=False)
    actions = {s["path"]: s["action"] for s in projinit.public_steps(p)}
    assert actions["CLAUDE.md"] == "skip" and actions[".gitignore"] == "merge"
    projinit.apply(p)
    assert (target / "CLAUDE.md").read_text() == "mio"
    lines = (target / ".gitignore").read_text().splitlines()
    assert lines.count("node_modules/") == 1 and lines.count(".env") == 1 and "dist/" in lines
    assert not (target / ".git").exists()


def test_reinit_keeps_project_id(env):
    from quirebook import projinit
    target = env.work / "x"
    first = projinit.apply(projinit.plan(str(target), "base"))
    second = projinit.plan(str(target), "base")
    assert second.project_id == first.project_id
    assert {s["path"]: s["action"] for s in projinit.public_steps(second)}[".quirebook/project.json"] == "skip"


def test_init_refuses_outside_home(env):
    from quirebook import projinit
    with pytest.raises(ValueError, match="home"):
        projinit.plan("/etc/qb-test", "base")


def test_user_template_overrides_builtin(env):
    from quirebook import projinit
    d = projinit.user_templates_dir() / "base"
    (d / "files").mkdir(parents=True)
    (d / "template.json").write_text(json.dumps({"description": "my base", "first_prompt": "hello {{name}}"}))
    (d / "files" / "NOTE.md").write_text("# {{name}}")
    t = projinit.list_templates()["base"]
    assert t["origin"] == "user" and t["files"] == ["NOTE.md"]


def test_init_api_and_registered_project_shows_up(env):
    from fastapi.testclient import TestClient
    from quirebook.web import create_app
    target = env.work / "vuoto"
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        h = {"X-Quirebook": "1"}
        prev = c.post("/api/projects/init", headers=h, json={"target": str(target), "template": "base"}).json()
        assert prev["applied"] is False and not target.exists()
        done = c.post("/api/projects/init", headers=h, json={"target": str(target), "template": "base",
                                                             "dry_run": False}).json()
        assert done["applied"] and (target / "CLAUDE.md").exists()
        roots = [r["root"] for r in c.get("/api/project-groups").json()]
        assert str(target.resolve()) in roots or str(target) in roots     # visible even without sessions