"""Per-checkout footnote preference, separate from team prompts and shared data."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

MODES = ("off", "auto", "always", "debug")


def mode_path(home: Path) -> Path:
    from .procedural.locking import is_link

    toolkit = home / "_toolkit"
    path = toolkit / "metrics" / "footnote-mode"
    if any(is_link(p) for p in (home, toolkit, toolkit / "system.md", path.parent, path)):
        raise ValueError("Footnote settings must not use links")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Expected a regular, unlinked footnote mode file")
    return path


def _validate(value: str) -> str:
    if value not in MODES:
        raise ValueError(f"Expected a footnote mode from {', '.join(MODES)}")
    return value


def mode(home: Path) -> str:
    """Preserve the full footer for pre-mode installations, including before refresh."""
    path = mode_path(home)
    if not path.exists():
        # A fresh clone can contain the team's managed prompt without local settings.
        system = home / "_toolkit" / "system.md"
        if system.is_file() and b"## Task Footnote" not in system.read_bytes():
            return "debug"
        return "auto"
    return _validate(path.read_text(encoding="utf-8").strip())


def set_mode(home: Path, value: str) -> None:
    """Atomically publish one preference in the ignored local metrics directory."""
    _validate(value)
    path = mode_path(home)
    if not (home / "_toolkit" / "system.md").is_file():
        raise ValueError("Run aiwiki-toolkit install in this repository first.")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=path.parent)
    temp = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as stream:
            stream.write(value + "\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
