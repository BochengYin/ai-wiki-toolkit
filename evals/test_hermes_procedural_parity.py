"""Compare local procedural memory against PAST's pinned Hermes 0.4.0 offline.

Set HERMES_REFERENCE_ROOT to the checkout's agents/hermes-agent directory.
Set HERMES_REFERENCE_PYTHON when its dependencies use a separate interpreter.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

# Gen-Verse/PAST-Bench f8223517ae7491e776b69793d9f11e9d074ab42e.
_FILES = (
    "agent/__init__.py",
    "agent/prompt_builder.py",
    "hermes_cli/__init__.py",
    "hermes_cli/colors.py",
    "hermes_cli/config.py",
    "hermes_cli/default_soul.py",
    "hermes_constants.py",
    "run_agent.py",
    "tools/registry.py",
    "tools/skill_manager_tool.py",
    "tools/skills_guard.py",
    "tools/skills_tool.py",
)
_PIN = "4481c014b3c6c895204a92b37b4f74253b11ba41a674f8618313cbca28829c8c"
_NAME = "release-check"
_NOTE = """---
name: release-check
description: Check which deployment to roll back.
metadata:
  hermes:
    requires_tools: [inspect]
    requires_toolsets: [deploy]
    fallback_for_tools: [automatic]
    fallback_for_toolsets: [managed]
