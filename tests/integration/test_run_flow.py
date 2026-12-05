"""End-to-end routing with the real adapters, budget and handoff, but a fake executor.

Covers the v0 "Done when" checks. No real agent CLI is invoked.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_router.cli import app
from agent_router.config import ProviderConfig, RouterConfig, default_model_routing
from agent_router.core.audit import AuditLog
from agent_router.core.budget import BudgetManager
from agent_router.core.handoff import HandoffStore
from agent_router.core.router import Orchestrator
from agent_router.core.usage_cache import UsageCache
from agent_router.launcher import OllamaInfo
from agent_router.plugins.base import ExecResult, UsageWindow
from agent_router.plugins.providers.claude_code import ClaudeCodeAdapter
from agent_router.plugins.providers.codex import CodexAdapter
from tests.conftest import (
    FIXTURES,
    FakeExecutor,
    FixedReader,
    claude_ok,
    claude_rate_limited,
    codex_ok,
)


def build(
    repo: Path,
    executor: FakeExecutor,
    claude_cap: float = 70,
    gates: list[str] | None = None,
    profile: str = "overnight",
    confirm_answer: bool = True,
) -> tuple[Orchestrator, AuditLog]:
    config = RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=claude_cap),
            ProviderConfig(name="codex", cap_percent=50),
        ],
        profile=profile,  # type: ignore[arg-type]
        gates=gates or [],
    )
    budget = BudgetManager(
        config.providers,
        {"claude_code": FixedReader(10.0), "codex": FixedReader(20.0)},
        repo / ".agent_router",
    )
    audit = AuditLog(repo / ".agent_router" / "audit.jsonl")
    HandoffStore(repo).init_files()
    (repo / ".gitignore").write_text(".agent_router/\n", encoding="utf-8")
    orch = Orchestrator(
        repo=repo,
        config=config,
        routing=default_model_routing(),
        budget=budget,
        adapters={"claude_code": ClaudeCodeAdapter(executor), "codex": CodexAdapter(executor)},
        audit=audit,
        executor=executor,
        confirm=lambda q: confirm_answer,
    )
    return orch, audit


def git_log(repo: Path) -> list[str]:
    out = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True)
    return out.stdout.splitlines()


def test_claude_cap_zero_sends_task_to_codex_and_updates_handoff(git_repo: Path) -> None:
    ex = FakeExecutor({"claude": claude_ok, "codex": codex_ok})
    orch, audit = build(git_repo, ex, claude_cap=0)
    outcome = orch.run("Add a /health endpoint")
    assert outcome.status == "ok" and outcome.provider == "codex"
    assert [c[0][0] for c in ex.calls] == ["codex"]  # Claude never called
    assert "codex did the task" in (git_repo / "HANDOFF.md").read_text(encoding="utf-8")
    assert outcome.commit and git_log(git_repo)[0].startswith("chore(agent-router): codex")
    route = next(e for e in audit.read() if e["event"] == "route")
    assert route["chosen"] == "codex" and route["usage"]["claude_code"]["cap"] == 0


def test_rate_limit_on_claude_switches_to_codex_with_handoff(git_repo: Path) -> None:
    ex = FakeExecutor({"claude": claude_rate_limited, "codex": codex_ok})
    orch, audit = build(git_repo, ex)
    outcome = orch.run("Add a /health endpoint")
    assert outcome.status == "ok" and outcome.provider == "codex"
    assert outcome.attempts == ["claude_code:opus", "codex:opus"]

    # Codex's prompt carried the handoff the router wrote after Claude was cut off.
    codex_prompt = next(stdin for argv, _, stdin in ex.calls if argv[0] == "codex")
    assert codex_prompt and "claude_code hit a rate limit" in codex_prompt

    events = [e["event"] for e in audit.read()]
    assert events.index("rate_limited") < events.index("handoff_written_by_router")
    assert events.count("provider_call") == 2
    log = git_log(git_repo)
    assert any("claude_code rate-limited" in m for m in log)
    assert "rate limit" in (git_repo / "decisions.log").read_text(encoding="utf-8")
    # Claude stays exhausted for the next task.
    assert orch.budget.usage("claude_code").exhausted


def test_all_providers_rate_limited(git_repo: Path) -> None:
    ex = FakeExecutor(
        {
            "claude": claude_rate_limited,
            "codex": lambda a, c, s: ExecResult(1, "", "usage limit reached"),
        }
    )
    orch, _ = build(git_repo, ex)
    outcome = orch.run("anything")
    assert outcome.status == "no_provider" and len(outcome.attempts) == 2


def test_agent_that_skips_handoff_gets_one_from_router(git_repo: Path) -> None:
    lazy = lambda a, c, s: ExecResult(0, json.dumps({"result": "did it"}), "")  # noqa: E731
    ex = FakeExecutor({"claude": lazy})
    orch, audit = build(git_repo, ex)
    assert orch.run("small thing").status == "ok"
    assert "did not update HANDOFF.md" in (git_repo / "HANDOFF.md").read_text(encoding="utf-8")
    assert any(e["event"] == "agent_skipped_handoff" for e in audit.read())


def test_failed_gate_retries_once_on_next_tier(git_repo: Path) -> None:
    gate_results = iter([1, 0])
    ex = FakeExecutor(
        {"claude": claude_ok, "gate": lambda a, c, s: ExecResult(next(gate_results), "", "")}
    )
    orch, audit = build(git_repo, ex, gates=["gate --check"])
    outcome = orch.run("Write tests for the parser")
    assert outcome.status == "ok" and outcome.tier == "sonnet"
    models = [argv[argv.index("--model") + 1] for argv, _, _ in ex.calls if argv[0] == "claude"]
    assert models == ["haiku", "sonnet"]
    assert any(e["event"] == "tier_retry" for e in audit.read())


def test_denied_session_runs_nothing(git_repo: Path) -> None:
    ex = FakeExecutor({"claude": claude_ok})
    orch, _ = build(git_repo, ex, profile="per_session", confirm_answer=False)
    assert orch.run("x").status == "denied" and ex.calls == []


# --- CLI ----------------------------------------------------------------------------------


def test_cli_status_shows_percentages_from_fixture_logs(tmp_path: Path) -> None:
    claude_cache = tmp_path / "usage_cache.json"  # what Claude reported with its last reply
    UsageCache(claude_cache).save(
        "claude_code", {"short": UsageWindow(75.0, 4102444800), "long": UsageWindow(20.0, None)}
    )
    (tmp_path / "router.yaml").write_text(
        "providers:\n"
        f"  - name: claude_code\n    cap_percent: 70\n    usage:\n"
        f"      path: {claude_cache}\n"
        f"  - name: codex\n    cap_percent: 50\n    usage:\n"
        f"      path: {FIXTURES / 'codex_sessions'}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["status", "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    lines = {line.split()[0]: line for line in result.output.splitlines() if line.strip()}
    assert "75.0%" in lines["claude_code"] and "70%" in lines["claude_code"]
    assert "42.0%" in lines["codex"] and "<- next" in lines["codex"]
    assert "Next: codex" in result.output


def test_cli_init_creates_files_and_gitignore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("agent_router.cli.discover_codex_models", lambda: None)
    result = CliRunner().invoke(app, ["init", "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    for name in ("router.yaml", "model_routing.yaml", "AGENTS.md", "HANDOFF.md", "decisions.log"):
        assert (tmp_path / name).exists(), name
    ignore = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "router.yaml" in ignore and ".agent_router/" in ignore
    # The files init wrote are themselves valid.
    status = CliRunner().invoke(app, ["status", "--repo", str(tmp_path)])
    assert status.exit_code == 0, status.output
    again = CliRunner().invoke(app, ["init", "--repo", str(tmp_path)])
    assert "already exists" in again.output


def test_cli_run_without_config_fails_cleanly(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["run", "x", "--repo", str(tmp_path)])
    assert result.exit_code == 2


def test_codex_rotates_models_by_tier(git_repo: Path) -> None:
    """Same tier rules as Claude: haiku -> light, sonnet -> medium, opus -> top."""
    from agent_router.config import ModelRoutingConfig

    ex = FakeExecutor({"codex": codex_ok})
    orch, _ = build(git_repo, ex, claude_cap=0)  # force Codex
    routing = default_model_routing().model_dump(mode="json")
    routing["provider_tiers"]["codex"] = {
        "light": {"model": "gpt-6-luna", "reasoning_effort": "low"},
        "medium": {"model": "gpt-6.2-sol", "reasoning_effort": "medium"},
        "top": {"model": "gpt-6.2-astra", "reasoning_effort": "high"},
    }
    orch.routing = ModelRoutingConfig.model_validate(routing)

    for task, kwargs in [
        ("Write tests for the parser", {}),  # rule -> haiku
        ("do it", {"task_type": "small_feature"}),  # -> sonnet
        ("Redesign the architecture", {"task_type": "architecture"}),  # -> opus
    ]:
        assert orch.run(task, **kwargs).status == "ok"  # type: ignore[arg-type]

    used = [
        (argv[argv.index("-m") + 1], argv[argv.index("-m") + 3])
        for argv, _, _ in ex.calls
        if argv[0] == "codex"
    ]
    assert used == [
        ("gpt-6-luna", 'model_reasoning_effort="low"'),
        ("gpt-6.2-sol", 'model_reasoning_effort="medium"'),
        ("gpt-6.2-astra", 'model_reasoning_effort="high"'),
    ]


def _start_repo(repo: Path, claude_percent: float) -> UsageCache:
    cache = UsageCache(repo / "claude_usage.json")
    cache.save("claude_code", {"short": UsageWindow(claude_percent, 4102444800)})
    (repo / "router.yaml").write_text(
        "providers:\n"
        f"  - {{name: claude_code, cap_percent: 50, usage: {{path: {cache.path}}}}}\n"
        "  - {name: codex, cap_percent: 50, usage: {reader: manual}}\n",
        encoding="utf-8",
    )
    HandoffStore(repo).init_files()
    (repo / ".gitignore").write_text(
        ".agent_router/\nrouter.yaml\nclaude_usage.json\n", encoding="utf-8"
    )
    return cache


def _no_extras(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_router.launcher.shutil.which", lambda b: "/x")
    monkeypatch.setattr("agent_router.cli.detect_ollama", lambda: OllamaInfo(False, []))


def test_start_opens_claude_then_hands_over_to_codex(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _start_repo(git_repo, claude_percent=30)
    _no_extras(monkeypatch)
    launched: list[list[str]] = []

    def fake_agent(argv: list[str], cwd: Path) -> int:
        launched.append(argv)
        if argv[0] == "claude":  # the user works in Claude until it crosses 50%
            (cwd / "index.html").write_text("<h1>bakery</h1>", encoding="utf-8")
            cache.save("claude_code", {"short": UsageWindow(56, 4102444800)})
        return 0

    monkeypatch.setattr("agent_router.cli._run_agent", fake_agent)
    # Enter = recommended agent (Claude); Enter again = "Continue in codex? [Y/n]"
    result = CliRunner().invoke(app, ["start", "--repo", str(git_repo)], input="\n\n")
    assert result.exit_code == 0, result.output
    assert "claude_code   30.0% used / 50% threshold" in result.output
    assert "claude_code reached its threshold (56% / 50%)" in result.output
    claude_argv, codex_argv = launched
    assert claude_argv[0] == "claude" and "--settings" in claude_argv
    assert codex_argv[:3] == ["codex", "-C", str(git_repo)]
    assert "taking over" in codex_argv[-1] and "claude_code" in codex_argv[-1]
    # Free safety net: Claude changed files without updating HANDOFF.md.
    handoff = (git_repo / "HANDOFF.md").read_text(encoding="utf-8")
    assert "Last session (claude_code, written by agent-router)" in handoff
    assert "index.html" in handoff
    assert "switched claude_code -> codex" in (git_repo / "decisions.log").read_text("utf-8")
    log = subprocess.run(
        ["git", "log", "--format=%s"], cwd=git_repo, capture_output=True, text=True
    ).stdout
    assert "chore(agent-router): end of claude_code session" in log


def test_start_direct_agent_and_model_without_menu(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    _no_extras(monkeypatch)
    launched: list[list[str]] = []
    monkeypatch.setattr("agent_router.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    result = CliRunner().invoke(
        app, ["start", "--agent", "claude_code", "--model", "sonnet", "--repo", str(git_repo)]
    )
    assert result.exit_code == 0, result.output
    assert "Which agent?" not in result.output  # no menu
    assert launched[0][launched[0].index("--model") + 1] == "sonnet"
    assert len(launched) == 1  # under threshold: no handover offered


def test_start_rejects_unknown_agent_and_tier(tmp_path: Path) -> None:
    _start_repo(tmp_path, claude_percent=10)
    assert (
        CliRunner().invoke(app, ["start", "--agent", "gemini", "--repo", str(tmp_path)]).exit_code
        == 2
    )
    assert (
        CliRunner().invoke(app, ["start", "--model", "gpt", "--repo", str(tmp_path)]).exit_code == 2
    )


def test_use_command_opens_named_agent(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _start_repo(git_repo, claude_percent=10)
    _no_extras(monkeypatch)
    launched: list[list[str]] = []
    monkeypatch.setattr("agent_router.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    for name, binary in (("claude", "claude"), ("codex", "codex")):
        result = CliRunner().invoke(app, ["use", name, "--repo", str(git_repo)])
        assert result.exit_code == 0, result.output
        assert launched[-1][0] == binary
    assert CliRunner().invoke(app, ["use", "gemini", "--repo", str(git_repo)]).exit_code == 2


def test_first_use_offers_setup(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_extras(monkeypatch)
    monkeypatch.setattr("agent_router.cli.discover_codex_models", lambda: None)
    monkeypatch.setattr("agent_router.cli._run_agent", lambda argv, cwd: 0)
    declined = CliRunner().invoke(app, ["use", "claude", "--repo", str(git_repo)], input="n\n")
    assert declined.exit_code == 0 and not (git_repo / "router.yaml").exists()
    accepted = CliRunner().invoke(app, ["use", "claude", "--repo", str(git_repo)], input="\n")
    assert accepted.exit_code == 0, accepted.output
    assert "not set up for agent-router yet" in accepted.output
    assert (git_repo / "router.yaml").exists() and (git_repo / "HANDOFF.md").exists()


def test_outside_git_warns_and_defaults_to_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_extras(monkeypatch)
    monkeypatch.setattr("agent_router.cli.discover_codex_models", lambda: None)
    monkeypatch.setattr("agent_router.cli._run_agent", lambda argv, cwd: 0)
    folder = tmp_path / "not-a-repo"
    folder.mkdir()
    declined = CliRunner().invoke(app, ["use", "claude", "--repo", str(folder)], input="\n")
    assert declined.exit_code == 0 and "not a git repository" in declined.output
    assert not (folder / "router.yaml").exists()
    accepted = CliRunner().invoke(app, ["use", "claude", "--repo", str(folder)], input="y\n")
    assert accepted.exit_code == 0 and (folder / "router.yaml").exists()


def test_repo_defaults_to_git_top_level(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_router.cli import _repo

    sub = git_repo / "src" / "deep"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert _repo(None) == git_repo.resolve()


def test_help_explains_everyday_use() -> None:
    for args in (["--help"], ["-h"], ["help"]):
        out = CliRunner().invoke(app, args).output
        assert "agent-router use claude" in out and "agent-router status" in out


def test_use_ollama_chat_starts_and_stops_server(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    with (git_repo / "router.yaml").open("a", encoding="utf-8") as fh:
        fh.write("ollama:\n  enabled: true\n  model: llama3.2:1b\n")
    monkeypatch.setattr("agent_router.launcher.shutil.which", lambda b: "/x")
    monkeypatch.setattr("agent_router.cli.detect_ollama", lambda: OllamaInfo(True, ["llama3.2:1b"]))
    monkeypatch.setattr("agent_router.cli._memory_check", lambda name, size: True)
    events: list[str] = []
    monkeypatch.setattr(
        "agent_router.cli.start_ollama_server", lambda log: events.append("start") or "proc"
    )
    monkeypatch.setattr(
        "agent_router.cli.stop_ollama_server", lambda proc: events.append(f"stop:{proc}")
    )
    launched: list[list[str]] = []
    monkeypatch.setattr("agent_router.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    result = CliRunner().invoke(app, ["use", "ollama", "--chat", "--repo", str(git_repo)])
    assert result.exit_code == 0, result.output
    assert launched == [["ollama", "run", "llama3.2:1b"]]
    assert events == ["start", "stop:proc"]


def test_version_flag() -> None:
    from agent_router import __version__

    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0 and result.output.strip() == f"agent-router {__version__}"
