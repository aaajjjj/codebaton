"""Hooks that run inside native agent sessions (status line, Claude Stop, Codex notify)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from agent_router.core.handoff import HandoffStore
from agent_router.core.usage_cache import UsageCache
from agent_router.hooks import (
    WRAP_UP_REASON,
    SessionState,
    claude_stop,
    codex_notify,
    load_session,
    main,
    save_session,
    statusline,
)
from agent_router.plugins.base import UsageReading, UsageWindow

FAR_FUTURE = 4102444800


def status_json(five: float, week: float = 19) -> str:
    return json.dumps(
        {
            "rate_limits": {
                "five_hour": {"used_percentage": five, "resets_at": FAR_FUTURE},
                "seven_day": {"used_percentage": week, "resets_at": FAR_FUTURE},
            }
        }
    )


def claude_session(repo: Path, cap: float = 50) -> None:
    save_session(
        repo, SessionState(agent="claude_code", cap=cap, warn_margin=5, next_agent="codex")
    )
    HandoffStore(repo).save_baseline()  # as the launcher does when a session opens


def git_log(repo: Path) -> list[str]:
    out = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True)
    return out.stdout.splitlines()


# --- status line ---------------------------------------------------------------------------


def test_statusline_levels_and_cache(tmp_path: Path) -> None:
    claude_session(tmp_path)
    cache = UsageCache(tmp_path / "cache.json")
    assert statusline(tmp_path, status_json(31), cache) == (
        "router · Claude · 5h 31% · wk 19% / 50% · next: Codex"
    )
    assert statusline(tmp_path, status_json(47), cache).endswith("near threshold")
    over = statusline(tmp_path, status_json(52), cache)
    assert "over threshold: /exit to continue in Codex" in over
    saved = cache.load("claude_code")
    assert saved is not None and saved[1]["short"] == UsageWindow(52.0, FAR_FUTURE)


def test_statusline_without_usage_or_session(tmp_path: Path) -> None:
    assert statusline(tmp_path, "{}") == "agent-router"  # no session file
    claude_session(tmp_path)
    assert "usage n/a" in statusline(tmp_path, "{}", UsageCache(tmp_path / "c.json"))
    assert "usage n/a" in statusline(tmp_path, "not json", UsageCache(tmp_path / "c.json"))


# --- Claude Stop hook ----------------------------------------------------------------------


def cache_at(repo: Path, percent: float) -> UsageCache:
    cache = UsageCache(repo / "cache.json")
    cache.save("claude_code", {"short": UsageWindow(percent, FAR_FUTURE)})
    return cache


def test_stop_hook_checkpoints_changed_files(git_repo: Path) -> None:
    claude_session(git_repo)
    (git_repo / ".gitignore").write_text(".agent_router/\ncache.json\n", encoding="utf-8")
    (git_repo / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    assert claude_stop(git_repo, "{}", cache_at(git_repo, 10)) == {}
    assert git_log(git_repo)[0] == "chore(agent-router): checkpoint (claude_code)"


def test_stop_hook_asks_for_handoff_once_near_threshold(git_repo: Path) -> None:
    claude_session(git_repo)
    cache = cache_at(git_repo, 46)
    first = claude_stop(git_repo, "{}", cache)
    assert first == {"decision": "block", "reason": WRAP_UP_REASON}
    assert claude_stop(git_repo, "{}", cache) == {}  # only once per session
    state = load_session(git_repo)
    assert state is not None and state.warned


def test_stop_hook_never_loops(git_repo: Path) -> None:
    claude_session(git_repo)
    out = claude_stop(git_repo, json.dumps({"stop_hook_active": True}), cache_at(git_repo, 46))
    assert "decision" not in out


def test_stop_hook_over_threshold_tells_user_to_exit(git_repo: Path) -> None:
    claude_session(git_repo)
    out = claude_stop(git_repo, "{}", cache_at(git_repo, 55))
    assert out["decision"] == "block"  # first time: handoff, and...
    assert "55% of its 50% threshold. Type /exit to continue in Codex" in out["systemMessage"]
    again = claude_stop(git_repo, "{}", cache_at(git_repo, 56))
    assert "decision" not in again and "systemMessage" in again  # keeps reminding


def test_stop_hook_without_session_or_usage(git_repo: Path) -> None:
    assert claude_stop(git_repo, "{}") == {}
    claude_session(git_repo)
    assert claude_stop(git_repo, "{}", UsageCache(git_repo / "empty.json")) == {}


# --- Codex notify --------------------------------------------------------------------------


class FixedCodex:
    def __init__(self, percent: float | None) -> None:
        self.percent = percent

    def used(self, window_hours: float) -> UsageReading:
        return UsageReading(self.percent, "codex_logs")


def codex_session(repo: Path) -> None:
    save_session(repo, SessionState(agent="codex", cap=50, warn_margin=5, next_agent="claude_code"))
    HandoffStore(repo).save_baseline()


def test_codex_notify_checkpoints_and_warns_once_per_level(git_repo: Path) -> None:
    codex_session(git_repo)
    (git_repo / ".gitignore").write_text(".agent_router/\n", encoding="utf-8")
    sent: list[str] = []
    event = json.dumps({"type": "agent-turn-complete"})
    (git_repo / "a.txt").write_text("x", encoding="utf-8")
    codex_notify(git_repo, event, FixedCodex(20), sent.append)  # type: ignore[arg-type]
    assert sent == [] and git_log(git_repo)[0] == "chore(agent-router): checkpoint (codex)"
    codex_notify(git_repo, event, FixedCodex(46), sent.append)  # type: ignore[arg-type]
    codex_notify(git_repo, event, FixedCodex(47), sent.append)  # type: ignore[arg-type]
    assert len(sent) == 1 and "near its threshold" in sent[0]
    codex_notify(git_repo, event, FixedCodex(51), sent.append)  # type: ignore[arg-type]
    codex_notify(git_repo, event, FixedCodex(53), sent.append)  # type: ignore[arg-type]
    assert len(sent) == 2 and "/exit to continue in Claude" in sent[1]


def test_codex_notify_ignores_other_events(git_repo: Path) -> None:
    codex_session(git_repo)
    sent: list[str] = []
    codex_notify(
        git_repo,
        json.dumps({"type": "something-else"}),
        FixedCodex(99),  # type: ignore[arg-type]
        sent.append,
    )
    assert sent == []


# --- entry point ---------------------------------------------------------------------------


def test_main_never_raises(tmp_path: Path) -> None:
    assert main([]) == 2
    assert main(["unknown", str(tmp_path)]) == 2
    assert main(["codex-notify", str(tmp_path / "missing")]) == 0  # no session: quiet no-op


def test_codex_notify_for_local_model_only_checkpoints(git_repo: Path) -> None:
    save_session(git_repo, SessionState(agent="ollama", cap=100, warn_margin=0, next_agent=None))
    HandoffStore(git_repo).save_baseline()
    (git_repo / ".gitignore").write_text(".agent_router/\n", encoding="utf-8")
    (git_repo / "b.txt").write_text("y", encoding="utf-8")
    sent: list[str] = []
    codex_notify(git_repo, "{}", FixedCodex(99), sent.append)  # type: ignore[arg-type]
    assert sent == [] and git_log(git_repo)[0] == "chore(agent-router): checkpoint (ollama)"