---
Group by build ID.
"""


def _verify_reference(source):
    digest = hashlib.sha256()
    for name in _FILES:
        data = (source / name).read_bytes()
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    assert digest.hexdigest() == _PIN, "Unexpected Hermes reference source"


def _native(root, store=None):
    from agent.prompt_builder import SKILLS_GUIDANCE, build_skills_system_prompt
    from run_agent import AIAgent
    from tools.registry import registry

    from tools import skill_manager_tool, skills_tool

    assert skill_manager_tool._GUARD_AVAILABLE
    assert Path(skill_manager_tool.__file__).resolve() == root / "tools/skill_manager_tool.py"
    assert Path(skills_tool.__file__).resolve() == root / "tools/skills_tool.py"
    assert Path(os.environ["HERMES_HOME"]) / "skills" == skills_tool.SKILLS_DIR
    if store is not None:
        import run_agent

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from ai_wiki_toolkit.procedural import ProceduralMemory
        from ai_wiki_toolkit.procedural.hermes import install

        install(ProceduralMemory(store), run_agent, registry)
        build_skills_system_prompt = run_agent.build_skills_system_prompt
        SKILLS_GUIDANCE = run_agent.SKILLS_GUIDANCE

    names = {"skill_manage", "skills_list", "skill_view"}
    schemas = [s["function"] for s in registry.get_definitions(names)]
    review = AIAgent._SKILL_REVIEW_PROMPT

    def call(name, arguments):
        return json.loads(registry.dispatch(name, arguments))

    return call, build_skills_system_prompt, schemas, SKILLS_GUIDANCE, review


def _exercise(home, call, index, schemas, guidance, review):
    observations = {
        "schemas": sorted(schemas, key=lambda s: s["name"]),
        "guidance": guidance,
        "review_prompt": review,
        "empty_index": index(),
    }

    def step(label, tool, **kwargs):
        result = call(tool, kwargs)
        files = {
            p.relative_to(home).as_posix(): p.read_text(encoding="utf-8")
            for p in (home / "skills").rglob("*")
            if p.is_file()
        }
        observations[label] = {"result": result, "files": files}

    def manage(label, action, **kwargs):
        step(label, "skill_manage", name=_NAME, action=action, **kwargs)

    manage("create", "create", category="ops", content=_NOTE)
    manage("duplicate", "create", category="other", content=_NOTE)
    step("list", "skills_list")
    step("category", "skills_list", category="ops")
    step("read", "skill_view", name=_NAME)
    observations["unfiltered"] = index()
    for label, tools, toolsets in (
        ("available", {"inspect"}, {"deploy"}),
        ("missing_tool", set(), {"deploy"}),
        ("missing_toolset", {"inspect"}, set()),
        ("primary_tool", {"inspect", "automatic"}, {"deploy"}),
        ("primary_toolset", {"inspect"}, {"deploy", "managed"}),
    ):
        observations[label] = index(available_tools=tools, available_toolsets=toolsets)
    manage("edit", "edit", content=_NOTE.replace("build ID", "release hash"))
    manage("patch", "patch", old_string="release hash", new_string="release_hash")
    manage("miss", "patch", old_string="missing text", new_string="wrong replacement")
    ref = "references/checklist.md"
    manage("support", "write_file", file_path=ref, file_content="check A\ncheck B\n")
    step("linked", "skill_view", name=_NAME)
    replace = dict(file_path=ref, old_string="check", new_string="verify")
    manage("ambiguous", "patch", **replace)
    manage("replace_all", "patch", replace_all=True, **replace)
    step("support_read", "skill_view", name=_NAME, file_path=ref)
    manage("remove", "remove_file", file_path=ref)
    manage("delete", "delete")
    step("gone", "skill_view", name=_NAME)
    observations["final_index"] = index()
    return observations


def _offline(event, args):
    if event.startswith(("socket.", "subprocess.")) or event == "os.system":
        raise AssertionError(f"Unexpected external operation: {event}")
    if event == "open" and isinstance(args[0], str) and Path(args[0]).name == ".env":
        raise AssertionError("Unexpected credential file access")


def _worker():
    sys.addaudithook(_offline)
    home = Path(os.environ["HERMES_HOME"])
    root = Path(sys.argv[2])
    sys.path.insert(0, str(root))
    if sys.argv[1] == "reference":
        adapter = _native(root)
    elif sys.argv[1] == "bound":
        # A separate Hermes home makes accidental writes to its default bank visible.
        home = Path.cwd()
        adapter = _native(root, store=home)
    else:
        from ai_wiki_toolkit.procedural import ProceduralMemory

        memory = ProceduralMemory(home)
        adapter = memory.call, memory.index, memory.schemas, memory.guidance, memory.review_prompt
    print(json.dumps(_exercise(home, *adapter), ensure_ascii=False))


def _run(home, kind, root, python=sys.executable):
    home.mkdir()
    home = home.resolve()
    hermes_home = home / "native-state" if kind == "bound" else home
    process = subprocess.run(
        [python, "-I", "-B", str(Path(__file__).resolve()), kind, str(root)],
        cwd=home,
        env={"HOME": str(home), "HERMES_HOME": str(hermes_home), "TMPDIR": str(home)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout.replace(str(home), "<HOME>"))


def test_hermes_procedural_parity(tmp_path):
    import pytest

    ref = os.environ.get("HERMES_REFERENCE_ROOT")
    if not ref:
        pytest.skip("Set HERMES_REFERENCE_ROOT for the offline Hermes 0.4.0 differential test")
    source = Path(ref).resolve()
    _verify_reference(source)
    python = os.environ.get("HERMES_REFERENCE_PYTHON", sys.executable)
    expected = _run(tmp_path / "native", "reference", source, python)
    assert len(expected["schemas"]) == 3
    assert _NAME in expected["available"]
    for label in ("missing_tool", "missing_toolset", "primary_tool", "primary_toolset"):
        assert expected[label] == ""
    assert expected["support_read"]["result"]["content"] == "verify A\nverify B\n"
    assert "release_hash" in expected["linked"]["result"]["content"]
    assert expected["delete"]["files"] == {}
    for label, entry in expected.items():
        if isinstance(entry, dict):
            should_succeed = label not in {"duplicate", "ambiguous", "miss", "gone"}
            assert entry["result"]["success"] is should_succeed
    standalone = _run(tmp_path / "local", "local", Path(__file__).resolve().parents[1] / "src")
    bound = _run(tmp_path / "bound", "bound", source, python)
    for kind, actual in (("standalone", standalone), ("bound", bound)):
        assert actual.keys() == expected.keys()
        for label, value in expected.items():
            assert actual[label] == value, (kind, label)


if __name__ == "__main__":
    _worker()
