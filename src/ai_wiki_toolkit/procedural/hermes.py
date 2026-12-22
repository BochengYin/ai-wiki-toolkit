"""Bind a toolkit store to an isolated Hermes 0.4.0 worker before it creates an agent."""

from __future__ import annotations

import json
from collections import Counter
from threading import Lock

from . import ProceduralMemory


def install(memory: ProceduralMemory, run_agent, registry) -> Counter:
    """Install once per worker, including its native background review fork.

    Hermes owns the per-process registry, model, turn counters, and fork lifetime.
    Replace every skill handler and both prompt sources. Do not change other tools.
    """
    counts = Counter()
    lock = Lock()

    def handler(name):
        def dispatch(args, **kwargs):
            result = memory.call(name, args)
            with lock:
                counts[name] += 1
                if result.get("success") and name == "skill_manage":
                    counts["saved"] += 1
            return json.dumps(result, ensure_ascii=False)

        return dispatch

    def index(**kwargs):
        with lock:
            counts["index"] += 1
        return memory.index(**kwargs)

    for schema in memory.schemas:
        name = schema["name"]
        registry.register(
            name=name,
            toolset="skills",
            schema=schema,
            handler=handler(name),
            check_fn=lambda: True,
        )
    run_agent.SKILLS_GUIDANCE = memory.guidance
    run_agent.build_skills_system_prompt = index
    run_agent.AIAgent._SKILL_REVIEW_PROMPT = memory.review_prompt
    return counts
