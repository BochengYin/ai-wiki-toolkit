"""User-facing task reports, independent of memory decisions and reuse scoring."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import typer

from . import footnote
from .footnote_config import MODES, mode, set_mode
from .paths import RepoRootNotFoundError, build_paths
from .wiki_schema import doc_id_for_relative_path

footnote_app = typer.Typer(help="Configure or report verified memory activity for one task.")
_RELEVANCE = ("relevant", "optional", "not_relevant")


@contextmanager
def _project() -> Iterator[Path]:
    try:
        home = build_paths().repo_wiki_dir
        if not (home / "_toolkit" / "system.md").is_file():
            raise ValueError("Run aiwiki-toolkit install in this repository first.")
        yield home
    except (RepoRootNotFoundError, ValueError, OSError, RecursionError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@footnote_app.command("mode")
def preference(value: str | None = typer.Argument(None, help=", ".join(MODES))) -> None:
    """Show or set the local mode. Reinstalling preserves this selection."""
    with _project() as home:
        if value is not None:
            set_mode(home, value)
        typer.echo(mode(home))


@footnote_app.command("start")
def begin() -> None:
    """Print a fresh task token for AIWIKI_FOOTNOTE_TASK."""
    with _project() as home:
        typer.echo(footnote.start(home))


@footnote_app.command("read")
def read_note(task: str, path: str) -> None:
    """Read a user-owned Markdown note by its wiki-relative path."""
    with _project() as home:
        typer.echo(footnote.read(home, task, path), nl=False)


@footnote_app.command("watch")
def watch_note(task: str, path: str) -> None:
    """Before editing a legacy memory/*.md note, capture its prior content digest."""
    with _project() as home:
        footnote.watch(home, task, path)


def _brief(rows: list[dict]) -> str:
    if not rows:
        return "AI Wiki · No recorded activity"
    if len(rows) == 1:
        event = rows[0]
        label = event["action"].capitalize()
        suffix = " (observed change)" if event.get("watched") else ""
        return f"AI Wiki · {label} {event['kind']} `{event['path']}`{suffix}"

    counts = Counter(row["action"] for row in rows)
    return "AI Wiki · " + " · ".join(
        f"{counts[action]} {action}"
        for action in footnote.ACTIONS if counts[action]
    )


def _debug(rows: list[dict], relevance: str) -> str:
    reads = {doc_id_for_relative_path(row["path"]) for row in rows if row["action"] == "read"}
    writes: set[str] = set()
    for row in rows:
        path = row["path"]
        if row["action"] in {"created", "updated"}:
            writes.add(path)
        elif row["action"] == "deleted":
            writes.discard(path)
            if row["kind"] == "skill" and path.endswith("/SKILL.md"):
                # Removing a skill removes any newly written attachments too.
                directory = path.removesuffix("SKILL.md")
                writes = {entry for entry in writes if not entry.startswith(directory)}
    lines = [
        "AI Wiki Reuse: " + ("user-owned memory used" if reads else "no user-owned memory used"),
        f"AI Wiki Task Relevance: {relevance}",
    ]
    if reads:
        lines.append("AI Wiki Docs Used: " + ", ".join(sorted(reads)))
    lines.extend(["AI Wiki Impact: not assessed", "AI Wiki Missed Memory: not assessed"])
    for row in rows:
        source = "observed change" if row.get("watched") else "tool"
        lines.append(f"AI Wiki Event: {row['action']} {row['kind']} `{row['path']}` ({source})")
    lines.append("AI Wiki Write-Back: " + ("memory recorded" if writes else "none"))
    for path in sorted(writes):
        lines.append(f"AI Wiki Write-Back Path: ai-wiki/{path}")
    return "\n".join(lines)


@footnote_app.command("report")
def report(
    task: str,
    relevance: str = typer.Option("optional", "--relevance", help=", ".join(_RELEVANCE)),
) -> None:
    """Close one task. Repeating this command renders the same frozen evidence."""
    with _project() as home:
        if relevance not in _RELEVANCE:
            raise ValueError("Expected relevance: " + ", ".join(_RELEVANCE))
        display = mode(home)
        rows = footnote.events(home, task, finish=True)
        if display == "off" or (display == "auto" and not rows):
            return
        typer.echo(_debug(rows, relevance) if display == "debug" else _brief(rows))
