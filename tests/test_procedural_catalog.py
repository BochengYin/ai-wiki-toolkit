"""Procedures are reusable documents. Their linked files are not separate notes."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ai_wiki_toolkit.cli import app
from ai_wiki_toolkit.diagnostics import build_memory_diagnostics_report
from ai_wiki_toolkit.weekly_report import generate_weekly_report
from ai_wiki_toolkit.wiki_schema import build_repo_catalog

NOW = datetime(2026, 5, 13, 12, tzinfo=timezone.utc)
PROCEDURE = (
    "---\nname: group-deploys\ndescription: Group deployment events\n---\n"
    "# Deployment grouping\n\nGroup by release hash.\n"
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.mark.parametrize("folder", ["skills/group-deploys", "skills/ops/ci/group-deploys"])
def test_catalog_and_weekly_coverage_distinguish_attachments_from_older_notes(
    repo_env: dict[str, Path], folder: str
) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    _write(wiki / folder / "SKILL.md", PROCEDURE)
    for subdir in ("references", "templates", "scripts", "assets"):
        _write(wiki / folder / subdir / "nested/example.md", "# Supporting material\n")
    legacy_ids = {
        "skills/legacy/references/guide",
        "skills/references/overview",
        "skills/ops/ci/templates/checklist",
        f"{folder}/notes",
        "memory/references/guide",
    }
    for doc_id in legacy_ids:
        _write(wiki / f"{doc_id}.md", "# Older user note\n")

    documents = {doc["doc_id"]: doc for doc in build_repo_catalog(wiki)["documents"]}
    assert set(documents) == legacy_ids | {f"{folder}/SKILL"}
    skill = documents[f"{folder}/SKILL"]
    assert skill["kind"] == "skill"
    assert skill["short_description"] == "Group deployment events"
    assert skill["path"] == f"ai-wiki/{folder}/SKILL.md"
    assert all(documents[key]["kind"] == "document" for key in legacy_ids)

    weekly = generate_weekly_report(wiki, handle="alice", now=NOW)
    unreferenced = weekly.report["coverage"]["unreferenced_documents"]
    assert {doc["doc_id"] for doc in unreferenced} == set(documents)


def test_record_reuse_and_reports_credit_the_procedure_without_reading_its_attachments(
    repo_env: dict[str, Path],
) -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["install", "--handle", "alice"]).exit_code == 0
    wiki = repo_env["repo"] / "ai-wiki"
    doc_id = "skills/ops/group-deploys/SKILL"
    skill = wiki / f"{doc_id}.md"
    _write(skill, PROCEDURE)
    # This attachment cannot be parsed as a UTF-8 note.
    attachment = skill.parent / "references/legacy.md"
    attachment.parent.mkdir()
    attachment.write_bytes(b"\xff\xfe")

    result = runner.invoke(app, [
        "record-reuse", "--handle", "alice", "--doc-id", doc_id,
        "--task-id", "deploy", "--retrieval-mode", "lookup",
        "--evidence-mode", "explicit", "--reuse-outcome", "resolved",
        "--observed-at", NOW.isoformat(),
    ])
    assert result.exit_code == 0, (result.output, result.exception)
    event = json.loads((wiki / "metrics/reuse-events/alice.jsonl").read_text(encoding="utf-8"))
    assert (event["doc_id"], event["doc_kind"]) == (doc_id, "skill")

    diagnostics = build_memory_diagnostics_report(wiki, high_roi_min_events=1)
    item, = diagnostics["high_roi_memory"]
    assert (item["doc_id"], item["title"]) == (doc_id, "Deployment grouping")
    weekly = generate_weekly_report(wiki, handle="alice", now=NOW)
    covered, = weekly.report["coverage"]["referenced_eligible_documents"]
    assert (covered["doc_id"], covered["doc_kind"]) == (doc_id, "skill")
