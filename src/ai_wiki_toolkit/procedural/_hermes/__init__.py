# Adapted from Hermes Agent 0.4.0, Copyright (c) 2025 Nous Research.
# SPDX-License-Identifier: MIT. See LICENSE and docs/hermes-procedural.md.
from contextvars import ContextVar
from pathlib import Path

home: ContextVar[Path] = ContextVar("hermes_home")
disabled_skills = ContextVar("disabled_skills", default=frozenset())


def skills_dir() -> Path:
    return home.get() / "skills"
