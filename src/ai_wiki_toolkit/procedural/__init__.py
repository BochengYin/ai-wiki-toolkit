"""Hermes 0.4.0 procedural memory for agents with an explicit, isolated store."""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path, PureWindowsPath

from .locking import is_link, locked

from . import _hermes as core
from ._hermes import (
    prompt_builder,
    skill_manager_tool,
    skills_tool,
)

_FUNCTIONS = {
    "skills_list": skills_tool.skills_list,
    "skill_view": skills_tool.skill_view,
    "skill_manage": skill_manager_tool.skill_manage,
}
_SCHEMAS = [
    skills_tool.SKILLS_LIST_SCHEMA,
    skills_tool.SKILL_VIEW_SCHEMA,
    skill_manager_tool.SKILL_MANAGE_SCHEMA,
]
_FIELDS = {s["name"]: set(s["parameters"]["properties"]) for s in _SCHEMAS}


def _safe_path(value: str) -> bool:
    return bool(value) and not (
        PureWindowsPath(value).drive
        or ":" in value
        or value.startswith("/")
        or any(ord(c) < 32 for c in value)
        or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
               for part in value.split("/"))
        or "\\" in value
        or "\0" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    )


def _arguments(name, args):
    if name not in _FUNCTIONS or not isinstance(args, dict) or args.keys() - _FIELDS[name]:
        raise ValueError("Unknown tool or parameter")
    if name == "skill_view" and not args.get("name"):
        raise ValueError("A nonempty skill name is required")
    for key, value in args.items():
        if value is None:
            continue
        if not isinstance(value, bool if key == "replace_all" else str):
            raise ValueError(f"Invalid {key}")
        if key in {"category", "name", "file_path"} and value and not _safe_path(value):
            raise ValueError(f"Unsafe {key}")
        if key == "name" and any(c in value for c in "*?[]"):
            raise ValueError("Invalid skill name")
    if name == "skill_manage":
        if not skill_manager_tool.VALID_NAME_RE.fullmatch(args.get("name") or ""):
            raise ValueError("Invalid skill name")
        category = args.get("category")
        if category and any(not re.fullmatch(r"[\w.-]+", p) for p in category.split("/")):
            raise ValueError("Invalid category")


def _check_tree(root: Path):
    # This directory is for a single trusted owner, never an arbitrary checkout.
    if is_link(root):
        raise ValueError("Skill storage may not use links")
    if root.exists() and not root.is_dir():
        raise ValueError("Skill storage is occupied by an existing file")
    for path in root.rglob("*"):
        if is_link(path) or (
            not path.is_dir() and (not path.is_file() or path.stat().st_nlink != 1)
        ):
            raise ValueError("Linked or special files in the skill store are not supported")


def _guard_mutation(root, args):
    # Prevent a parent skill from taking ownership of a category containing skills.
    # Upstream delete and rollback can recursively remove a skill directory.
    name = args["name"]
    if args.get("action") == "create":
        dest = root / (args.get("category") or "") / name
        if dest.exists() and not skill_manager_tool._find_skill(name):
            raise ValueError("Destination belongs to another directory")
        if any((root / p / "SKILL.md").exists() for p in dest.relative_to(root).parents):
            raise ValueError("Cannot create a nested skill")
    if args.get("action") == "delete":
        for doc in root.rglob("SKILL.md"):
            if doc.parent.name == name and (
                doc.parent == root or any(p != doc for p in doc.parent.rglob("SKILL.md"))
            ):
                raise ValueError("Refusing to remove a skill collection")
    if args.get("file_path") and Path(args["file_path"]).name.lower() == "skill.md":
        raise ValueError("Use edit or patch for SKILL.md")


