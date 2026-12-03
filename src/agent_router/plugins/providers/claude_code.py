"""Claude Code adapter: ``claude -p`` headless mode.

Flags verified against ``claude --help`` (Claude Code 2.1.334):
``-p/--print``, ``--output-format json``, ``--model <alias|name>``,
``--permission-mode {acceptEdits,auto,bypassPermissions,manual,dontAsk,plan}``,
``--allowedTools``, ``--disallowedTools``. The prompt is sent on stdin.
"""

from __future__ import annotations

import json

from agent_router.plugins.base import Executor, RunContext, RunResult, RunStatus, Task
from agent_router.plugins.providers._common import RATE_LIMIT_PATTERNS, classify, tail


class ClaudeCodeAdapter:
    name = "claude_code"
    binary = "claude"

    def __init__(self, executor: Executor) -> None:
        self.executor = executor

    def build_argv(self, context: RunContext) -> list[str]:
        argv = [self.binary, "-p", "--output-format", "json"]
        if context.model:
            argv += ["--model", context.model]
        return [*argv, *context.permission_args]

    def run(self, task: Task, context: RunContext) -> RunResult:
        argv = self.build_argv(context)
        result = self.executor.run(argv, task.repo, context.timeout_seconds, stdin=context.prompt)
        output = result.stdout
        hint = False
        # --output-format json returns one object: {"is_error": bool, "result": str, ...}
        try:
            payload = json.loads(result.stdout)
            if isinstance(payload, dict):
                output = str(payload.get("result", ""))
                if payload.get("is_error") and RATE_LIMIT_PATTERNS.search(output):
                    hint = True
                elif payload.get("is_error") and result.returncode == 0:
                    return RunResult(RunStatus.ERROR, output, "agent reported is_error", argv)
        except json.JSONDecodeError:
            pass
        status = classify(result, rate_limited_hint=hint)
        return RunResult(status, output, tail(result.stderr), argv)
