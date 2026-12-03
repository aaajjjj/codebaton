"""Chat engine: switching, handoff timing and pinning, with fake agents (no real calls)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_router.config import (
    ModelRoutingConfig,
    OllamaConfig,
    ProviderConfig,
    RouterConfig,
    default_model_routing,
)
from agent_router.core.audit import AuditLog
from agent_router.core.budget import BudgetManager
from agent_router.core.chat import WRAP_UP_PROMPT, ChatSession
from agent_router.core.handoff import HandoffStore
from agent_router.core.usage_cache import UsageCache
from agent_router.plugins.base import ExecResult
from agent_router.plugins.providers.claude_code import ClaudeCodeAdapter
from agent_router.plugins.providers.codex import CodexAdapter
from agent_router.plugins.providers.ollama import OllamaAdapter
from agent_router.plugins.usage.cached import CachedUsageReader
from tests.conftest import FakeExecutor, FixedReader, claude_rate_limited, claude_stream, codex_ok


class ClaudeUsage:
    """Fake Claude whose reported 5-hour usage can be changed between replies."""

    def __init__(self, percent: float = 10.0) -> None:
        self.percent = percent

    def __call__(self, argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
        return ExecResult(
            0, claude_stream(f"claude says hi ({self.percent:.0f}%)", short=self.percent / 100), ""
        )


def make_chat(
    repo: Path,
    handlers: dict[str, object],
    *,
    claude_cap: float = 50,
    codex_percent: float | None = 10.0,
    warn_margin: float = 5,
    with_ollama: bool = False,
    routing: ModelRoutingConfig | None = None,
) -> tuple[ChatSession, FakeExecutor, list[str]]:
    config = RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=claude_cap),
            ProviderConfig(name="codex", cap_percent=50),
        ],
        profile="overnight",
        warn_margin_percent=warn_margin,
        ollama=OllamaConfig(model="llama3.1") if with_ollama else None,
    )
    ex = FakeExecutor(handlers)  # type: ignore[arg-type]
    cache = UsageCache(repo / "usage_cache.json")
    budget = BudgetManager(
        config.providers,
        {
            "claude_code": CachedUsageReader("claude_code", cache),
            "codex": FixedReader(codex_percent),
        },
        repo / ".agent_router",
        usage_cache=cache,
    )
    HandoffStore(repo).init_files()
    (repo / ".gitignore").write_text(".agent_router/\nusage_cache.json\n", encoding="utf-8")
    notices: list[str] = []
    chat = ChatSession(
        repo,
        config,
        routing or default_model_routing(),
        budget,
        {"claude_code": ClaudeCodeAdapter(ex), "codex": CodexAdapter(ex)},
        AuditLog(repo / ".agent_router" / "audit.jsonl"),
        confirm=lambda q: True,
        fallback=OllamaAdapter(ex, "llama3.1") if with_ollama else None,
        fallback_model="llama3.1" if with_ollama else "",
        on_notice=notices.append,
    )
    return chat, ex, notices


def calls_to(ex: FakeExecutor, binary: str) -> list[tuple[list[str], str]]:
    return [(argv, stdin or "") for argv, _, stdin in ex.calls if argv[0] == binary]


def test_conversation_continues_in_the_same_session(git_repo: Path) -> None:
    chat, ex, _ = make_chat(git_repo, {"claude": ClaudeUsage(10)})
    first = chat.send("What does this project do?")
    second = chat.send("And what should I do next?")
    assert first.provider == second.provider == "claude_code"
    (argv1, prompt1), (argv2, prompt2) = calls_to(ex, "claude")
    assert "--resume" not in argv1 and "AGENTS.md" in prompt1  # new session gets context
    assert argv2[argv2.index("--resume") + 1] == "sess-claude"
    assert prompt2 == "And what should I do next?"  # continuing: just the message


def test_reported_usage_is_saved_and_shown(git_repo: Path) -> None:
    chat, _, _ = make_chat(git_repo, {"claude": ClaudeUsage(18)})
    chat.send("hi")
    assert "18.0% used / 50% threshold" in chat.status_text()


def test_near_threshold_asks_for_handoff_once(git_repo: Path) -> None:
    claude = ClaudeUsage(46)  # within 5 points of a 50% cap
    chat, ex, notices = make_chat(git_repo, {"claude": claude})
    chat.send("build a landing page")
    wrap_ups = [p for _, p in calls_to(ex, "claude") if p == WRAP_UP_PROMPT]
    assert len(wrap_ups) == 1 and any("asking it to update HANDOFF.md" in n for n in notices)
    chat.send("add a footer")
    assert len([p for _, p in calls_to(ex, "claude") if p == WRAP_UP_PROMPT]) == 1  # only once


def test_switches_to_codex_after_threshold_with_context(git_repo: Path) -> None:
    claude = ClaudeUsage(30)
    chat, ex, notices = make_chat(git_repo, {"claude": claude, "codex": codex_ok})
    chat.send("Create a website for my bakery")
    claude.percent = 55  # this reply pushed Claude over its 50% threshold
    chat.send("Add an about page")
    reply = chat.send("Now add a contact form")
    assert reply.provider == "codex"
    assert any("Switching claude_code -> codex" in n for n in notices)
    (_, codex_prompt), *_ = calls_to(ex, "codex")
    assert "Create a website for my bakery" in codex_prompt  # recent conversation carried over
    assert "HANDOFF" in codex_prompt and "Now add a contact form" in codex_prompt
    assert "switched claude_code -> codex" in (git_repo / "decisions.log").read_text("utf-8")


def test_hard_rate_limit_mid_reply_retries_same_message_on_codex(git_repo: Path) -> None:
    chat, ex, notices = make_chat(git_repo, {"claude": claude_rate_limited, "codex": codex_ok})
    reply = chat.send("Fix the navbar")
    assert reply.status == "ok" and reply.provider == "codex"
    assert any("hit its usage limit" in n for n in notices)
    assert "Fix the navbar" in calls_to(ex, "codex")[0][1]
    assert chat.budget.usage("claude_code").exhausted


def test_pin_agent_and_tier(git_repo: Path) -> None:
    routing = default_model_routing()
    routing.provider_tiers["codex"] = {
        "light": routing.provider_tiers["claude_code"]["haiku"].model_copy(
            update={"model": "gpt-6-luna", "reasoning_effort": "low"}
        ),
    }
    chat, ex, _ = make_chat(
        git_repo, {"claude": ClaudeUsage(10), "codex": codex_ok}, routing=routing
    )
    assert "pinned to codex" in (chat.command("/use codex") or "")
    assert "pinned to haiku" in (chat.command("/model haiku") or "")
    reply = chat.send("explain this repo")
    assert reply.provider == "codex"
    argv = calls_to(ex, "codex")[0][0]
    assert argv[argv.index("-m") + 1] == "gpt-6-luna"
    chat.command("/use auto")
    chat.command("/model auto")
    assert chat.send("thanks").provider == "claude_code"


def test_pinned_agent_over_threshold_is_used_with_a_warning(git_repo: Path) -> None:
    chat, _, notices = make_chat(
        git_repo, {"claude": ClaudeUsage(10), "codex": codex_ok}, codex_percent=80
    )
    chat.command("/use codex")
    assert chat.send("hi").provider == "codex"
    assert any("over its threshold" in n and "pinned" in n for n in notices)


def test_falls_back_to_ollama_when_everyone_is_over(git_repo: Path) -> None:
    ollama = lambda a, c, s: ExecResult(0, "local answer", "")  # noqa: E731
    chat, ex, notices = make_chat(
        git_repo, {"ollama": ollama}, claude_cap=0, codex_percent=90, with_ollama=True
    )
    reply = chat.send("what is a REST API?")
    assert reply.provider == "ollama" and reply.text == "local answer"
    assert any("Ollama" in n for n in notices)
    assert "what is a REST API?" in calls_to(ex, "ollama")[0][1]


def test_no_provider_without_fallback(git_repo: Path) -> None:
    chat, ex, _ = make_chat(git_repo, {}, claude_cap=0, codex_percent=90)
    reply = chat.send("hello")
    assert reply.status == "no_provider" and ex.calls == []


def test_error_does_not_fail_over(git_repo: Path) -> None:
    broken = lambda a, c, s: ExecResult(1, "", "boom")  # noqa: E731
    chat, ex, _ = make_chat(git_repo, {"claude": broken, "codex": codex_ok})
    reply = chat.send("hi")
    assert reply.status == "error" and calls_to(ex, "codex") == []


def test_commands(git_repo: Path) -> None:
    chat, _, _ = make_chat(git_repo, {"claude": ClaudeUsage(10)})
    assert "/use" in (chat.command("/help") or "")
    assert chat.command("just text") is None
    assert "Unknown agent" in (chat.command("/use gemini") or "")
    assert "Choose a tier" in (chat.command("/model gpt") or "")
    assert "No agent is active" in (chat.command("/handoff") or "")
    chat.send("hi")
    assert chat.sessions
    assert "Started fresh" in (chat.command("/new") or "")
    assert not chat.sessions and chat.current is None
    assert "Unknown command" in (chat.command("/dance") or "")


def test_checkpoint_after_reply_that_changed_files(git_repo: Path) -> None:
    def writes_file(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
        (cwd / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
        return ExecResult(0, claude_stream("made index.html"), "")

    chat, _, _ = make_chat(git_repo, {"claude": writes_file})
    chat.send("make a homepage")
    import subprocess

    log = subprocess.run(
        ["git", "log", "--format=%s"], cwd=git_repo, capture_output=True, text=True
    ).stdout
    assert "agent-router: claude_code" in log


@pytest.mark.parametrize("cmd", ["/model haiku", "/model sonnet", "/model opus"])
def test_model_pin_reaches_claude(git_repo: Path, cmd: str) -> None:
    chat, ex, _ = make_chat(git_repo, {"claude": ClaudeUsage(10)})
    chat.command(cmd)
    chat.send("hello")
    argv = calls_to(ex, "claude")[0][0]
    assert argv[argv.index("--model") + 1] == cmd.split()[1]
