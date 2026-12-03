"""Claude Code adapter: ``claude -p`` headless mode with streaming JSON output.

Flags verified against ``claude --help`` (Claude Code 2.1.334):
``-p/--print``, ``--output-format stream-json`` (requires ``--verbose`` with ``-p``),
``--model <alias|name>``, ``-r/--resume <session id>``,
``--permission-mode {acceptEdits,auto,bypassPermissions,manual,dontAsk,plan}``,
``--allowedTools``, ``--disallowedTools``. The prompt is sent on stdin.

Events used (one JSON object per line):
- ``{"type": "assistant", "message": {"content": [{"type": "text"|"tool_use", ...}]}}``
- ``{"type": "rate_limit_event", "rate_limit_info": {... "unifiedWindows": {...}}}``:
  real account usage, see ``core/usage_cache.py``.
- ``{"type": "result", "is_error": bool, "result": str, "session_id": str, ...}``
"""

from __future__ import annotations

import json
from typing import Any

from agent_router.core.usage_cache import claude_windows_from_event
from agent_router.plugins.base import (
    Executor,
    ProgressCallback,
    RunContext,
    RunResult,
    RunStatus,
    Task,
    UsageWindow,
)
from agent_router.plugins.providers._common import RATE_LIMIT_PATTERNS, classify, tail


class ClaudeCodeAdapter:
    name = "claude_code"
    binary = "claude"

    def __init__(self, executor: Executor) -> None:
        self.executor = executor

    def build_argv(self, context: RunContext) -> list[str]:
        argv = [self.binary, "-p", "--output-format", "stream-json", "--verbose"]
        if context.resume_session:
            argv += ["--resume", context.resume_session]
        if context.model:
            argv += ["--model", context.model]
        return [*argv, *context.permission_args]

    def run(self, task: Task, context: RunContext) -> RunResult:
        argv = self.build_argv(context)
        state = _StreamState(context.on_progress, str(task.repo))
        result = self.executor.run(
            argv,
            task.repo,
            context.timeout_seconds,
            stdin=context.prompt,
            on_line=state.feed if context.on_progress else None,
        )
        if not context.on_progress:  # not streamed: parse the captured output now
            for line in result.stdout.splitlines():
                state.feed(line)

        hint = state.rejected
        if state.final is not None:
            output = str(state.final.get("result", ""))
            if state.final.get("is_error") and RATE_LIMIT_PATTERNS.search(output):
                hint = True
            elif state.final.get("is_error") and result.returncode == 0 and not hint:
                return RunResult(
                    RunStatus.ERROR,
                    output,
                    "agent reported is_error",
                    argv,
                    state.session_id,
                    state.usage,
                )
        else:
            output = state.last_text or tail(result.stdout)
        status = classify(result, rate_limited_hint=hint)
        return RunResult(status, output, tail(result.stderr), argv, state.session_id, state.usage)


class _StreamState:
    def __init__(self, on_progress: ProgressCallback | None, repo: str = "") -> None:
        self.on_progress = on_progress
        self.repo = repo.rstrip("/") + "/" if repo else ""
        self.final: dict[str, Any] | None = None
        self.session_id: str | None = None
        self.usage: dict[str, UsageWindow] = {}
        self.last_text = ""
        self.rejected = False

    def _say(self, line: str) -> None:
        if self.on_progress:
            self.on_progress(line)

    def feed(self, line: str) -> None:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if isinstance(event.get("session_id"), str):
            self.session_id = event["session_id"]
        if kind == "rate_limit_event":
            info = event.get("rate_limit_info")
            self.usage = claude_windows_from_event(info) or self.usage
            if isinstance(info, dict) and info.get("status") == "rejected":
                self.rejected = True
        elif kind == "assistant":
            message = event.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text"):
                    self.last_text = str(block["text"])
                elif block.get("type") == "tool_use":
                    self._say(
                        _describe_tool(block).replace(self.repo, "")
                        if self.repo
                        else _describe_tool(block)
                    )
        elif kind == "result":
            self.final = event


def _describe_tool(block: dict[str, Any]) -> str:
    name = str(block.get("name", "tool"))
    args = block.get("input") if isinstance(block.get("input"), dict) else {}
    assert isinstance(args, dict)  # noqa: S101 - narrowed above
    target = args.get("file_path") or args.get("command") or args.get("pattern") or args.get("url")
    return f"{name} {str(target)[:100]}" if target else name
