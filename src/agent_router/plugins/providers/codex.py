"""Codex CLI adapter: ``codex exec`` non-interactive mode.

Verified against codex-cli 0.173.0:
- ``codex exec [OPTIONS] -`` and ``codex exec resume <SESSION_ID> -`` (``-`` = prompt on
  stdin). ``resume`` does not accept ``-s``/``-C``, so permissions are passed as ``-c``
  config overrides (``sandbox_mode``, ``approval_policy``, ...) which both forms accept,
  and the working directory is set by running the process in the repo.
- ``--json`` prints JSONL events: ``{"type": "thread.started", "thread_id": ...}``,
  ``{"type": "item.completed", "item": {"type": "agent_message", "text": ...}}``,
  ``{"type": "turn.completed", "usage": {...tokens...}}``. Account usage percentages are
  not in this stream; they are read from Codex's session logs (``usage/codex_logs.py``).
- ``-m/--model`` and ``-c model_reasoning_effort="..."``.
"""

from __future__ import annotations

import json
from typing import Any

from agent_router.plugins.base import Executor, ProgressCallback, RunContext, RunResult, Task
from agent_router.plugins.providers._common import classify, tail


class CodexAdapter:
    name = "codex"
    binary = "codex"

    def __init__(self, executor: Executor) -> None:
        self.executor = executor

    def build_argv(self, task: Task, context: RunContext) -> list[str]:
        argv = [self.binary, "exec"]
        if context.resume_session:
            argv += ["resume", context.resume_session]
        argv += ["--json", "--skip-git-repo-check"]
        if context.model:
            argv += ["-m", context.model]
        if context.reasoning_effort:
            argv += ["-c", f'model_reasoning_effort="{context.reasoning_effort}"']
        return [*argv, *context.permission_args, "-"]

    def run(self, task: Task, context: RunContext) -> RunResult:
        argv = self.build_argv(task, context)
        state = _EventState(context.on_progress)
        result = self.executor.run(
            argv,
            task.repo,
            context.timeout_seconds,
            stdin=context.prompt,
            on_line=state.feed if context.on_progress else None,
        )
        if not context.on_progress:
            for line in result.stdout.splitlines():
                state.feed(line)
        status = classify(result, rate_limited_hint=state.limited)
        return RunResult(
            status,
            state.last_message or tail(result.stdout),
            tail(result.stderr),
            argv,
            state.thread_id,
        )


class _EventState:
    def __init__(self, on_progress: ProgressCallback | None) -> None:
        self.on_progress = on_progress
        self.last_message = ""
        self.thread_id: str | None = None
        self.limited = False

    def feed(self, line: str) -> None:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return
        if isinstance(event.get("thread_id"), str):
            self.thread_id = event["thread_id"]
        blob = json.dumps(event)
        if '"rate_limit_reached_type": "' in blob:  # non-null value means the limit hit
            self.limited = True
        msg: Any = event.get("item") or event.get("msg") or event.get("payload") or {}
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        text = msg.get("message") or msg.get("text") or msg.get("last_agent_message")
        if kind in {"agent_message", None} and isinstance(text, str) and text:
            self.last_message = text
        elif self.on_progress and event.get("type") == "item.completed":
            if kind == "command_execution" and msg.get("command"):
                self.on_progress(f"$ {str(msg['command'])[:100]}")
            elif kind == "file_change":
                changes = msg.get("changes") or []
                paths = [c.get("path") for c in changes if isinstance(c, dict)]
                self.on_progress("edit " + ", ".join(str(p) for p in paths if p)[:100])
            elif kind == "web_search":
                self.on_progress(f"search {str(msg.get('query', ''))[:100]}")
        if kind == "error" and "limit" in str(msg.get("message", "")).lower():
            self.limited = True
