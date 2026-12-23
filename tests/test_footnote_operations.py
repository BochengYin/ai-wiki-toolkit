"""Receipts describe exposed content and committed changes, not tool attempts."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_wiki_toolkit import footnote
from ai_wiki_toolkit.procedural import ProceduralMemory
from ai_wiki_toolkit.procedural._hermes import skill_manager_tool

DOC = "---\nname: group-deployments\ndescription: Acorn rollout groupings\n---\nUse release_hash."
NAME = "group-deployments"
SKILL = "skills/ops/release/group-deployments/SKILL.md"


def _observe(home: Path, monkeypatch: pytest.MonkeyPatch):
    token = footnote.start(home)
    monkeypatch.setenv(footnote.TASK_ENV, token)

    def read():
        return [(r["action"], r["kind"], r["path"]) for r in footnote.events(home, token)]

    return read


def test_skill_change_rollback_and_linked_file(tmp_path, monkeypatch):
    procedures = ProceduralMemory(tmp_path)
    receipts = _observe(tmp_path, monkeypatch)

    def manage(action, **args):
        return procedures.call("skill_manage", dict(action=action, name=NAME, **args))["success"]

    assert manage("create", category="ops/release", content=DOC)
    assert not manage("create", category="ops/release", content=DOC)
    assert procedures.index()
    assert procedures.call("skills_list", {})["success"]
    assert not procedures.call("skill_view", {"name": "absent"})["success"]
    assert manage("edit", content=DOC)
    with monkeypatch.context() as patch:
        patch.setattr(skill_manager_tool, "_security_scan_skill", lambda _: "rejected")
        assert not manage("edit", content=DOC + " Unapproved.")
    assert receipts() == [("created", "skill", SKILL)]
    item = procedures.call("skill_view", {"name": NAME})
    assert item["content"] == DOC
    assert manage("patch", old_string="release_hash", new_string="deployment_id")
    link = "references/guide.md"
    support = SKILL.removesuffix("SKILL.md") + link
    for text in ("One.", "One.", "Two."):
        assert manage("write_file", file_path=link, file_content=text)
    assert procedures.call("skill_view", {"name": NAME, "file_path": link})["content"] == "Two."
    assert manage("remove_file", file_path=link)
    assert manage("delete")
    assert receipts() == [
        ("created", "skill", SKILL),
        ("read", "skill", SKILL),
        ("updated", "skill", SKILL),
        ("created", "skill", support),
        ("updated", "skill", support),
        ("read", "skill", support),
        ("deleted", "skill", support),
        ("deleted", "skill", SKILL),
    ]


def test_digest_failure_does_not_reject_a_committed_write(tmp_path, monkeypatch):
    procedures = ProceduralMemory(tmp_path)
    receipts = _observe(tmp_path, monkeypatch)

    def unavailable(path):
        if path.exists():
            raise OSError("non-readable digest")
        return None

    monkeypatch.setattr("ai_wiki_toolkit.procedural._digest", unavailable)
    created = procedures.call("skill_manage", dict(action="create", name=NAME, content=DOC))
    assert created["success"]
    assert Path(created["skill_md"]).read_text(encoding="utf-8") == DOC
    assert receipts() == []