def _skill_target(root: Path, tool: str, args: dict) -> Path | None:
    """Resolve the single file touched by Hermes while its project lock is held."""
    name = args["name"]
    action = args.get("action")
    if action == "create":
        return root / (args.get("category") or "") / name / "SKILL.md"
    directory = root / name
    if tool != "skill_view" or not (directory / "SKILL.md").is_file():
        skill = skill_manager_tool._find_skill(name)
        if not skill:
            return None
        directory = skill["path"]
    if tool == "skill_view" or action in ("write_file", "remove_file", "patch"):
        return directory / (args.get("file_path") or "SKILL.md")
    return directory / "SKILL.md"


def _digest(path: Path) -> bytes | None:
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


class ProceduralMemory:
    """One persistent bank. Bind one per project/user, never a shared global home."""

    guidance = prompt_builder.SKILLS_GUIDANCE
    review_prompt = prompt_builder._SKILL_REVIEW_PROMPT

    def __init__(self, home: str | Path, *, disabled=()):
        self.home = Path(home).expanduser().absolute()
        self.disabled = frozenset(disabled)
        if is_link(self.home):
            raise ValueError("The memory home must not be a symlink")
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)

    @classmethod
    def for_repo(cls, start: Path | None = None) -> ProceduralMemory:
        """Use the installed repository wiki, including from nested working directories."""
        from ai_wiki_toolkit.paths import build_paths

        paths = build_paths(start)
        if is_link(paths.repo_wiki_dir) or is_link(paths.repo_toolkit_dir):
            raise ValueError("Wiki storage must not use links")
        if not (paths.repo_toolkit_dir / "system.md").is_file():
            raise ValueError("Run aiwiki-toolkit install in this repository first.")
        return cls(paths.repo_wiki_dir)

    @property
    def schemas(self):
        """OpenAI function definitions, without a provider-specific envelope."""
        return deepcopy(_SCHEMAS)

    @contextmanager
    def _bound(self):
        # Isolate concurrent instances and serialize read-modify-write and rollback.
        if is_link(self.home):
            raise ValueError("The memory home must not be a symlink")
        with locked(self.home / "_toolkit"):
            _check_tree(self.home / "skills")
            token = core.home.set(self.home)
            disabled = core.disabled_skills.set(self.disabled)
            try:
                yield
            finally:
                core.disabled_skills.reset(disabled)
                core.home.reset(token)

    def index(self, available_tools=None, available_toolsets=None, *, compact_only=False) -> str:
        """Compact discovery prompt with platform and tool applicability filters."""
        with self._bound():
            return prompt_builder.build_skills_system_prompt(
                available_tools, available_toolsets, compact_only=compact_only
            )

    def call(self, name: str, arguments: dict) -> dict:
        """Dispatch skill tools only. Linked files are data and are never executed."""
        try:
            _arguments(name, arguments)
            with self._bound():
                if name == "skill_manage":
                    _guard_mutation(self.home / "skills", arguments)
                if os.environ.get("AIWIKI_FOOTNOTE_TASK") and name != "skills_list":
                    return self._observed_call(name, arguments)
                return json.loads(_FUNCTIONS[name](**arguments))
        except (TypeError, ValueError, OSError) as exc:
            return {"success": False, "error": str(exc)}

    def _observed_call(self, name: str, arguments: dict) -> dict:
        """Observe the real file under lock, including no-op edits and scan rollbacks."""
        writing = name == "skill_manage"
        try:
            target = _skill_target(self.home / "skills", name, arguments)
            before = _digest(target) if writing and target else None
        except OSError:
            # Missing evidence must not prevent a tool from running.
            target = None
        result = json.loads(_FUNCTIONS[name](**arguments))
        if target is None or not result.get("success") or result.get("is_binary"):
            return result
        change = "read"
        if writing:
            try:
                after = _digest(target)
            except OSError:
                return result
            if after == before:
                return result
            if after is None:
                change = "deleted"
            else:
                change = "created" if before is None else "updated"
        from ..footnote import record

        record(self.home, change, target.relative_to(self.home).as_posix(), kind="skill")
        return result
