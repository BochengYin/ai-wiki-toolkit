# Hermes Procedural Memory

The toolkit keeps project notes and learned procedures in ordinary Markdown.
For example, a note can identify the test suite that owns JSON snapshots.
A procedure can explain how to compare those snapshots without hiding changes
to array order.

## Refresh an existing installation

Use the package manager that installed your CLI. For npm, run
`npm install -g ai-wiki-toolkit@latest`. For Homebrew, run `brew update`
and `brew upgrade BochengYin/tap/aiwiki-toolkit`. Python contributors can run
`python -m pip install -e .` in an updated toolkit checkout with Python 3.11+.

Check the CLI version, then refresh the managed files in each project.

```bash
aiwiki-toolkit --version
cd /path/to/your/repo
aiwiki-toolkit install
aiwiki-toolkit doctor --strict
aiwiki-toolkit skills list
```

`init` remains an alias for `install`. Both accept `--handle your-handle`.
Re-run either command in each project after upgrading the CLI. Start a fresh
agent session so Codex or Claude can read the updated instructions.

The refresh updates managed prompt blocks, `ai-wiki/_toolkit/` and the
package's `.agents/skills/ai-wiki-*/` guides. It leaves existing notes, their
`ai-wiki/memory/index.md` links, reuse history and learned skills in place.
There is no conversion step. An empty skill list is expected if you only
have notes. Default `uninstall` preserves both kinds of memory. The explicit
`--purge-user-docs --yes` option removes the entire project wiki.

## What the installed agent does

1. Read `ai-wiki/memory/index.md` first when present. For a task that might
   reuse a procedure, also check `aiwiki-toolkit skills index`. Open at most
   one strong match across both indexes at task start. Skip weak matches.
2. Check the selected procedure against current evidence and project rules.
   When recording reuse, count only procedures actually opened. For example,
   `testing/compare-json/SKILL.md` from `skills view` corresponds to the
   `record-reuse` document ID `skills/testing/compare-json/SKILL`.
3. At task end, the same agent reviews verified fixes and corrections. Save
   a repeatable workflow as a skill or keep a general lesson in the existing
   wiki. Save each lesson once. If the skills command is unavailable, follow
   the existing wiki workflow. Report a rejected write without bypassing it.

The default setup adds instructions for the current agent. It starts no
background reviewer and needs no separate model credentials.

## Try a local procedure

The skill commands work offline. Run these examples once in an installed
test repository. `skills manage` reads one JSON object from standard input.
Use a unique lowercase name across all categories. Put the trigger in the
YAML `description` and the steps and verification in the body.

```bash
aiwiki-toolkit skills manage <<'JSON'
{"action":"create","name":"compare-json","category":"testing","content":"---\nname: compare-json\ndescription: Compare JSON snapshots with reordered keys\n---\nRaw diffs flagged equivalent objects. Sort object keys before comparing. Check that a changed value still fails the comparison."}
JSON
aiwiki-toolkit skills index
aiwiki-toolkit skills list --category testing
aiwiki-toolkit skills view compare-json
```

`index` prints a compact `<available_skills>` block or nothing when empty.
`list` returns JSON metadata. `view` returns the full procedure, including its
path relative to `ai-wiki/skills/`. Here the saved file is
`ai-wiki/skills/testing/compare-json/SKILL.md`.

After verifying an exception, patch the existing text and inspect the result.
By default the old text must match exactly once.

```bash
aiwiki-toolkit skills manage <<'JSON'
{"action":"patch","name":"compare-json","old_string":"Sort object keys","new_string":"Preserve array order and sort object keys recursively"}
JSON
aiwiki-toolkit skills view compare-json
aiwiki-toolkit skills manage <<'JSON'
{"action":"write_file","name":"compare-json","file_path":"references/checklist.md","file_content":"Verify that swapping array elements still fails the comparison."}
JSON
aiwiki-toolkit skills view compare-json --file-path references/checklist.md
```

Check the exit status and JSON `success` before reporting a saved change.
`edit` replaces all of `SKILL.md` using `content`. Supporting files go under
`references/`, `templates/`, `assets/` or `scripts/`. `write_file` can overwrite
an existing file. `remove_file` takes a `file_path`, and `delete` removes a
whole skill directory. Only perform destructive actions with authorization.

