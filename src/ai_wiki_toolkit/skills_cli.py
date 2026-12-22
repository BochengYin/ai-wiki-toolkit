"""Offline, project-scoped Hermes skill tools. No model credentials are needed."""

from __future__ import annotations

import json
import sys
from typing import NoReturn

import typer

from .paths import RepoRootNotFoundError

skills_app = typer.Typer(help="Discover, read and maintain procedures under ai-wiki/skills/.")


def _emit(result: dict) -> None:
    typer.echo(json.dumps(result, ensure_ascii=False))
    if not result.get("success"):
        raise typer.Exit(code=1)


def _error(message: str) -> NoReturn:
    typer.echo(json.dumps({"success": False, "error": message}, ensure_ascii=False))
    raise typer.Exit(code=1)


def _memory():
    from .procedural import ProceduralMemory

    try:
        return ProceduralMemory.for_repo()
    except (RepoRootNotFoundError, OSError, ValueError) as exc:
        _error(str(exc))


@skills_app.command("index")
def index() -> None:
    """Show the compact skill index, without instructions or skill bodies."""
    try:
        catalog = _memory().index(compact_only=True)
    except (OSError, ValueError) as exc:
        _error(str(exc))
    if catalog:
        typer.echo(catalog)


@skills_app.command("list")
def list_skills(category: str | None = typer.Option(None, "--category")) -> None:
    """List available skills as JSON, optionally filtering by category."""
    _emit(_memory().call("skills_list", {"category": category}))


@skills_app.command("view")
def view(name: str, file_path: str | None = typer.Option(None, "--file-path")) -> None:
    """Read one named skill or a supporting file as JSON. Never execute it."""
    _emit(_memory().call("skill_view", {"name": name, "file_path": file_path}))


@skills_app.command("manage")
def manage() -> None:
    """Read one skill_manage JSON object from stdin and return a JSON receipt."""
    try:
        args = json.load(sys.stdin)
    except (ValueError, RecursionError) as exc:
        _error(f"Expected one JSON object on stdin: {exc}")
    _emit(_memory().call("skill_manage", args))
