"""End-to-end receipts in ordinary, upgraded and concurrently used checkouts."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ai_wiki_toolkit import footnote
from ai_wiki_toolkit.cli import app

runner = CliRunner()


def invoke(*args: str, body: dict | None = None, code: int = 0, task: str = "") -> str:
    result = runner.invoke(
        app, list(args), input=json.dumps(body) if body else None,
        env={footnote.TASK_ENV: task},
    )
    assert result.exit_code == code, (args, result.output, result.exception)
    return result.stdout


def cli(*args: str, code: int = 0) -> str:
    return invoke("footnote", *args, code=code)


@pytest.fixture
def wiki(repo_env: dict[str, Path]) -> Path:
    invoke("install", "--handle", "alice")
    path = repo_env["repo"] / "ai-wiki"
    (path / "memory").mkdir(exist_ok=True)
    return path


def test_cli_modes_and_idle_tasks(wiki: Path) -> None:
    assert cli("mode") == "auto\n"
    task = cli("start").strip()
    cli("mode", "sometimes", code=1)
    assert cli("mode") == "auto\n"
    assert cli("report", task) == ""
    for value in ("always", "off", "debug", "auto"):
        assert cli("mode", value).strip() == value
        output = cli("report", task, "--relevance", "not_relevant")
        if value == "always":
            assert output == "AI Wiki · No recorded activity\n"
        elif value == "debug":
            assert "AI Wiki Reuse: no user-owned memory used" in output
            assert "AI Wiki Task Relevance: not_relevant" in output
            assert output.endswith("AI Wiki Write-Back: none\n")
        else:
            assert output == ""


def test_cli_off_preserves_evidence_and_debug_tracks_only_observed_operations(wiki: Path) -> None:
    cli("mode", "off")
    task = cli("start").strip()
    path = "memory/重试.md"
    data = "Private note should never occur in a receipt"
    (wiki / path).write_text(data, encoding="utf-8")
    assert cli("read", task, path) == data
    cli("watch", task, path)
    (wiki / path).write_text("new text", encoding="utf-8")
    cli("watch", task, path)
    cli("watch", task, "memory/extra.md")
    (wiki / "memory/extra.md").write_text("new", encoding="utf-8")
    assert cli("report", task) == ""
    cli("mode", "debug")
    debug = cli("report", task, "--relevance", "relevant")
    assert "AI Wiki Docs Used: memory/重试" in debug
    assert "AI Wiki Task Relevance: relevant" in debug
    assert "AI Wiki Write-Back: memory recorded" in debug
    assert debug.count("AI Wiki Write-Back Path:") == 2
    assert "AI Wiki Write-Back Path: ai-wiki/memory/重试.md" in debug
    assert "AI Wiki Write-Back Path: ai-wiki/memory/extra.md" in debug
    assert "observed change" in debug
    assert data not in debug and str(wiki) not in debug
    assert data not in (wiki / f"_toolkit/metrics/footnotes/{task}.jsonl").read_text()
    (wiki / path).unlink()
    assert cli("report", task, "--relevance", "relevant") == debug
    cli("watch", task, path, code=1)


def test_cli_reuse_claims_and_no_ops_do_not_trigger_auto(wiki: Path) -> None:
    task = cli("start").strip()
    invoke("record-reuse", "--doc-id", "constraints", "--task-id", task,
           "--retrieval-mode", "lookup", "--evidence-mode", "explicit",
           "--reuse-outcome", "resolved", "--handle", "alice")
    invoke("record-reuse-check", "--task-id", task, "--check-outcome", "wiki_used", "--handle", "alice")
    same = "memory/same.md"
    (wiki / same).write_text("same")
    cli("watch", task, same)
    (wiki / same).write_text("same")
    cli("watch", task, "memory/not-written.md")
    cli("read", task, "memory/not-written.md", code=1)
    cli("report", task, "--relevance", "bogus", code=1)
    assert cli("report", task) == ""


def test_cli_isolates_tasks_and_preserves_native_json(wiki: Path) -> None:
    task = cli("start").strip()
    other = cli("start").strip()
    skill = {"name": "rollback", "action": "create", "category": "ops",
             "content": "---\nname: rollback\ndescription: Handle rollbacks\n---\nUse release hash."}
    assert json.loads(invoke("skills", "manage", body=skill, task=task))["success"]
    assert json.loads(invoke("skills", "view", "rollback", task=other))["success"]
    invoke("skills", "view", "missing", task=other, code=1)
    invoke("skills", "manage", body=skill, task=other, code=1)
    invoke("skills", "list", task=other)
    invoke("skills", "index", task=other)
    assert cli("report", other) == "AI Wiki · Read skill `skills/ops/rollback/SKILL.md`\n"
    assert cli("report", task) == "AI Wiki · Created skill `skills/ops/rollback/SKILL.md`\n"
    cli("mode", "debug")
    output = cli("report", other)
    assert "AI Wiki Docs Used: skills/ops/rollback/SKILL" in output
    assert "AI Wiki Write-Back: none" in output
    assert "applied" not in output


@pytest.mark.parametrize("path", ["../outside.md", "_toolkit/system.md", "skills/test/SKILL.md",
                                   "memory/index.md", "/tmp/path.md", "memory/../x.md",
                                   "memory/bad\nname.md", r"memory\bad.md"])
def test_reject_unsafe_targets(wiki: Path, path: str) -> None:
    task = footnote.start(wiki)
    with pytest.raises(ValueError):
        footnote.watch(wiki, task, path)
    with pytest.raises(ValueError):
        footnote.read(wiki, task, path)
    assert footnote.events(wiki, task) == []


def test_reject_links_and_invalid_or_foreign_task(wiki: Path, tmp_path: Path) -> None:
    task = footnote.start(wiki)
    with pytest.raises(ValueError):
        footnote.events(wiki, "../x")
    with pytest.raises(ValueError):
        footnote.events(tmp_path / "foreign", task)
    path = wiki / "memory/external.md"
    target = tmp_path / "outside.md"
    target.write_text("private")
    try:
        path.symlink_to(target)
    except OSError:
        pytest.skip("Requires symlinks")
    with pytest.raises(ValueError):
        footnote.read(wiki, task, "memory/external.md")
    path.unlink()
    os.link(target, path)
    with pytest.raises(ValueError):
        footnote.watch(wiki, task, "memory/external.md")
    journal = wiki / f"_toolkit/metrics/footnotes/{task}.jsonl"
    journal.unlink()
    journal.symlink_to(target)
    with pytest.raises(ValueError):
        footnote.events(wiki, task, finish=True)
    assert target.read_text() == "private"


def test_concurrent_receipts_are_complete(wiki: Path) -> None:
    task = footnote.start(wiki)
    note = "memory/data.md"
    (wiki / note).write_text("test")
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: footnote.read(wiki, task, note), range(20))) == ["test"] * 20
    assert cli("report", task) == "AI Wiki · 20 read\n"


def test_deleted_in_same_task_keeps_events_without_claiming_a_saved_memory(wiki: Path) -> None:
    task = cli("start").strip()
    cli("mode", "debug")
    invoke("skills", "manage", body={
        "name": "draft", "action": "create",
        "content": "---\nname: draft\ndescription: Draft release notes\n---\nCheck release tags."
    }, task=task)
    invoke("skills", "manage", body={"name": "draft", "action": "delete"}, task=task)
    debug = cli("report", task)
    assert "created skill" in debug and "deleted skill" in debug
    assert "AI Wiki Write-Back: none" in debug
    assert "AI Wiki Write-Back Path" not in debug
