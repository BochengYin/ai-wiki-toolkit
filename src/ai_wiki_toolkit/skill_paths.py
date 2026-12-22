"""Skill storage conventions shared by wiki readers and the skill manager."""

from __future__ import annotations

from pathlib import Path

SKILL_SUPPORT_DIRS = frozenset({"references", "templates", "scripts", "assets"})


def is_skill_attachment(path: Path, repo_wiki_dir: Path) -> bool:
    """Recognize linked files without reserving existing user folders named skills."""
    parts = path.relative_to(repo_wiki_dir).parts
    if parts[0] != "skills" or path.name == "SKILL.md":
        return False
    # Categories and attachments can both be nested. Only a SKILL.md directly
    # above a support directory makes that directory part of a procedure.
    for index, folder in enumerate(parts[2:-1], start=2):
        if folder in SKILL_SUPPORT_DIRS:
            skill_dir = repo_wiki_dir.joinpath(*parts[:index])
            if (skill_dir / "SKILL.md").is_file():
                return True
    return False
