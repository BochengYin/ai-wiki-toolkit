"""Standalone skill learning loop for hosts that do not import Hermes.

Review conditions, turn accounting, and eight-iteration fork adapted from
Hermes Agent 0.4.0 run_agent.py, Copyright (c) 2025 Nous Research, MIT.
See _hermes/LICENSE.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy

from . import ProceduralMemory

Completion = Callable[[list[dict], list[dict]], dict]


class SkillSession:
    """One conversation, one bank. Call close() or use a with block to flush review.

    complete(messages, tools) returns an assistant message in Chat Completions
    format. Main and review turns use the same callback. The reviewer only has
    skill tools. It cannot repeat a host operation or trigger further reviews.
    """

    def __init__(
        self,
        memory: ProceduralMemory,
        complete: Completion,
        *,
        interval: int = 10,
        system: str = "",
        tools: tuple[dict, ...] = (),
        dispatch: Callable[[str, dict], dict] | None = None,
        toolsets: tuple[str, ...] = (),
    ):
        if interval < 0:
            raise ValueError("Review interval must be nonnegative")
        self.memory = memory
        self._complete = complete
        self._interval = interval
        self._counter = 0
        self._skill_names = {s["name"] for s in memory.schemas}
        self._extra = {s["name"] for s in tools}
        if self._extra & self._skill_names or len(tools) != len(self._extra):
            raise ValueError("Duplicate tool name")
        if tools and dispatch is None:
            raise ValueError("Host tools require a dispatcher")
        self._dispatch = dispatch
        self._tools = deepcopy(tools)
        self._system = system
        self._toolsets = {"skills", *toolsets}
        self._review: Future | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="skill-review")
        self._history: list[dict] = []
        self._closed = False

    def _prompt(self, review: bool) -> dict:
        names = self._skill_names if review else self._skill_names | self._extra
        index = self.memory.index(names, {"skills"} if review else self._toolsets)
        storage = "Use the skill tools for all skill access. They use this project's configured store."
        parts = [self._system, storage, self.memory.guidance, index]
        return {"role": "system", "content": "\n\n".join(s for s in parts if s)}

    def _invoke(self, fn: dict, review: bool) -> dict:
        name = fn["name"]
        if name == "skill_manage" and not review:
            self._counter = 0
        try:
            args = json.loads(fn["arguments"])
        except (TypeError, ValueError):
            return {"success": False, "error": "Expected a JSON object"}
        if not isinstance(args, dict):
            return {"success": False, "error": "Expected a JSON object"}
        if name in self._skill_names:
            return self.memory.call(name, args)
        if not review and self._dispatch is not None and name in self._extra:
            return self._dispatch(name, args)
        return {"success": False, "error": "Tool not available"}

    def _loop(self, history: list[dict], limit: int, *, review: bool) -> str:
        schemas = self.memory.schemas
        if not review:
            schemas.extend(self._tools)
        tools = [{"type": "function", "function": s} for s in schemas]
        for _ in range(limit):
            if not review and self._interval:
                self._counter += 1
            reply = self._complete(deepcopy(history), deepcopy(tools))
            if reply.get("role") != "assistant":
                raise ValueError("Completion must return an assistant message")
            history.append(reply)
            if not reply.get("tool_calls"):
                if not reply.get("content"):
                    raise ValueError("Missing final answer")
                return reply["content"]
            for call in reply["tool_calls"]:
                result = self._invoke(call["function"], review)
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
        raise RuntimeError("Skill session exceeded the iteration budget")

    def _review_history(self, snapshot):
        history = [
            self._prompt(True),
            *snapshot,
            {"role": "user", "content": self.memory.review_prompt},
        ]
        return self._loop(history, 8, review=True)

    def ask(self, message: str, *, max_iterations: int = 30) -> str:
        if self._closed:
            raise RuntimeError("Session closed")
        self.wait()
        history = self._history.copy() or [self._prompt(False)]
        history.append({"role": "user", "content": message})
        answer = self._loop(history, max_iterations, review=False)
        self._history = history
        if self._interval and self._counter >= self._interval:
            self._counter = 0
            self._review = self._executor.submit(self._review_history, deepcopy(history[1:]))
        return answer

    def wait(self) -> str | None:
        """Make pending changes visible and surface any reviewer failures."""
        pending, self._review = self._review, None
        return pending.result() if pending else None

    def close(self) -> None:
        self._closed = True
        try:
            self.wait()
        finally:
            self._executor.shutdown(wait=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, tb):
        self.close()
