from __future__ import annotations

import json
from pathlib import Path

from agent_router.plugins.base import ExecResult, RunContext, RunStatus, Task, UsageWindow
from agent_router.plugins.providers.claude_code import ClaudeCodeAdapter
from agent_router.plugins.providers.codex import CodexAdapter
from agent_router.plugins.providers.ollama import OllamaAdapter
from tests.conftest import FakeExecutor, claude_rate_limited, claude_stream


def ctx(
    model: str = "sonnet",
    effort: str | None = None,
    resume: str | None = None,
    progress: list[str] | None = None,
) -> RunContext:
    return RunContext(
        "PROMPT",
        model,
        effort,
        ["--perm"],
        60,
        resume,
        progress.append if progress is not None else None,
    )


def answer(result: ExecResult):  # type: ignore[no-untyped-def]
    return lambda argv, cwd, stdin: result


# --- Claude Code ---------------------------------------------------------------------------


def test_claude_argv_prompt_on_stdin_and_parsed_reply(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(0, claude_stream("hi", short=0.18), ""))})
    result = ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx())
    argv, cwd, stdin = ex.calls[0]
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "sonnet",
        "--perm",
    ]
    assert cwd == tmp_path and stdin == "PROMPT"
    assert result.status is RunStatus.OK and result.output == "hi"
    assert result.session_id == "sess-claude"
    assert result.usage["short"] == UsageWindow(18.0, 4102444800)


def test_claude_resume_and_omitted_model(tmp_path: Path) -> None:
    ex = FakeExecutor()
    ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx(model="", resume="abc"))
    argv = ex.calls[0][0]
    assert argv[argv.index("--resume") + 1] == "abc" and "--model" not in argv


def test_claude_progress_lines(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(0, claude_stream(tool="index.html"), ""))})
    seen: list[str] = []
    ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx(progress=seen))
    assert seen == ["Write index.html"]


def test_claude_rate_limit_detected(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": claude_rate_limited})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED


def test_claude_rate_limit_in_stderr(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(1, "", "API Error: 429 Too Many Requests"))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED


def test_claude_other_error(tmp_path: Path) -> None:
    ex = FakeExecutor({"claude": answer(ExecResult(1, "", "something broke"))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.ERROR
    body = claude_stream("tool failed", is_error=True)
    ex = FakeExecutor({"claude": answer(ExecResult(0, body, ""))})
    assert ClaudeCodeAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.ERROR


# --- Codex ---------------------------------------------------------------------------------


def test_codex_argv(tmp_path: Path) -> None:
    ex = FakeExecutor()
    CodexAdapter(ex).run(Task("t", tmp_path), ctx(model="m-top", effort="high"))
    argv, cwd, stdin = ex.calls[0]
    assert argv == [
        "codex",
        "exec",
        "--json",
        "--skip-git-repo-check",
        "-m",
        "m-top",
        "-c",
        'model_reasoning_effort="high"',
        "--perm",
        "-",
    ]
    assert cwd == tmp_path and stdin == "PROMPT"


def test_codex_resume_argv(tmp_path: Path) -> None:
    ex = FakeExecutor()
    CodexAdapter(ex).run(Task("t", tmp_path), ctx(model="m", resume="thread-1"))
    assert ex.calls[0][0][:4] == ["codex", "exec", "resume", "thread-1"]


def test_codex_reply_thread_and_progress(tmp_path: Path) -> None:
    out = "\n".join(
        json.dumps(e)
        for e in [
            {"type": "thread.started", "thread_id": "thread-9"},
            {
                "type": "item.completed",
                "item": {"type": "command_execution", "command": "npm install"},
            },
            {
                "type": "item.completed",
                "item": {"type": "file_change", "changes": [{"path": "index.html"}]},
            },
            {"type": "item.completed", "item": {"type": "agent_message", "text": "All done"}},
        ]
    )
    ex = FakeExecutor({"codex": answer(ExecResult(0, out, ""))})
    seen: list[str] = []
    result = CodexAdapter(ex).run(Task("t", tmp_path), ctx(progress=seen))
    assert result.status is RunStatus.OK and result.output == "All done"
    assert result.session_id == "thread-9"
    assert seen == ["$ npm install", "edit index.html"]


def test_codex_rate_limit_events(tmp_path: Path) -> None:
    limited = json.dumps({"payload": {"rate_limits": {"rate_limit_reached_type": "primary"}}})
    ex = FakeExecutor({"codex": answer(ExecResult(1, limited, ""))})
    assert CodexAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED
    ex = FakeExecutor({"codex": answer(ExecResult(1, "", "You've hit your usage limit."))})
    assert CodexAdapter(ex).run(Task("t", tmp_path), ctx()).status is RunStatus.RATE_LIMITED


# --- Ollama --------------------------------------------------------------------------------


def test_ollama_chat(tmp_path: Path) -> None:
    ex = FakeExecutor({"ollama": answer(ExecResult(0, " hello \n", ""))})
    result = OllamaAdapter(ex, "llama3.1").run(Task("t", tmp_path), ctx(model=""))
    assert ex.calls[0][0] == ["ollama", "run", "llama3.1"]
    assert result.status is RunStatus.OK and result.output == "hello"
    ex = FakeExecutor({"ollama": answer(ExecResult(1, "", "model not found"))})
    assert OllamaAdapter(ex, "x").run(Task("t", tmp_path), ctx()).status is RunStatus.ERROR
