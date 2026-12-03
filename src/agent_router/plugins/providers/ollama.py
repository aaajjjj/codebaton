"""Ollama chat adapter: ``ollama run <model>`` with the prompt on stdin.

Chat only: a bare Ollama model has no file, shell or web tools (it would need a harness
such as OpenCode, out of scope for v0). The chat engine uses it as the last fallback so
work can continue as conversation when every coding agent is over its threshold. Ollama
has no session ids, so the chat engine includes recent conversation in the prompt.
"""

from __future__ import annotations

from agent_router.plugins.base import Executor, RunContext, RunResult, RunStatus, Task
from agent_router.plugins.providers._common import tail


class OllamaAdapter:
    name = "ollama"
    binary = "ollama"

    def __init__(self, executor: Executor, model: str) -> None:
        self.executor = executor
        self.model = model

    def run(self, task: Task, context: RunContext) -> RunResult:
        argv = [self.binary, "run", context.model or self.model]
        result = self.executor.run(argv, task.repo, context.timeout_seconds, stdin=context.prompt)
        if result.returncode != 0:
            return RunResult(RunStatus.ERROR, result.stdout, tail(result.stderr), argv)
        return RunResult(RunStatus.OK, result.stdout.strip(), "", argv)