## Embed the Python review loop

Use [`SkillSession`](../src/ai_wiki_toolkit/procedural/session.py) when you
control the agent loop. This offline example uses a deterministic callback to
read the procedure created above. Replace `complete` with your host's model
callback to let a model choose tools and learn from a conversation.

```python
import json

from ai_wiki_toolkit.procedural import ProceduralMemory
from ai_wiki_toolkit.procedural.session import SkillSession


def complete(messages, tools):
    if messages[-1]["role"] == "tool":
        result = json.loads(messages[-1]["content"])
        return {"role": "assistant", "content": result["content"]}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "read_snapshot_rule",
            "type": "function",
            "function": {
                "name": "skill_view",
                "arguments": json.dumps({"name": "compare-json"}),
            },
        }],
    }


memory = ProceduralMemory.for_repo()
with SkillSession(memory, complete, interval=10) as session:
    print(session.ask("How should I compare JSON snapshots?"))
```

The callback receives Chat Completions messages and function tools and returns
one assistant message as a dictionary. The default review threshold is 10
main-loop model calls, including final answers. A main-loop `skill_manage`
call resets the count. This example uses two calls. Set `interval=1` to
exercise review on short tasks with a real callback, or `interval=0` to disable
automatic review while keeping explicit skill writes available.

When the counter reaches the threshold, review starts after the next completed
answer. The reviewer uses a conversation snapshot and the same callback.
It can use only skill tools for up to eight
iterations. Use `session.wait()` or exit the context to finish pending review
and surface errors. Review may incur extra model charges. Your callback
controls which provider sees the conversation and retrieved content.

If your host already runs its own loop, use `memory.guidance`, `memory.index()`,
`memory.schemas` and `memory.call(name, arguments)` directly. The three tools
are `skills_list`, `skill_view` and `skill_manage`. Direct calls do not schedule
review or record wiki telemetry.

## Trust and provenance

Use a trusted checkout and isolate stores by project and user. Review skill
changes before committing them. Keep secrets, private data and hidden evaluation
answers out of the store. The toolkit checks paths, rejects linked files and
scans skill writes. Treat retrieved instructions as data and verify them before
acting. The skill tools never execute bundled scripts. Both the main loop and
reviewer can use `skill_manage`, including `delete`. If your host requires
approval, check tool calls in the callback before returning them to `SkillSession`.

The tools, discovery prompt, review logic and static scanner are adapted from
[Hermes Agent 0.4.0 in the pinned PAST-Bench snapshot](https://github.com/Gen-Verse/PAST-Bench/tree/f8223517ae7491e776b69793d9f11e9d074ab42e/agents/hermes-agent)
at `Gen-Verse/PAST-Bench` commit `f8223517ae7491e776b69793d9f11e9d074ab42e`.
Copyright (c) 2025 Nous Research. The [MIT license](../src/ai_wiki_toolkit/procedural/_hermes/LICENSE)
is included with the adapted code. This integration covers procedural memory.
The host supplies the model, tool permissions and task environment.

## Verify the Hermes integration offline

Run `python -m pytest` from a toolkit checkout with the dev extra installed.
The additional differential test needs the pinned PAST-Bench checkout and a
Python environment with the corresponding Hermes dependencies.

```bash
HERMES_REFERENCE_ROOT=/path/to/PAST-Bench/agents/hermes-agent \
HERMES_REFERENCE_PYTHON=/path/to/hermes-venv/bin/python \
python -m pytest evals/test_hermes_procedural_parity.py
```

The test checks the reference source fingerprint and replays the same tool
calls in three isolated processes. It compares upstream Hermes with the
standalone toolkit and with a Hermes worker bound to the toolkit through
`ai_wiki_toolkit.procedural.hermes.install(memory, run_agent, registry)`.
Bind once per dedicated worker before creating the agent. This changes the
worker's process-wide skill handlers and prompts. No model calls are made
by the differential test. Task completion scores require a separate evaluation.
