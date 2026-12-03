"""Codex CLI adapter: ``codex exec`` non-interactive mode.

Flags verified against ``codex exec --help`` (codex-cli 0.173.0):
``--json`` (JSONL events), ``-C/--cd <DIR>``, ``-m/--model``, ``-s/--sandbox
{read-only,workspace-write,danger-full-access}``, ``-c key=value`` (TOML config override,
used for ``model_reasoning_effort`` and ``approval_policy``). ``codex exec`` has no
``--ask-for-approval`` flag, so approval policy goes through ``-c``. A prompt of ``-``
reads instructions from stdin.
"""

from __future__ import annotations

import json

from agent_router.plugins.base import Executor, RunContext, RunResult, Task
from agent_router.plugins.providers._common import classify, tail


class CodexAdapter:
    name = "codex"
    binary = "codex"

    def __init__(self, executor: Executor) -> None:
        self.executor = executor

    def build_argv(self, task: Task, context: RunContext) -> list[str]:
        argv = [self.binary, "exec", "--json", "-C", str(task.repo)]
        if context.model:
            argv += ["-m", context.model]
        if context.reasoning_effort:
            argv += ["-c", f'model_reasoning_effort="{context.reasoning_effort}"']
        argv += [*context.permission_args, "-"]
        return argv

    def run(self, task: Task, context: RunContext) -> RunResult:
        argv = self.build_argv(task, context)
        result = self.executor.run(argv, task.repo, context.timeout_seconds, stdin=context.prompt)
        last_message, hint = _scan_events(result.stdout)
        status = classify(result, rate_limited_hint=hint)
        return RunResult(status, last_message or tail(result.stdout), tail(result.stderr), argv)


def _scan_events(stdout: str) -> tuple[str, bool]:
    """Return (last agent message, rate-limit seen) from ``--json`` JSONL output."""
    last = ""
    limited = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        blob = json.dumps(event)
        if '"rate_limit_reached_type": "' in blob:  # non-null value means the limit hit
            limited = True
        msg = event.get("msg") or event.get("item") or event.get("payload") or {}
        if isinstance(msg, dict):
            text = msg.get("message") or msg.get("text") or msg.get("last_agent_message")
            if isinstance(text, str) and text:
                last = text
            if msg.get("type") == "error" and "limit" in str(msg.get("message", "")).lower():
                limited = True
    return last, limited
