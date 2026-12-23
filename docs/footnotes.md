# Memory footnotes

An installed agent gets the protocol from `ai-wiki/_toolkit/system.md` and the
two end-of-task skills. To pick up this change, use the updated CLI to run
`aiwiki-toolkit install` in the project, then start a fresh agent session.
Check `aiwiki-toolkit footnote mode` from the same environment as the agent.
The command prints one of the four [display modes](../README.md#memory-footnotes).

Existing projects with a managed workflow and no prior selection keep the
detailed `debug` format. A new project defaults to `auto`, including a project
that already has its own notes but no managed workflow. `install`, `init`
and metrics refresh preserve a saved choice. No conversion of notes, skills
or reuse logs is necessary. Older CLI versions without the command can follow
the legacy section of the skill output contracts.

## Host integration

Ordinary users only need to choose a mode. Hosts that drive tools directly
can follow this example in a single shell. Substitute a real note path.

```sh
task=$(aiwiki-toolkit footnote start)
aiwiki-toolkit footnote read "$task" memory/deployment.md
aiwiki-toolkit footnote report "$task" --relevance relevant
```

In `auto`, this produces one line after the note was opened.

```text
AI Wiki · Read note `memory/deployment.md`
```

For skills, pass the token only to the command
handling the task. For example, with an existing skill named `rollback`:

```sh
task=$(aiwiki-toolkit footnote start)
AIWIKI_FOOTNOTE_TASK="$task" aiwiki-toolkit skills view rollback
aiwiki-toolkit footnote report "$task" --relevance relevant
```

Use a new token per task. If calls run in different shells, carry the token
between them explicitly. Never save it to an environment file. Operations in
other tasks and repositories stay separate. Existing skill commands keep
their JSON responses. A host using the Python tools can set the same variable
for a dedicated task process. Avoid sharing process-wide environment variables
between concurrent tasks.

For an existing Markdown workflow, run
`aiwiki-toolkit footnote watch "$task" memory/deployment.md` **before** editing
or creating the note. Continue using your usual editor and update the index
as needed. At report time the toolkit compares the target's content with its
original digest. This establishes a change during the interval. It cannot
identify the author if another process edited that same note. Use `watch`
only on the individual legacy note. Use the skill API for procedures.

Run the usual reuse and write-back checks before closing the task. With
`footnote report`, pass `--relevance relevant`, `optional` or `not_relevant`.
This classification comes from the host. The first report freezes the task,
including in `off`. Repeating the report can render the same evidence in a
different mode. Empty output means there is nothing to append. Hosts should
copy nonempty output only for ordinary prose and honor requests for a strict
output format.

## What the evidence means

- Each successful delivery counts as a read, including repeated reads.
  Lists, index scans, missing matches and internal version checks do not count.
  Only successful changes count as writes. Failed attempts, rolled-back skill
  updates and identical replacements leave no write receipt.
- A read alone cannot establish that a lesson helped. The legacy `AI Wiki Reuse` field indicates consultation.
- The report uses the task's tool receipts and watched changes. A self-reported
  `record-reuse` event alone does not trigger it. Keep recording those separate
  user assessments for the existing usefulness reports.
- The toolkit cannot observe arbitrary editor reads, shell commands such as
  `cat`, or changes to unwatched files. It does not intercept chat replies.
  Hosts must pass the token, call the reporter and forward its output.
- Display preferences and journals live in the ignored
  `ai-wiki/_toolkit/metrics/footnote-mode` and
  `ai-wiki/_toolkit/metrics/footnotes/` paths. Journals store operations,
  wiki-relative paths and optional content digests.
  They omit note bodies, prompts and conversations. Names can still be
  sensitive. Use `off` for private replies. It hides the footer while keeping
  local evidence. Journals remain local until removed or the toolkit is uninstalled.
