"""Serialize access to one project's skill files, including on Windows."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def is_link(path: Path) -> bool:
    """Reject Windows junctions as well as regular symbolic links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


@contextmanager
def locked(directory: Path) -> Iterator[None]:
    if is_link(directory):
        raise ValueError("The toolkit directory must not be a link")
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / ".procedural.lock"
    if is_link(path) or (path.exists() and not path.is_file()):
        raise ValueError("Invalid skill lock")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as lock:
        if os.fstat(lock.fileno()).st_nlink != 1:
            raise ValueError("Invalid skill lock")
        if os.name == "nt":
            import msvcrt

            # Windows can lock a byte beyond EOF. Closing releases the lock.
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield
