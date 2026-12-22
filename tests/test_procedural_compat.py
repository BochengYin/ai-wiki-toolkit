"""Upgrade and removal contracts for the legacy wiki and learned procedures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ai_wiki_toolkit.cli import app

runner = CliRunner()
START = "<!-- aiwiki-toolkit:start -->"
END = "<!-- aiwiki-toolkit:end -->"
PROCEDURE = (
    "---\nname: group-deploys\ndescription: Group deployment events\n---\n"
    "Group by build_id before sorting.\n"
)


def _run(*args: str, payload: dict[str, str] | None = None) -> str:
    result = runner.invoke(app, list(args), input=json.dumps(payload) if payload else None)
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def _manage(action: str, **fields: str) -> None:
    payload = {"action": action, "name": "group-deploys", **fields}
    assert json.loads(_run("skills", "manage", payload=payload))["success"]


@pytest.fixture
def legacy_files(repo_env: dict[str, Path]) -> dict[Path, bytes]:
    repo = repo_env["repo"]
    wiki = repo / "ai-wiki"
    files = {
        wiki / "memory/index.md": b"# Memory\r\n- [Deploy](deploy.md)\r\n",
        wiki / "memory/deploy.md": "# 旧记录\r\nUse a dry run.".encode(),
        wiki / "people/alice/drafts/draft.md": b"# Work in progress\n",
        repo_env["system_dir"] / "preferences.md": b"Prefer short answers.\n",
        repo / ".agents/skills/my-custom-tool/SKILL.md": b"# Local tool\n",
    }
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return files


def test_upgrade_preserves_prompt_boundaries_local_identity_and_existing_notes(
    repo_env: dict[str, Path], legacy_files: dict[Path, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repo_env["repo"]
    monkeypatch.delenv("AIWIKI_TOOLKIT_HANDLE", raising=False)
    identity = repo / ".env.aiwiki"
    identity.write_text(
        f"LOCAL_SETTING=yes\n# {START}\nAIWIKI_TOOLKIT_ACTOR_HANDLE=alice\n# {END}\n",
        encoding="utf-8",
    )
    prompts = {repo / "AGENTS.md": "\n", repo / "AGENT.md": "\n", repo / "CLAUDE.md": "\r\n"}
    for prompt, newline in prompts.items():
        old = f"# Local rules\n\n{START}\nLegacy managed instructions\n{END}\n\nKeep my rules.\n"
        prompt.write_bytes(old.replace("\n", newline).encode())

    _run("install")
    assert (repo / "ai-wiki/skills").is_dir()
    assert json.loads(_run("skills", "list"))["skills"] == []
    upgraded = {path: path.read_bytes() for path in prompts}
    _run("init")
    _run("install")
    assert identity.read_text(encoding="utf-8").startswith("LOCAL_SETTING=yes\n")
    assert "AIWIKI_TOOLKIT_ACTOR_HANDLE=alice" in identity.read_text(encoding="utf-8")
    for prompt, newline in prompts.items():
        assert prompt.read_bytes() == upgraded[prompt]
        text = prompt.read_bytes().decode("utf-8")
        assert text.startswith(f"# Local rules{newline}{newline}{START}{newline}")
        assert text.endswith(f"{newline}{END}{newline}{newline}Keep my rules.{newline}")
        assert text.count(START) == text.count(END) == 1
        assert "Legacy managed instructions" not in text
        assert "ai-wiki/_toolkit/system.md" in text
    _run("uninstall")
    for prompt, newline in prompts.items():
        assert prompt.read_bytes() == f"# Local rules{newline}{newline}Keep my rules.{newline}".encode()
    assert {path: path.read_bytes() for path in legacy_files} == legacy_files


def test_corrected_procedure_and_legacy_metrics_coexist_after_refresh(
    repo_env: dict[str, Path], legacy_files: dict[Path, bytes]
) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    _run("init", "--handle", "alice")
    _run(
        "record-reuse", "--handle", "alice", "--doc-id", "memory/deploy",
        "--task-id", "deploy", "--retrieval-mode", "lookup",
        "--evidence-mode", "explicit", "--reuse-outcome", "resolved",
    )
    _run(
        "record-reuse-check", "--handle", "alice", "--task-id", "deploy",
        "--check-outcome", "wiki_used",
    )
    logs = {p: p.read_bytes() for p in (wiki / "metrics").rglob("*.jsonl")}
    assert len(logs) == 2
    _manage("create", content=PROCEDURE, category="ops")
    index = _run("skills", "index")
    assert "group-deploys" in index and "build_id" not in index
    _manage("patch", old_string="build_id", new_string="release_hash")
    expected = PROCEDURE.replace("build_id", "release_hash")
    skill = wiki / "skills/ops/group-deploys/SKILL.md"
    assert skill.read_text(encoding="utf-8") == expected
    saved = skill.read_bytes()

    _run("install", "--handle", "alice")
    _run("refresh-metrics")
    _run("doctor", "--handle", "alice", "--strict")
    assert skill.read_bytes() == saved
    assert json.loads(_run("skills", "view", "group-deploys"))["content"] == expected
    assert {path: path.read_bytes() for path in logs} == logs
    assert {path: path.read_bytes() for path in legacy_files} == legacy_files
    managed = wiki / "_toolkit"
    catalog = json.loads((managed / "catalog.json").read_text(encoding="utf-8"))
    assert "memory/deploy" in {doc["doc_id"] for doc in catalog["documents"]}
    task_stats = json.loads((managed / "metrics/task-stats.json").read_text(encoding="utf-8"))
    assert task_stats["tasks"]["deploy"]["last_check_outcome"] == "wiki_used"
    assert task_stats["tasks"]["deploy"]["effective_reuse_count"] == 1


def test_existing_unmanaged_folder_is_not_claimed_as_a_new_procedure(
    repo_env: dict[str, Path],
) -> None:
    folder = repo_env["repo"] / "ai-wiki/skills/ops/group-deploys"
    folder.mkdir(parents=True)
    note = folder / "notes.md"
    note.write_bytes(b"# Existing notes\r\nDo not replace.\r\n")
    _run("install", "--handle", "alice")
    payload = {
        "action": "create",
        "category": "ops",
        "name": "group-deploys",
        "content": PROCEDURE,
    }
    result = runner.invoke(app, ["skills", "manage"], input=json.dumps(payload))
    assert result.exit_code != 0
    assert note.read_bytes() == b"# Existing notes\r\nDo not replace.\r\n"
    assert not (folder / "SKILL.md").exists()


def test_default_removal_and_reinstall_keep_skills_and_only_confirmed_purge_removes_them(
    repo_env: dict[str, Path], legacy_files: dict[Path, bytes]
) -> None:
    repo = repo_env["repo"]
    wiki = repo / "ai-wiki"
    _run("install", "--handle", "alice")
    _manage("create", content=PROCEDURE)
    _manage("write_file", file_path="references/guide.md", file_content="Verify the deployment.")
    files = dict(legacy_files)
    for name in ("SKILL.md", "references/guide.md"):
        path = wiki / "skills/group-deploys" / name
        files[path] = path.read_bytes()
    refused = runner.invoke(app, ["uninstall", "--purge-user-docs"])
    assert refused.exit_code != 0
    assert (wiki / "_toolkit/system.md").exists()
    assert {path: path.read_bytes() for path in files} == files

    _run("uninstall")
    assert not (wiki / "_toolkit").exists()
    assert {path: path.read_bytes() for path in files} == files
    _run("init", "--handle", "alice")
    assert {path: path.read_bytes() for path in files} == files
    linked = _run("skills", "view", "group-deploys", "--file-path", "references/guide.md")
    assert json.loads(linked)["content"] == "Verify the deployment."
    _run("uninstall", "--purge-user-docs", "--yes")
    assert not wiki.exists()
    for path, data in files.items():
        if not path.is_relative_to(wiki):
            assert path.read_bytes() == data


def test_skills_reject_invalid_input_and_leave_legacy_file_in_place(repo_env):
    wiki = repo_env["repo"] / "ai-wiki"
    wiki.mkdir(exist_ok=True)
    legacy = wiki / "skills"
    legacy.write_bytes(b"existing file")
    _run("install", "--handle", "alice")
    for invalid in ("", "[]", '{"action": "create"}', "null", "{}{}"):
        result = runner.invoke(app, ["skills", "manage"], input=invalid)
        assert result.exit_code == 1
        assert not json.loads(result.stdout)["success"]
    result = runner.invoke(app, ["skills", "index"])
    assert result.exit_code == 1
    assert "existing file" in json.loads(result.stdout)["error"]
    assert legacy.read_bytes() == b"existing file"
