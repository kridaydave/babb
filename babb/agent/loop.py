from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from babb.agent.providers import ModelProvider
from babb.agent.tools import TOOL_DEFINITIONS, WorkspaceSandbox
from babb.schema import AgentTrace, TaskSpec

SYSTEM_PROMPT = """You are being evaluated on a real-world software engineering and performance benchmark.
You are inside the task workspace directory with standard file and shell tools.
- Inspect the codebase, run tests and benchmarks, diagnose root causes, and implement a clean, verified solution.
- Do not add hacky lint suppressions, type escapes (like any or @ts-ignore), or hardcode answers to sample inputs.
- Your solution will be judged on hidden behavioral tests and hidden scale workloads outside this workspace.
- Call the finish tool once your changes are implemented and verified."""


def run_model_on_task(
    task: TaskSpec,
    workspace_dir: Path,
    provider: ModelProvider,
    max_turns: int = 40,
    timeout_seconds: int | None = None,
) -> AgentTrace:
    sandbox = WorkspaceSandbox(workspace_dir)
    prompt = task.prompt_path.read_text(encoding="utf-8")
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    trace = AgentTrace(model=provider.model, provider=provider.provider)
    t0 = time.monotonic()
    deadline = t0 + (timeout_seconds or task.timeout_seconds)

    for turn in range(1, max_turns + 1):
        if time.monotonic() > deadline:
            trace.stop_reason = "timeout"
            break
        trace.turns = turn
        resp = provider.chat(SYSTEM_PROMPT, messages, TOOL_DEFINITIONS)
        trace.prompt_tokens += resp.prompt_tokens
        trace.completion_tokens += resp.completion_tokens

        messages.append(
            {
                "role": "assistant",
                "text": resp.text,
                "tool_calls": [
                    {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                    for tc in resp.tool_calls
                ],
            }
        )

        if not resp.tool_calls:
            trace.stop_reason = resp.stop_reason or "no_tool_calls"
            break

        done = False
        for tc in resp.tool_calls:
            trace.tool_calls += 1
            out, is_done = sandbox.execute(tc.name, tc.arguments)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": out,
                }
            )
            if is_done:
                done = True
                trace.stop_reason = "finished"
                break
        if done:
            break
    else:
        trace.stop_reason = "max_turns"

    trace.elapsed_seconds = round(time.monotonic() - t0, 2)
    return trace
