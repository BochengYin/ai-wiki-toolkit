"""Check the installed workflow, including executable examples for coding agents."""

from __future__ import annotations

import json
import re
from pathlib import Path

from typer.testing import CliRunner

from ai_wiki_toolkit.cli import app

runner = CliRunner()


def test_install_refreshes_both_managed_workflows_without_changing_user_notes(
    repo_env: dict[str, Path],
) -> None:
    repo = repo_env["repo"]
    wiki = repo / "ai-wiki"
    rules = wiki / "_toolkit" / "system.md"
    update = repo / ".agents/skills/ai-wiki-update-check/SKILL.md"
    reuse = repo / ".agents/skills/ai-wiki-reuse-check/SKILL.md"
    for path in (rules, update, reuse):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Legacy managed guidance.\n", encoding="utf-8")
    old_index = wiki / "memory/index.md"
    old_index.parent.mkdir(parents=True)
    old_index.write_bytes(b"# Index\r\n- [Audit](audit.md)\r\n")
    for name in ("AGENTS.md", "CLAUDE.md"):
        (repo / name).write_text("Keep this project policy.\n", encoding="utf-8")

    result = runner.invoke(app, ["install", "--handle", "alice"])
    assert result.exit_code == 0, result.output
    for name in ("AGENTS.md", "CLAUDE.md"):
        prompt = (repo / name).read_text(encoding="utf-8")
        assert prompt.startswith("Keep this project policy.")
        assert "ai-wiki/_toolkit/system.md" in prompt
    system = rules.read_text(encoding="utf-8")
    assert system.index("ai-wiki/memory/index.md") < system.index("aiwiki-toolkit skills index")
    assert "at most one strong match across both indexes" in system
    assert "aiwiki-toolkit skills view NAME" in system
    assert "If the skills command is unavailable" in system
    assert "aiwiki-toolkit skills manage" in update.read_text(encoding="utf-8")
    assert "skills/compare-json/SKILL" in reuse.read_text(encoding="utf-8")
    assert old_index.read_bytes() == b"# Index\r\n- [Audit](audit.md)\r\n"


def test_workflow_json_examples_create_and_patch_one_procedure(
    repo_env: dict[str, Path],
) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    installed = runner.invoke(app, ["init", "--handle", "alice"])
    assert installed.exit_code == 0, installed.output
    before = (wiki / "memory/index.md").read_bytes()
    guide = (wiki / "_toolkit/workflows.md").read_text(encoding="utf-8")
    examples = re.findall(r"```json\n(.*?)\n```", guide, flags=re.DOTALL)
    assert [json.loads(body)["action"] for body in examples] == ["create", "patch"]
    for body in examples:
        result = runner.invoke(app, ["skills", "manage"], input=body)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["success"]

    index = runner.invoke(app, ["skills", "index"])
    assert index.exit_code == 0, index.output
    assert "compare-json" in index.stdout
    assert "Preserve array order" not in index.stdout
    skill = runner.invoke(app, ["skills", "view", "compare-json"])
    assert skill.exit_code == 0, skill.output
    viewed = json.loads(skill.stdout)
    assert json.loads(examples[1])["new_string"] in viewed["content"]
    assert (wiki / "memory/index.md").read_bytes() == before
    assert list((wiki / "skills").rglob("SKILL.md")) == [
        wiki / "skills/compare-json/SKILL.md"
    ]
    doc_id = f"skills/{Path(viewed['path']).with_suffix('').as_posix()}"
    logged = runner.invoke(
        app,
        [
            "record-reuse",
            "--doc-id",
            doc_id,
            "--task-id",
            "test-snapshots",
            "--retrieval-mode",
            "lookup",
            "--evidence-mode",
            "explicit",
            "--reuse-outcome",
            "resolved",
        ],
    )
    assert logged.exit_code == 0, logged.output
    events = wiki / "metrics/reuse-events/alice.jsonl"
    assert json.loads(events.read_text(encoding="utf-8"))["doc_id"] == "skills/compare-json/SKILL"
