"""Scaffold creation for ai-wiki-toolkit."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil

from ai_wiki_toolkit.content import (
    managed_home_toolkit_files,
    managed_repo_toolkit_files,
    repo_starter_files,
    repo_skill_starter_files,
    system_starter_files,
)
from ai_wiki_toolkit.footnote_config import mode, mode_path
from ai_wiki_toolkit.gitignore import remove_gitignore_block_file, upsert_gitignore_block_file
from ai_wiki_toolkit.local_identity import remove_local_identity_file, upsert_local_identity_file
from ai_wiki_toolkit.opencode import remove_opencode_config
from ai_wiki_toolkit.paths import (
    HANDLE_OVERRIDE_ENV,
    ToolkitPaths,
    build_paths,
    existing_prompt_targets,
    repo_local_env_path,
    resolve_user_handle,
)
from ai_wiki_toolkit.prompt import remove_managed_block_file, upsert_managed_block_file
from ai_wiki_toolkit.reuse_events import RepoWikiNotInitializedError
from ai_wiki_toolkit.wiki_schema import (
    render_document_stats,
    render_repo_catalog,
    render_task_stats,
)
from ai_wiki_toolkit.work_ledger import (
    refresh_work_views,
    render_work_report,
    render_work_state_json,
)


@dataclass
class InitResult:
    paths: ToolkitPaths
    resolved_handle: str
    created_dirs: list[Path] = field(default_factory=list)
    created_files: list[Path] = field(default_factory=list)
    updated_ignore_files: list[Path] = field(default_factory=list)
    updated_prompt_files: list[Path] = field(default_factory=list)
    updated_managed_files: list[Path] = field(default_factory=list)
    updated_skill_files: list[Path] = field(default_factory=list)


@dataclass
class UninstallResult:
    paths: ToolkitPaths
    removed_dirs: list[Path] = field(default_factory=list)
    removed_files: list[Path] = field(default_factory=list)
    updated_ignore_files: list[Path] = field(default_factory=list)
    deleted_ignore_files: list[Path] = field(default_factory=list)
    updated_prompt_files: list[Path] = field(default_factory=list)
    deleted_prompt_files: list[Path] = field(default_factory=list)
    removed_opencode_key: bool = False


@dataclass
class RefreshMetricsResult:
    paths: ToolkitPaths
    refreshed_files: list[Path] = field(default_factory=list)


def _ensure_dir(path: Path, result: InitResult) -> None:
    if path.exists():
        return
    path.mkdir(parents=True, exist_ok=True)
    result.created_dirs.append(path)


def _write_if_missing(path: Path, content: str, result: InitResult) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    result.created_files.append(path)


def _write_skill(path: Path, content: str, result: InitResult) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        result.created_files.append(path)
        return

    current = path.read_text(encoding="utf-8")
    if current == content:
        return

    path.write_text(content, encoding="utf-8")
    result.updated_skill_files.append(path)


def _write_managed(path: Path, content: str, result: InitResult) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        result.created_files.append(path)
        return

    current = path.read_text(encoding="utf-8")
    if current == content:
        return

    path.write_text(content, encoding="utf-8")
    result.updated_managed_files.append(path)


def _write_refreshed_managed(path: Path, content: str, refreshed_files: list[Path]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(content, encoding="utf-8")
        refreshed_files.append(path)
        return

    current = path.read_text(encoding="utf-8")
    if current == content:
        return

    path.write_text(content, encoding="utf-8")
    refreshed_files.append(path)


def install_workspace(
    start: Path | None = None,
    handle: str | None = None,
    identity_source: str | None = None,
) -> InitResult:
    paths = build_paths(start)
    resolved_handle = resolve_user_handle(paths.repo_root, explicit_handle=handle)
    result = InitResult(paths=paths, resolved_handle=resolved_handle)

    # Detect legacy installs before creating the managed workflow marker.
    footnote_mode = mode(paths.repo_wiki_dir)

    local_identity_path = repo_local_env_path(paths.repo_root)
    local_identity_existed = local_identity_path.exists()
    local_identity_result = upsert_local_identity_file(
        repo_root=paths.repo_root,
        actor_handle=resolved_handle,
        explicit_handle=handle,
        env_handle=os.getenv(HANDLE_OVERRIDE_ENV),
        identity_source=identity_source,
    )
    if local_identity_result.updated and not local_identity_existed:
        result.created_files.append(local_identity_result.path)

    for directory in (
        paths.repo_wiki_dir,
        paths.repo_wiki_dir / "metrics",
        paths.repo_wiki_dir / "metrics" / "reuse-events",
        paths.repo_wiki_dir / "metrics" / "route-traces",
        paths.repo_wiki_dir / "metrics" / "source-incidents",
        paths.repo_wiki_dir / "metrics" / "task-checks",
        paths.repo_wiki_dir / "work",
        paths.repo_wiki_dir / "work" / "events",
        paths.repo_wiki_dir / "trails",
        paths.review_patterns_dir,
        paths.people_dir / resolved_handle / "drafts",
        paths.repo_toolkit_dir,
        paths.repo_toolkit_dir / "work",
        paths.system_dir,
        paths.system_dir / "playbooks",
        paths.system_dir / "templates",
        paths.home_toolkit_dir,
    ):
        _ensure_dir(directory, result)

    # A legacy checkout can already own this path, including a dangling link.
    skills_dir = paths.repo_wiki_dir / "skills"
    if not skills_dir.is_symlink():
        _ensure_dir(skills_dir, result)

    for relative_path, content in repo_starter_files(resolved_handle).items():
        _write_if_missing(paths.repo_wiki_dir / relative_path, content, result)

    for relative_path, content in system_starter_files().items():
        _write_if_missing(paths.system_dir / relative_path, content, result)

    _write_if_missing(mode_path(paths.repo_wiki_dir), footnote_mode + "\n", result)
    for relative_path, content in managed_repo_toolkit_files().items():
        _write_managed(paths.repo_toolkit_dir / relative_path, content, result)

    _write_managed(paths.repo_toolkit_dir / "catalog.json", render_repo_catalog(paths.repo_wiki_dir), result)
    _write_managed(
        paths.repo_toolkit_dir / "metrics" / "document-stats.json",
        render_document_stats(paths.repo_wiki_dir),
        result,
    )
    _write_managed(
        paths.repo_toolkit_dir / "metrics" / "task-stats.json",
        render_task_stats(paths.repo_wiki_dir),
        result,
    )
    _write_managed(
        paths.repo_toolkit_dir / "metrics" / "by-handle" / resolved_handle / "document-stats.json",
        render_document_stats(paths.repo_wiki_dir, handle=resolved_handle),
        result,
    )
    _write_managed(
        paths.repo_toolkit_dir / "metrics" / "by-handle" / resolved_handle / "task-stats.json",
        render_task_stats(paths.repo_wiki_dir, handle=resolved_handle),
        result,
    )
    _write_managed(
        paths.repo_toolkit_dir / "work" / "state.json",
        render_work_state_json(paths.repo_wiki_dir),
        result,
    )
    _write_managed(
        paths.repo_toolkit_dir / "work" / "report.md",
        render_work_report(paths.repo_wiki_dir),
        result,
    )
    refresh_work_views(paths.repo_wiki_dir)

    for relative_path, content in managed_home_toolkit_files().items():
        _write_managed(paths.home_toolkit_dir / relative_path, content, result)

    for relative_path, content in repo_skill_starter_files().items():
        _write_skill(paths.repo_root / relative_path, content, result)

    gitignore_path = paths.repo_root / ".gitignore"
    gitignore_existed = gitignore_path.exists()
    if upsert_gitignore_block_file(gitignore_path):
        if gitignore_existed:
            result.updated_ignore_files.append(gitignore_path)
        else:
            result.created_files.append(gitignore_path)

    prompt_targets = existing_prompt_targets(paths.repo_root)
    if not prompt_targets:
        prompt_targets = [paths.repo_root / "AGENTS.md"]

    for path in prompt_targets:
        if upsert_managed_block_file(path, resolved_handle):
            result.updated_prompt_files.append(path)

    return result


def init_workspace(
    start: Path | None = None,
    handle: str | None = None,
    identity_source: str | None = None,
) -> InitResult:
    return install_workspace(
        start=start,
        handle=handle,
        identity_source=identity_source,
    )


def refresh_managed_metrics(start: Path | None = None) -> RefreshMetricsResult:
    paths = build_paths(start)
    if not paths.repo_wiki_dir.exists():
        raise RepoWikiNotInitializedError(
            "Repo AI wiki is not initialized. Run `aiwiki-toolkit install` first."
        )

    result = RefreshMetricsResult(paths=paths)
    resolved_handle = resolve_user_handle(paths.repo_root)
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "catalog.json",
        render_repo_catalog(paths.repo_wiki_dir),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "metrics" / "document-stats.json",
        render_document_stats(paths.repo_wiki_dir),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "metrics" / "task-stats.json",
        render_task_stats(paths.repo_wiki_dir),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "metrics" / "by-handle" / resolved_handle / "document-stats.json",
        render_document_stats(paths.repo_wiki_dir, handle=resolved_handle),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "metrics" / "by-handle" / resolved_handle / "task-stats.json",
        render_task_stats(paths.repo_wiki_dir, handle=resolved_handle),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "work" / "state.json",
        render_work_state_json(paths.repo_wiki_dir),
        result.refreshed_files,
    )
    _write_refreshed_managed(
        paths.repo_toolkit_dir / "work" / "report.md",
        render_work_report(paths.repo_wiki_dir),
        result.refreshed_files,
    )
    refresh_work_views(paths.repo_wiki_dir)
    return result


def _remove_tree_if_exists(path: Path, result: UninstallResult) -> None:
    if not path.exists():
        return
    shutil.rmtree(path)
    result.removed_dirs.append(path)


def _remove_file_if_exists(path: Path, result: UninstallResult) -> None:
    if not path.exists():
        return
    path.unlink()
    result.removed_files.append(path)


def uninstall_workspace(
    start: Path | None = None, *, purge_user_docs: bool = False
) -> UninstallResult:
    paths = build_paths(start)
    result = UninstallResult(paths=paths)

    prompt_targets = existing_prompt_targets(paths.repo_root)
    for path in prompt_targets:
        updated, deleted = remove_managed_block_file(path)
        if not updated:
            continue
        if deleted:
            result.deleted_prompt_files.append(path)
        else:
            result.updated_prompt_files.append(path)

    gitignore_path = paths.repo_root / ".gitignore"
    updated_gitignore, deleted_gitignore = remove_gitignore_block_file(gitignore_path)
    if updated_gitignore:
        if deleted_gitignore:
            result.deleted_ignore_files.append(gitignore_path)
        else:
            result.updated_ignore_files.append(gitignore_path)

    updated_identity, deleted_identity = remove_local_identity_file(paths.repo_root)
    if updated_identity and deleted_identity:
        result.removed_files.append(repo_local_env_path(paths.repo_root))

    repo_opencode = paths.repo_root / "opencode.json"
    opencode_before_exists = repo_opencode.exists()
    opencode_before_text = (
        repo_opencode.read_text(encoding="utf-8") if opencode_before_exists else None
    )
    opencode_result = remove_opencode_config(repo_opencode)
    if opencode_before_exists:
        if not repo_opencode.exists() or repo_opencode.read_text(encoding="utf-8") != opencode_before_text:
            result.removed_opencode_key = True
            if opencode_result == {}:
                result.removed_files.append(repo_opencode)

    if purge_user_docs:
        _remove_tree_if_exists(paths.repo_wiki_dir, result)
        _remove_tree_if_exists(paths.home_toolkit_dir, result)
        return result

    _remove_tree_if_exists(paths.repo_toolkit_dir, result)
    _remove_tree_if_exists(paths.home_toolkit_dir, result)
    return result
