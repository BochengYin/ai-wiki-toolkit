"""Task-scoped evidence. Only the named task observes an operation, even across processes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, TextIO

from .procedural.locking import is_link, locked

TASK_ENV = "AIWIKI_FOOTNOTE_TASK"
ACTIONS = ("read", "created", "updated", "deleted")
KINDS = ("note", "skill")


def _directory(home: Path) -> Path:
    directory = home
    for part in ("", "_toolkit", "metrics", "footnotes"):
        directory /= part
        if is_link(directory):
            raise ValueError("Footnote storage must not use links")
    return directory


def start(home: Path) -> str:
    """Create an isolated local journal. Never guess the current task from recent events."""
    directory = _directory(home)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = secrets.token_hex(16)
    (directory / f"{token}.jsonl").touch(mode=0o600, exist_ok=False)
    return token


@contextmanager
def _journal(home: Path, token: str) -> Iterator[TextIO]:
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid footnote task")
    directory = _directory(home)
    path = directory / f"{token}.jsonl"
    if is_link(path) or not path.is_file():
        raise ValueError("Unknown footnote task in this repository")
    with locked(directory):
        flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "r+", encoding="utf-8", newline="\n") as stream:
            if os.fstat(stream.fileno()).st_nlink != 1:
                raise ValueError("Invalid footnote journal")
            yield stream


def _safe_relative(path: str) -> None:
    if (
        not isinstance(path, str) or not path.isprintable()
        or any(c in path for c in ("\\", ":", "`"))
        or any(not p or p.startswith(".") or p.endswith((" ", ".")) for p in path.split("/"))
    ):
        raise ValueError("Expected a safe path relative to ai-wiki/")


def _note(home: Path, path: str, *, watch: bool = False) -> Path:
    _safe_relative(path)
    parts = path.casefold().split("/")
    if (
        parts[0] in {"_toolkit", "metrics", "work", "skills"}
        or not parts[-1].endswith(".md") or parts[-1] == "index.md"
        or (watch and (parts[0] != "memory" or len(parts) < 2))
    ):
        raise ValueError("Expected a user-owned wiki note, excluding indexes and managed files")
    target = home
    for part in path.split("/"):
        target /= part
        if is_link(target):
            raise ValueError("Wiki notes must not use links")
    if target.exists() and (not target.is_file() or target.stat().st_nlink != 1):
        raise ValueError("Expected a regular wiki note")
    return target


def _digest(home: Path, path: str) -> str | None:
    target = _note(home, path, watch=True)
    if not target.exists():
        return None
    with target.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _rows(stream: TextIO) -> list[dict]:
    rows = []
    for line in stream:
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("Invalid footnote event")
        action = row.get("action")
        if rows and rows[-1]["action"] == "closed":
            raise ValueError("Events after task completion")
        if action != "closed":
            _safe_relative(row.get("path"))
        if action == "watch":
            before = row.get("before", "")
            if before is not None and not re.fullmatch(r"[0-9a-f]{64}", str(before)):
                raise ValueError("Invalid footnote watch")
        elif action != "closed" and (action not in ACTIONS or row.get("kind") not in KINDS):
            raise ValueError("Invalid footnote event")
        rows.append(row)
    return rows


def _append(home: Path, token: str, row: dict) -> None:
    with _journal(home, token) as stream:
        rows = _rows(stream)
        if rows and rows[-1]["action"] == "closed":
            raise ValueError("Footnote task already completed")
        stream.write(json.dumps(row) + "\n")


def record(home: Path, action: str, path: str, *, kind: str) -> None:
    """Called by the successful tool itself. Telemetry errors never undo an actual write."""
    token = os.environ.get(TASK_ENV)
    if not token:
        return
    try:
        _safe_relative(path)
        if action not in ACTIONS or kind not in KINDS:
            raise ValueError("Invalid footnote event")
        _append(home, token, dict(action=action, kind=kind, path=path))
    except (OSError, ValueError, RecursionError):
        print("AI Wiki: footnote event unavailable. Check the task token and storage.", file=sys.stderr)


def read(home: Path, token: str, path: str) -> str:
    """Deliver one explicit, user-owned Markdown document and log only its name."""
    _directory(home)
    text = _note(home, path).read_text(encoding="utf-8")
    _append(home, token, dict(action="read", kind="note", path=path))
    return text


def watch(home: Path, token: str, path: str) -> None:
    """Observe a specific legacy note edited by a host outside the memory API."""
    _directory(home)
    _append(home, token, dict(action="watch", path=path, before=_digest(home, path)))


def events(home: Path, token: str, *, finish: bool = False) -> list[dict]:
    """Finalize watched paths once, so re-rendering cannot capture a later task's edits."""
    with _journal(home, token) as stream:
        rows = _rows(stream)
        observed = [row for row in rows if row["action"] in ACTIONS]
        if not finish or (rows and rows[-1]["action"] == "closed"):
            return observed
        watches = {}
        for row in rows:
            if row["action"] == "watch":
                watches.setdefault(row["path"], row["before"])
        changes = []
        for path, before in watches.items():
            after = _digest(home, path)
            if before == after:
                continue
            action = "created" if before is None else "deleted" if after is None else "updated"
            changes.append(dict(action=action, path=path, kind="note", watched=True))
        stream.write("".join(json.dumps(row) + "\n" for row in [*changes, {"action": "closed"}]))
        return observed + changes
