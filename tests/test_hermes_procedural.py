"""Offline lifecycle, store isolation, and review tests for the port."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from ai_wiki_toolkit.procedural import ProceduralMemory
from ai_wiki_toolkit.procedural.session import SkillSession
from ai_wiki_toolkit.procedural._hermes import (
    skill_manager_tool,
)

DOC = "---\nname: group-releases\ndescription: Group deployments\n---\nGroup by release_hash."
CREATE = {"name": "group-releases", "content": DOC, "action": "create"}
VIEW = {"name": "group-releases"}


def _write(memory, **args):
    return memory.call("skill_manage", {**CREATE, **args})


def _answer(text):
    return {"role": "assistant", "content": text}


def _call(name, /, **args):
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "t",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def test_write_read_correct_and_reuse(tmp_path):
    first = ProceduralMemory(tmp_path)
    assert first.index() == ""
    assert _write(first)["success"]
    assert not _write(first)["success"]
    second = ProceduralMemory(tmp_path)
    assert "group-releases" in second.index()
    assert "release_hash" not in second.index()
    assert second.call("skill_view", VIEW)["content"] == DOC
    patch = dict(action="patch", old_string="release_hash", new_string="build_hash", **VIEW)
    assert second.call("skill_manage", patch)["success"]
    third = ProceduralMemory(tmp_path)
    assert third.call("skill_view", VIEW)["content"] == DOC.replace("release_hash", "build_hash")
    assert not third.call("skill_manage", patch)["success"]
    assert third.call("skill_manage", {"action": "delete", **VIEW})["success"]
    assert not first.index()


def test_rollback_and_disabled_skills(tmp_path, monkeypatch):
    mem = ProceduralMemory(tmp_path)
    assert _write(mem)["success"]
    hidden = ProceduralMemory(tmp_path, disabled={"group-releases"})
    assert not hidden.index()
    assert not hidden.call("skill_view", VIEW)["success"]
    monkeypatch.setattr(skill_manager_tool, "scan_skill", lambda *a, **k: 1 / 0)
    assert not _write(mem, action="edit", content=DOC + " Unverified.")["success"]
    assert mem.call("skill_view", VIEW)["content"] == DOC


@pytest.mark.parametrize("path", ["..", "/", "../escape", "a/../b", "/tmp/x", "a\\b", "C:temp", "con", "x./y"])
def test_paths_stay_in_store(tmp_path, path):
    mem = ProceduralMemory(tmp_path)
    assert not _write(mem, category=path)["success"]
    assert _write(mem)["success"]
    assert not mem.call("skill_view", {"name": path})["success"]
    assert not mem.call("skill_view", {**VIEW, "file_path": path})["success"]
    assert not _write(mem, action="write_file", file_path=path, file_content="x")["success"]
    assert not mem.call("terminal", {"command": "test"})["success"]


def test_links_and_category_ownership(tmp_path):
    mem = ProceduralMemory(tmp_path)
    assert _write(mem, category="ops")["success"]
    assert not _write(mem, name="ops")["success"]
    assert not _write(mem, category="ops/group-releases", name="nested")["success"]
    other = tmp_path / "other"
    other.mkdir()
    try:
        (tmp_path / "skills/ops/group-releases/references").symlink_to(
            other, target_is_directory=True
        )
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows user lacks the privilege to create symbolic links")
        raise
    assert not _write(mem, action="write_file", file_path="references/a", file_content="x")[
        "success"
    ]
    with pytest.raises(ValueError, match="Linked"):
        mem.index()
    assert not (other / "a").exists()


def test_discovered_paths_can_be_passed_back_to_view_on_all_platforms(tmp_path):
    memory = ProceduralMemory(tmp_path)
    assert _write(memory, category="ops")["path"] == "ops/group-releases"
    assert _write(memory, action="write_file", file_path="references/guide.md",
                  file_content="Check the manifest.")["success"]
    skill = memory.call("skill_view", VIEW)
    assert skill["path"] == "ops/group-releases/SKILL.md"
    path, = skill["linked_files"]["references"]
    assert path == "references/guide.md"
    result = memory.call("skill_view", {**VIEW, "file_path": path})
    assert result["content"] == "Check the manifest."


def test_multiple_stores_and_same_key_are_isolated(tmp_path):
    def operation(i):
        mem = ProceduralMemory(tmp_path / str(i % 2))
        created = _write(mem, content=DOC + str(i % 2))["success"]
        assert mem.call("skill_view", VIEW)["content"] == DOC + str(i % 2)
        return created

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(operation, range(12))) == 2


def test_background_fork_waits_on_close_and_does_not_pollute_user_history(tmp_path):
    memory = ProceduralMemory(tmp_path)
    started, finish = Event(), Event()
    calls = []

    def complete(messages, tools):
        calls.append(messages)
        if messages[-1]["content"] == memory.review_prompt:
            assert len(tools) == 3
            assert messages[-2]["content"] == "Done"
            started.set()
            assert finish.wait(5)
            return _call("skill_manage", **CREATE)
        if messages[-1]["role"] == "tool":
            assert json.loads(messages[-1]["content"])["success"]
            return _answer("saved")
        assert all(m.get("content") != memory.review_prompt for m in messages)
        return _answer("Done")

    with SkillSession(memory, complete) as session:
        for i in range(9):
            assert session.ask(str(i)) == "Done"
        assert not started.is_set()
        assert session.ask("tenth") == "Done"
        assert started.wait(5)
        finish.set()
        assert session.wait() == "saved"
        assert session.ask("eleventh") == "Done"
    assert len(calls) == 13
    assert ProceduralMemory(tmp_path).call("skill_view", VIEW)["content"] == DOC


def test_review_cannot_repeat_host_actions_and_does_not_recurse(tmp_path):
    memory = ProceduralMemory(tmp_path)
    actions = []

    def complete(messages, tools):
        if messages[-1]["content"] == memory.review_prompt:
            assert "deploy" not in {t["function"]["name"] for t in tools}
            return _call("deploy")
        if messages[-1]["role"] == "tool":
            if json.loads(messages[-1]["content"])["success"]:
                return _answer("Done")
            return _answer("Blocked")
        return _call("deploy")

    def dispatch(name, args):
        actions.append(name)
        return {"success": True}

    with SkillSession(
        memory, complete, interval=1, tools=({"name": "deploy"},), dispatch=dispatch
    ) as s:
        assert s.ask("deploy") == "Done"
        assert s.wait() == "Blocked"
        assert s.wait() is None
    assert actions == ["deploy"]


def test_manage_resets_review_counter_and_interruption_never_triggers_review(tmp_path):
    memory = ProceduralMemory(tmp_path)
    replies = iter([_call("skill_manage", **CREATE), _answer("done"), _call("skills_list")])
    with SkillSession(memory, lambda *_: next(replies), interval=2) as session:
        assert session.ask("record") == "done"
        assert session.wait() is None
        with pytest.raises(RuntimeError, match="iteration budget"):
            session.ask("interrupted", max_iterations=1)
        assert session.wait() is None


def test_explicit_review_budget(tmp_path):
    count = []

    def complete(messages, tools):
        count.append(messages[-1]["role"])
        return _answer("ok") if len(count) == 1 else _call("skills_list")

    with (
        pytest.raises(RuntimeError, match="iteration budget"),
        SkillSession(ProceduralMemory(tmp_path), complete, interval=1) as session,
    ):
        assert session.ask("test") == "ok"
    assert len(count) == 9


@pytest.mark.parametrize(
    "replacement",
    ["name: different", "name: []", "name: group-releases\nmetadata: invalid",
     "name: group-releases\nmetadata: {hermes: {requires_tools: true}}"],
)
def test_invalid_header_cannot_poison_the_discovery_index(tmp_path, replacement):
    memory = ProceduralMemory(tmp_path)
    invalid = DOC.replace("name: group-releases", replacement)
    assert not _write(memory, content=invalid)["success"]
    assert _write(memory)["success"]
    assert not _write(memory, action="edit", content=invalid)["success"]
    assert not _write(memory, action="patch", old_string="name: group-releases",
                      new_string=replacement)["success"]
    assert memory.call("skill_view", VIEW)["content"] == DOC
    assert "group-releases" in memory.index(compact_only=True)


def test_existing_non_skill_files_are_not_exposed_by_view(tmp_path):
    memory = ProceduralMemory(tmp_path)
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills/legacy.md").write_text("notes", encoding="utf-8")
    assert not memory.call("skill_view", {"name": "legacy"})["success"]
    assert not memory.index()
    assert _write(memory)["success"]
    assert _write(memory, action="write_file", file_path="references/note.md",
                  file_content="more")["success"]
    assert not memory.call("skill_view", {"name": "note"})["success"]
    assert memory.call("skill_view", {**VIEW, "file_path": "references/note.md"})["content"] == "more"


def test_corrected_procedure_passes_between_fresh_sessions(tmp_path):
    def request(messages, tools):
        assert "group-releases" in messages[0]["content"]
        assert "release_hash" not in messages[0]["content"]
        if messages[-1]["role"] == "user":
            return _call("skill_view", **VIEW)
        procedure = json.loads(messages[-1]["content"])["content"]
        return _answer(procedure.split("Group by ")[1].rstrip("."))

    def learn(messages, tools):
        if messages[-1]["role"] == "tool":
            assert json.loads(messages[-1]["content"])["success"]
            return _answer("saved")
        if messages[-1]["content"] == ProceduralMemory.review_prompt:
            if messages[-2]["content"] == "corrected":
                return _call("skill_manage", **VIEW, action="patch", old_string="release_hash",
                             new_string="build_hash")
            return _call("skill_manage", **CREATE)
        return _answer("corrected" if "build_hash" in messages[-1]["content"] else "learned")

    for field in ("release_hash", "build_hash"):
        with SkillSession(ProceduralMemory(tmp_path), learn, interval=1) as session:
            session.ask(f"Verification passed with {field}.")
        with SkillSession(ProceduralMemory(tmp_path), request, interval=0) as session:
            assert session.ask("Which key groups the new records?") == field
