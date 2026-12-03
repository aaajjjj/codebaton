from __future__ import annotations

import json
from pathlib import Path

from agent_router.plugins.base import ExecResult, RunContext, RunStatus, Task
from agent_router.plugins.providers.claude_code import ClaudeCodeAdapter
from agent_router.plugins.providers.codex import CodexAdapter
from tests.conftest import FakeExecutor, claude_rate_limited


def ctx(model: str = "sonnet", effort: str | None = None) -> RunContext:
    return RunContext("PROMPT", model, effort, ["--perm"], 60)


def answer(result: ExecResult):  # type: ignore[no-untyped-def]
    return lambda argv, cwd, stdin: result


def test_claude_argv_and_prompt_on_stdin(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(0, json.dumps({"result": "ok"}), ""))})
    result = ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx())
    argv, cwd, stdin = ex.calls[0]
    assert argv == ["claude", "-p", "--output-format", "json", "--model", "sonnet", "--perm"]
    assert cwd == tmp_path and stdin == "PROMPT"
    assert result.status is RunStatus.OK and result.output == "ok"


def test_claude_omits_model_when_unmapped(tmp_path: Path) -> None:
    ex = FakeExecutor()
    ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx(model=""))
    assert "--model" not in ex.calls[0][0]


def test_claude_rate_limit_detected(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": claude_rate_limited})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED


def test_claude_rate_limit_in_stderr(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(1, "", "API Error: 429 Too Many Requests"))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED


def test_claude_other_error(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(1, "", "something broke"))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.ERROR
    body = json.dumps({"is_error": True, "result": "tool failed"})
    ex = FakeExecutor({"claude": answer(ExecResult(0, body, ""))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.ERROR


def test_codex_argv(tmp_path: Path) -> None:
    ex = FakeExecutor()
    CodexAdapter(ex).run(Task("t", tmp_path), ctx(model="m-top", effort="high"))
    argv, _, stdin = ex.calls[0]
    assert argv == [
        "codex",
        "exec",
        "--json",
        "-C",
        str(tmp_path),
        "-m",
        "m-top",
        "-c",
        'model_reasoning_effort="high"',
        "--perm",
        "-",
    ]
    assert stdin == "PROMPT"


def test_codex_last_message_and_rate_limit_events(tmp_path: Path) -> None:
    ok = "\n".join(
        json.dumps(e)
        for e in [
            {"type": "item.completed", "item": {"type": "agent_message", "text": "All done"}},
        ]
    )
    ex = FakeExecutor({"codex": answer(ExecResult(0, ok, ""))})
    result = CodexAdapter(ex).run(Task("t", tmp_path), ctx())
    assert result.status is RunStatus.OK and result.output == "All done"

    limited = json.dumps({"payload": {"rate_limits": {"rate_limit_reached_type": "primary"}}})
    ex = FakeExecutor({"codex": answer(ExecResult(1, limited, ""))})
    assert CodexAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED

    ex = FakeExecutor({"codex": answer(ExecResult(1, "", "You've hit your usage limit."))})
    assert CodexAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED
