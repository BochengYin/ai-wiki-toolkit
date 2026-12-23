from __future__ import annotations

from pathlib import Path

import pytest

from ai_wiki_toolkit.footnote_config import MODES, mode, set_mode
from ai_wiki_toolkit.scaffold import install_workspace, refresh_managed_metrics, uninstall_workspace

_SETTING = "_toolkit/metrics/footnote-mode"


def test_install_on_top_of_user_wiki_is_new_not_legacy(repo_env: dict[str, Path]) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    note = wiki / "memory" / "release.md"
    note.parent.mkdir(parents=True)
    note.write_bytes(b"keep original\r\n")
    result = install_workspace(handle="tester")
    assert mode(wiki) == "auto"
    assert wiki / _SETTING in result.created_files
    assert mode(install_workspace(handle="tester").paths.repo_wiki_dir) == "auto"
    assert note.read_bytes() == b"keep original\r\n"


def test_legacy_install_keeps_verbose_mode_without_rewriting_history(repo_env: dict[str, Path]) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    old = wiki / "_toolkit" / "system.md"
    old.parent.mkdir(parents=True)
    old.write_text("Legacy managed workflow\n", encoding="utf-8")
    old_memory = wiki / "memory" / "index.md"
    old_memory.parent.mkdir()
    old_memory.write_bytes(b"historical entries\r\n")
    assert mode(wiki) == "debug"
    assert not (wiki / _SETTING).exists()
    install_workspace(handle="tester")
    assert mode(wiki) == "debug"
    assert (wiki / _SETTING).read_text(encoding="utf-8").strip() == "debug"
    assert old_memory.read_bytes() == b"historical entries\r\n"
    set_mode(wiki, "auto")
    install_workspace(handle="tester")
    assert mode(wiki) == "auto"


@pytest.mark.parametrize("value", MODES)
def test_explicit_mode_survives_refresh(repo_env: dict[str, Path], value: str) -> None:
    wiki = install_workspace(handle="tester").paths.repo_wiki_dir
    set_mode(wiki, value)
    refresh_managed_metrics()
    assert mode(wiki) == value
    result = install_workspace(handle="tester")
    assert not result.created_files
    assert mode(wiki) == value
    uninstall_workspace()
    assert not (wiki / _SETTING).exists()


def test_bad_mode_does_not_reset_the_setting(repo_env: dict[str, Path]) -> None:
    wiki = install_workspace(handle="tester").paths.repo_wiki_dir
    with pytest.raises(ValueError, match="footnote mode"):
        set_mode(wiki, "unknown")
    assert mode(wiki) == "auto"
    (wiki / _SETTING).write_bytes(b"corrupt\n")
    with pytest.raises(ValueError, match="footnote mode"):
        install_workspace(handle="tester")
    assert (wiki / _SETTING).read_bytes() == b"corrupt\n"


@pytest.mark.parametrize("link", [".", "_toolkit", "_toolkit/metrics", _SETTING])
def test_mode_rejects_linked_storage(repo_env: dict[str, Path], link: str) -> None:
    wiki = repo_env["repo"] / "ai-wiki"
    path = wiki / link
    path.parent.mkdir(parents=True, exist_ok=True)
    target = repo_env["repo"] / "outside"
    if link == _SETTING:
        target.write_bytes(b"auto\n")
    else:
        target.mkdir()
    try:
        path.symlink_to(target, target_is_directory=link != _SETTING)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links unavailable")
    with pytest.raises(ValueError, match="link"):
        mode(wiki)
    with pytest.raises(ValueError, match="link"):
        set_mode(wiki, "debug")
    with pytest.raises(ValueError, match="link"):
        install_workspace(handle="tester")
    if target.is_dir():
        assert not list(target.iterdir())
    else:
        assert target.read_bytes() == b"auto\n"


def test_fresh_clone_with_new_shared_workflow_defaults_to_auto(repo_env: dict[str, Path]) -> None:
    wiki = install_workspace(handle="tester").paths.repo_wiki_dir
    (wiki / _SETTING).unlink()
    install_workspace(handle="new-checkout")
    assert mode(wiki) == "auto"
