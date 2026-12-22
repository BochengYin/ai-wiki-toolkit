"""Generic managed block helpers for text files."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import re


def _managed_block_re(start_marker: str, end_marker: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?ms)^[ \t]*{re.escape(start_marker)}[ \t]*\r?\n.*?^[ \t]*{re.escape(end_marker)}[ \t]*(?P<eol>\r?\n|$)"
    )


def render_managed_block(*, body: str, start_marker: str, end_marker: str) -> str:
    return f"{start_marker}\n{body}\n{end_marker}"


def upsert_managed_block(
    text: str,
    *,
    body: str,
    start_marker: str,
    end_marker: str,
    insert_block: Callable[[str, str], str] | None = None,
) -> str:
    block = render_managed_block(body=body, start_marker=start_marker, end_marker=end_marker)
    pattern = _managed_block_re(start_marker, end_marker)
    if match := pattern.search(text):
        # Preserve all bytes around the managed block, including mixed line endings.
        if "\r\n" in match.group():
            block = block.replace("\n", "\r\n")
        return text[: match.start()] + block + match["eol"] + text[match.end() :]

    newline = "\r\n" if "\r\n" in text else "\n"
    stripped = text.replace("\r\n", "\n").rstrip()
    if stripped and insert_block is not None:
        result = insert_block(stripped, block)
    elif stripped:
        result = f"{stripped}\n\n{block}\n"
    else:
        result = f"{block}\n"
    return result.replace("\n", newline)


def upsert_managed_block_file(
    path: Path,
    *,
    body: str,
    start_marker: str,
    end_marker: str,
    insert_block: Callable[[str, str], str] | None = None,
) -> bool:
    current = path.read_bytes().decode("utf-8") if path.exists() else ""
    updated = upsert_managed_block(
        current,
        body=body,
        start_marker=start_marker,
        end_marker=end_marker,
        insert_block=insert_block,
    )
    if current == updated:
        return False
    path.write_bytes(updated.encode("utf-8"))
    return True


def remove_managed_block(text: str, *, start_marker: str, end_marker: str) -> str:
    pattern = _managed_block_re(start_marker, end_marker)
    match = pattern.search(text)
    if not match:
        return text

    newline = "\r\n" if "\r\n" in match.group() else "\n"
    before = text[: match.start()].rstrip("\r\n")
    after = text[match.end() :].lstrip("\r\n")

    if before and after:
        return f"{before}{newline}{newline}{after}"
    if before:
        return before + newline
    if after:
        return after if after.endswith("\n") else after + newline
    return ""


def remove_managed_block_file(
    path: Path, *, start_marker: str, end_marker: str
) -> tuple[bool, bool]:
    if not path.exists():
        return False, False

    current = path.read_bytes().decode("utf-8")
    updated = remove_managed_block(
        current,
        start_marker=start_marker,
        end_marker=end_marker,
    )
    if updated == current:
        return False, False

    if not updated:
        path.unlink()
        return True, True

    path.write_bytes(updated.encode("utf-8"))
    return True, False
