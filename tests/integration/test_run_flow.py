"""End-to-end routing with the real adapters, budget and handoff, but a fake executor.

Covers the v0 "Done when" checks. No real agent CLI is invoked.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from codebaton.cli import app
from codebaton.config import ProviderConfig, RouterConfig, default_model_routing
from codebaton.core.audit import AuditLog
from codebaton.core.budget import BudgetManager
from codebaton.core.handoff import HandoffStore
from codebaton.core.router import Orchestrator
from codebaton.core.usage_cache import UsageCache
from codebaton.launcher import OllamaInfo
from codebaton.plugins.base import ExecResult, UsageWindow
from codebaton.plugins.providers.claude_code import ClaudeCodeAdapter
from codebaton.plugins.providers.codex import CodexAdapter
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
        repo / ".codebaton",
    )
    audit = AuditLog(repo / ".codebaton" / "audit.jsonl")
    HandoffStore(repo).init_files()
    (repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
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
    assert "codex did the task" in (git_repo / ".codebaton" / "handoff.md").read_text(
        encoding="utf-8"
    )
    assert outcome.commit and git_log(git_repo)[0].startswith("chore(codebaton): codex")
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
    assert "rate limit" in (git_repo / ".codebaton" / "decisions.log").read_text(encoding="utf-8")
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
    assert "did not update the handoff notes" in (git_repo / ".codebaton" / "handoff.md").read_text(
        encoding="utf-8"
    )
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
    monkeypatch.setattr("codebaton.cli.discover_codex_models", lambda: None)
    result = CliRunner().invoke(app, ["init", "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    for name in ("config.yaml", "model_routing.yaml", "handoff.md", "decisions.log"):
        assert (tmp_path / ".codebaton" / name).exists(), name
    # Nothing is created in the project's top folder except .gitignore lines.
    assert sorted(p.name for p in tmp_path.iterdir()) == [".codebaton", ".gitignore"]
    ignore = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".codebaton/*" in ignore and "!.codebaton/handoff.md" in ignore
    config = (tmp_path / ".codebaton" / "config.yaml").read_text(encoding="utf-8")
    assert "claude_model: opusplan" in config and "over 50%" not in config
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
    from codebaton.config import ModelRoutingConfig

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
    (repo / ".codebaton").mkdir(exist_ok=True)
    (repo / ".codebaton" / "config.yaml").write_text(
        "providers:\n"
        f"  - {{name: claude_code, cap_percent: 50, usage: {{path: {cache.path}}}}}\n"
        "  - {name: codex, cap_percent: 50, usage: {reader: manual}}\n",
        encoding="utf-8",
    )
    HandoffStore(repo).init_files()
    (repo / ".gitignore").write_text(
        ".codebaton/*\n!.codebaton/handoff.md\n!.codebaton/decisions.log\nclaude_usage.json\n",
        encoding="utf-8",
    )
    return cache


def _no_extras(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("codebaton.launcher.shutil.which", lambda b: "/x")
    monkeypatch.setattr("codebaton.cli.detect_ollama", lambda: OllamaInfo(False, []))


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

    monkeypatch.setattr("codebaton.cli._run_agent", fake_agent)
    # Enter = recommended agent (Claude); Enter again = "Continue in codex? [Y/n]"
    result = CliRunner().invoke(app, ["start", "--repo", str(git_repo)], input="\n\n")
    assert result.exit_code == 0, result.output
    assert "claude_code   30.0% used / 50% threshold" in result.output
    assert "claude_code reached its threshold on the 5-hour limit (56% / 50%)" in result.output
    claude_argv, codex_argv = launched
    assert claude_argv[0] == "claude" and "--settings" in claude_argv
    assert codex_argv[:3] == ["codex", "-C", str(git_repo)]
    assert "taking over" in codex_argv[-1] and "claude_code" in codex_argv[-1]
    # Free safety net: Claude changed files without updating HANDOFF.md.
    handoff = (git_repo / ".codebaton" / "handoff.md").read_text(encoding="utf-8")
    assert "Last session (claude_code, written by codebaton)" in handoff
    assert "index.html" in handoff
    assert "switched claude_code -> codex" in (git_repo / ".codebaton" / "decisions.log").read_text(
        "utf-8"
    )
    log = subprocess.run(
        ["git", "log", "--format=%s"], cwd=git_repo, capture_output=True, text=True
    ).stdout
    assert "chore(codebaton): end of claude_code session" in log


def test_start_direct_agent_and_model_without_menu(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    _no_extras(monkeypatch)
    launched: list[list[str]] = []
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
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
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    for name, binary in (("claude", "claude"), ("codex", "codex")):
        result = CliRunner().invoke(app, ["use", name, "--repo", str(git_repo)])
        assert result.exit_code == 0, result.output
        assert launched[-1][0] == binary
    assert CliRunner().invoke(app, ["use", "gemini", "--repo", str(git_repo)]).exit_code == 2


def test_first_use_offers_setup(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_extras(monkeypatch)
    monkeypatch.setattr("codebaton.cli.discover_codex_models", lambda: None)
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: 0)
    declined = CliRunner().invoke(app, ["use", "claude", "--repo", str(git_repo)], input="n\n")
    assert declined.exit_code == 0 and not (git_repo / ".codebaton" / "config.yaml").exists()
    accepted = CliRunner().invoke(app, ["use", "claude", "--repo", str(git_repo)], input="\n")
    assert accepted.exit_code == 0, accepted.output
    assert "not set up for codebaton yet" in accepted.output
    assert (git_repo / ".codebaton" / "config.yaml").exists()
    assert (git_repo / ".codebaton" / "handoff.md").exists()
    assert not (git_repo / "HANDOFF.md").exists() and not (git_repo / "AGENTS.md").exists()


def test_outside_git_warns_and_defaults_to_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_extras(monkeypatch)
    monkeypatch.setattr("codebaton.cli.discover_codex_models", lambda: None)
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: 0)
    folder = tmp_path / "not-a-repo"
    folder.mkdir()
    declined = CliRunner().invoke(app, ["use", "claude", "--repo", str(folder)], input="\n")
    assert declined.exit_code == 0 and "not a git repository" in declined.output
    assert not (folder / ".codebaton").exists()
    accepted = CliRunner().invoke(app, ["use", "claude", "--repo", str(folder)], input="y\n")
    assert accepted.exit_code == 0 and (folder / ".codebaton" / "config.yaml").exists()


def test_repo_defaults_to_git_top_level(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from codebaton.cli import _repo

    sub = git_repo / "src" / "deep"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert _repo(None) == git_repo.resolve()


def test_help_explains_everyday_use() -> None:
    for args in (["--help"], ["-h"], ["help"]):
        out = CliRunner().invoke(app, args).output
        assert "codebaton use claude" in out and "codebaton status" in out


def test_use_ollama_chat_starts_and_stops_server(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    with (git_repo / ".codebaton" / "config.yaml").open("a", encoding="utf-8") as fh:
        fh.write("ollama:\n  enabled: true\n  model: llama3.2:1b\n")
    monkeypatch.setattr("codebaton.launcher.shutil.which", lambda b: "/x")
    monkeypatch.setattr("codebaton.cli.detect_ollama", lambda: OllamaInfo(True, ["llama3.2:1b"]))
    monkeypatch.setattr("codebaton.cli._memory_check", lambda name, size: True)
    events: list[str] = []
    monkeypatch.setattr(
        "codebaton.cli.start_ollama_server", lambda log: events.append("start") or "proc"
    )
    monkeypatch.setattr(
        "codebaton.cli.stop_ollama_server", lambda proc: events.append(f"stop:{proc}")
    )
    launched: list[list[str]] = []
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    result = CliRunner().invoke(app, ["use", "ollama", "--chat", "--repo", str(git_repo)])
    assert result.exit_code == 0, result.output
    assert launched == [["ollama", "run", "llama3.2:1b"]]
    assert events == ["start", "stop:proc"]


def test_version_flag() -> None:
    from codebaton import __version__

    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0 and result.output.strip() == f"codebaton {__version__}"


# --- 0.2: model default, tidy files, git warning --------------------------------------------


def test_claude_starts_on_claude_model_unless_a_tier_is_given(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    _no_extras(monkeypatch)
    launched: list[list[str]] = []
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: launched.append(argv) or 0)
    use = ["use", "claude", "--repo", str(git_repo)]
    assert CliRunner().invoke(app, use).exit_code == 0
    assert launched[-1][launched[-1].index("--model") + 1] == "opusplan"  # the default
    with (git_repo / ".codebaton" / "config.yaml").open("a", encoding="utf-8") as fh:
        fh.write("claude_model: default\n")
    assert CliRunner().invoke(app, use).exit_code == 0
    assert "--model" not in launched[-1]  # Claude Code chooses on its own


def test_old_projects_are_offered_a_move_into_codebaton_folder(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(git_repo, claude_percent=10)
    legacy = git_repo / ".codebaton" / "config.yaml"
    legacy.rename(git_repo / "router.yaml")  # as 0.1 left it
    (git_repo / ".codebaton" / "handoff.md").rename(git_repo / "HANDOFF.md")
    _no_extras(monkeypatch)
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: 0)
    use = ["use", "claude", "--repo", str(git_repo)]
    kept = CliRunner().invoke(app, use, input="n\n")
    assert kept.exit_code == 0 and "Move them into .codebaton/?" in kept.output
    assert (git_repo / "router.yaml").exists()  # declined: still works from the old place
    moved = CliRunner().invoke(app, use, input="\n")
    assert moved.exit_code == 0, moved.output
    assert "moved router.yaml -> .codebaton/config.yaml" in moved.output
    assert not (git_repo / "router.yaml").exists() and legacy.exists()
    again = CliRunner().invoke(app, use)
    assert "Move them" not in again.output


def test_every_start_outside_git_warns_about_checkpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _start_repo(tmp_path, claude_percent=10)
    _no_extras(monkeypatch)
    monkeypatch.setattr("codebaton.cli._run_agent", lambda argv, cwd: 0)
    use = ["use", "claude", "--repo", str(tmp_path)]
    for _ in range(2):
        result = CliRunner().invoke(app, use)
        assert "Not a git repository: no checkpoints" in result.output
    with (tmp_path / ".codebaton" / "config.yaml").open("a", encoding="utf-8") as fh:
        fh.write("git_checkpoint: false\n")
    assert "no checkpoints" not in CliRunner().invoke(app, use).output


def test_start_gives_the_agent_its_own_session_and_cleans_up(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from codebaton.hooks import SESSION_ENV, SessionState, save_session, session_path

    _start_repo(git_repo, claude_percent=10)
    _no_extras(monkeypatch)
    monkeypatch.delenv(SESSION_ENV, raising=False)
    # A Codex session already open in this project (its codebaton process is alive).
    other = f"codex-{os.getpid()}-ffffff"
    save_session(
        git_repo, SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None), other
    )
    seen: list[str] = []

    def fake_agent(argv: list[str], cwd: Path) -> int:
        sid = os.environ[SESSION_ENV]  # what the agent passes on to its hooks
        seen.append(sid)
        assert session_path(cwd, sid).exists() and sid != other
        fallback = json.loads((cwd / ".codebaton" / "session.json").read_text("utf-8"))
        assert fallback["agent"] == "claude_code" and "owner" not in fallback  # 0.2-readable
        assert (cwd / ".codebaton" / "session.owner").read_text("utf-8") == sid
        return 0

    monkeypatch.setattr("codebaton.cli._run_agent", fake_agent)
    result = CliRunner().invoke(app, ["start", "--agent", "claude_code", "--repo", str(git_repo)])
    assert result.exit_code == 0, result.output
    assert "Another codebaton session (Codex) is open" in result.output
    assert "Checkpoints pause while both are open" in result.output
    assert seen and seen[0].startswith("claude_code-")
    assert not session_path(git_repo, seen[0]).exists()  # removed when the session ended
    assert session_path(git_repo, other).exists()  # the other session is untouched
    legacy = git_repo / ".codebaton" / "session.json"  # fallback for hooks without the env
    assert not legacy.exists()  # this session wrote the fallback last, so it removed it

    assert SESSION_ENV not in os.environ


def test_which_limit_uses_the_readers_own_windows(tmp_path: Path) -> None:
    from codebaton.cli import _which_limit
    from codebaton.core.budget import ProviderUsage
    from codebaton.plugins.usage.cached import CachedUsageReader

    cache = UsageCache(tmp_path / "usage.json")
    cache.save("claude_code", {"short": UsageWindow(58, 4102444800), "long": UsageWindow(31, None)})
    reading = CachedUsageReader("claude_code", cache).used(5)  # real reader output
    assert reading.windows == {"short": 58, "long": 31}

    def usage(windows: dict[str, float]) -> ProviderUsage:
        return ProviderUsage("claude_code", 58, 50, "reported", "", False, windows)

    assert _which_limit(usage(reading.windows)) == " on the 5-hour limit"
    assert _which_limit(usage({"short": 20, "long": 61})) == " on the weekly limit"
    assert _which_limit(usage({"short": 70, "long": 61})) == " on the 5-hour and weekly limits"
    assert _which_limit(usage({})) == ""  # manual fallback: no windows known
