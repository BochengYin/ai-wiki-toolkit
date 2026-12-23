from __future__ import annotations

from pathlib import Path

from ai_wiki_toolkit.scaffold import install_workspace


def test_installed_footnote_covers_one_task_and_keeps_telemetry(repo_env: dict[str, Path]) -> None:
    repo = repo_env["repo"]
    install_workspace(start=repo, handle="alice")
    managed = repo / "ai-wiki/_toolkit"
    system = (managed / "system.md").read_text(encoding="utf-8")
    assert system.index("aiwiki-toolkit footnote start") < system.index("aiwiki-toolkit skills index")
    assert "AIWIKI_FOOTNOTE_TASK=<token> aiwiki-toolkit skills view NAME" in system
    assert "footnote read <token> memory/example.md" in system
    assert "footnote watch <token> memory/example.md" in system
    assert "footnote report <token> --relevance" in system
    for name in ("auto", "always", "debug", "off"):
        assert f"`{name}`" in system

    workflows = (managed / "workflows.md").read_text(encoding="utf-8")
    for rules in (system, workflows):
        assert "aiwiki-toolkit record-reuse-check" in rules
        assert "structured-only" in rules
        assert "AI Wiki Write-Back:" not in rules
        assert "required AI wiki footer" not in rules


def test_refresh_limits_manual_footers_to_legacy_cli(repo_env: dict[str, Path]) -> None:
    repo = repo_env["repo"]
    skills = repo / ".agents/skills"
    checks = [skills / f"ai-wiki-{name}-check" for name in ("reuse", "update")]
    legacy = "This evidence footer is mandatory"
    for check in checks:
        (check / "references").mkdir(parents=True)
        (check / "SKILL.md").write_text(legacy, encoding="utf-8")
        (check / "references/output-contract.md").write_text(legacy, encoding="utf-8")

    install_workspace(start=repo, handle="alice")
    for check, field in zip(checks, ("AI Wiki Reuse:", "AI Wiki Write-Back:"), strict=True):
        skill = (check / "SKILL.md").read_text(encoding="utf-8")
        assert legacy not in skill
        contract = (check / "references/output-contract.md").read_text(encoding="utf-8")
        current, fallback = contract.split("## Legacy fallback", 1)
        assert "footnote report <token>" in current
        assert "structured-only" in current
        assert "Empty output" in current
        assert field not in current
        assert field in fallback
