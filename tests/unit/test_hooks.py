"""Hooks that run inside native agent sessions (status line, Claude Stop, Codex notify)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from codebaton.core.handoff import HandoffStore
from codebaton.core.usage_cache import UsageCache
from codebaton.hooks import (
    LEGACY_SESSION,
    RED,
    RESET,
    SESSION_ENV,
    YELLOW,
    SessionState,
    claim_legacy_session,
    claude_stop,
    codex_notify,
    end_session,
    load_session,
    main,
    other_live_sessions,
    save_session,
    session_path,
    statusline,
    wrap_up_reason,
)
from codebaton.plugins.base import UsageReading, UsageWindow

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


def test_statusline_levels_and_cache(git_repo: Path) -> None:
    claude_session(git_repo)
    cache = UsageCache(git_repo / "cache.json")
    assert statusline(git_repo, status_json(31), cache) == (
        "codebaton · Claude · 5h 31%/50% · wk 19%/50% · next: Codex"
    )
    assert statusline(git_repo, status_json(47), cache).endswith(
        f"{YELLOW}5h near threshold{RESET}"
    )
    # Usage first, then the action, kept short so it fits a narrow terminal.
    assert statusline(git_repo, status_json(52), cache) == (
        f"codebaton · Claude · 5h 52%/50% · wk 19%/50% · {RED}⚠ 5h limit: /exit → Codex{RESET}"
    )
    saved = cache.load("claude_code")
    assert saved is not None and saved[1]["short"] == UsageWindow(52.0, FAR_FUTURE)


def test_statusline_without_usage_or_session(tmp_path: Path) -> None:
    assert statusline(tmp_path, "{}") == "codebaton"  # no session file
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
    (git_repo / ".gitignore").write_text(".codebaton/\ncache.json\n", encoding="utf-8")
    (git_repo / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    assert claude_stop(git_repo, "{}", cache_at(git_repo, 10)) == {}
    assert git_log(git_repo)[0] == "chore(codebaton): checkpoint (claude_code)"


def test_stop_hook_asks_for_handoff_once_near_threshold(git_repo: Path) -> None:
    claude_session(git_repo)
    cache = cache_at(git_repo, 46)
    first = claude_stop(git_repo, "{}", cache)
    assert first == {"decision": "block", "reason": wrap_up_reason(git_repo)}
    assert ".codebaton/handoff.md" in first["reason"]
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
    assert (
        "over its threshold on the 5-hour limit (55% / 50%). Type /exit to switch to Codex"
        in out["systemMessage"]
    )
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
    (git_repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
    sent: list[str] = []
    event = json.dumps({"type": "agent-turn-complete"})
    (git_repo / "a.txt").write_text("x", encoding="utf-8")
    codex_notify(git_repo, event, FixedCodex(20), sent.append)  # type: ignore[arg-type]
    assert sent == [] and git_log(git_repo)[0] == "chore(codebaton): checkpoint (codex)"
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
    (git_repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
    (git_repo / "b.txt").write_text("y", encoding="utf-8")
    sent: list[str] = []
    codex_notify(git_repo, "{}", FixedCodex(99), sent.append)  # type: ignore[arg-type]
    assert sent == [] and git_log(git_repo)[0] == "chore(codebaton): checkpoint (ollama)"


# --- 0.2: live threshold and missing checkpoints ----------------------------------------------


def test_statusline_flags_missing_checkpoints(tmp_path: Path) -> None:
    claude_session(tmp_path)  # tmp_path is not a git repository
    line = statusline(tmp_path, status_json(31), UsageCache(tmp_path / "c.json"))
    assert line.endswith("· next: Codex · no checkpoints")


CONFIG = (
    "providers:\n"
    "  - {{name: claude_code, cap_percent: {cap}}}\n"
    "  - {{name: codex, cap_percent: 50}}\n"
)


def test_threshold_edits_apply_to_an_open_session(git_repo: Path) -> None:
    config = git_repo / ".codebaton" / "config.yaml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(
        CONFIG.format(cap=50),
        "utf-8",
    )
    claude_session(git_repo)
    cache = UsageCache(git_repo / "cache.json")
    assert statusline(git_repo, status_json(49, 10), cache).endswith(
        f"wk 10%/50% · {YELLOW}5h near threshold{RESET}"
    )
    config.write_text(
        CONFIG.format(cap=48),
        "utf-8",
    )
    assert statusline(git_repo, status_json(49, 10), cache).endswith(
        f"wk 10%/48% · {RED}⚠ 5h limit: /exit → Codex{RESET}"
    )
    state = load_session(git_repo)
    assert state is not None and state.cap == 48
    config.write_text("providers: [oops", "utf-8")  # half-saved file: keep the last good value
    state = load_session(git_repo)
    assert state is not None and state.cap == 48


# --- one state file per session --------------------------------------------------------------


def test_two_sessions_in_one_repo_keep_their_own_status_line(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Codex session opened later must not take over a running Claude session's state."""
    import os

    claude = SessionState(agent="claude_code", cap=50, warn_margin=5, next_agent="codex")
    codex = SessionState(agent="codex", cap=50, warn_margin=5, next_agent="claude_code")
    save_session(git_repo, claude, f"claude_code-{os.getpid()}-aaaaaa")
    save_session(git_repo, codex, f"codex-{os.getpid()}-bbbbbb")
    cache = UsageCache(git_repo / "cache.json")
    monkeypatch.setenv(SESSION_ENV, f"claude_code-{os.getpid()}-aaaaaa")
    assert statusline(git_repo, status_json(31), cache).startswith("codebaton · Claude ·")
    monkeypatch.setenv(SESSION_ENV, f"codex-{os.getpid()}-bbbbbb")
    state = load_session(git_repo)
    assert state is not None and state.agent == "codex"


def test_session_id_from_env_is_validated(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SESSION_ENV, "../../etc/passwd")
    assert session_path(git_repo).name == "session.json"  # unsafe id: legacy shared file
    monkeypatch.delenv(SESSION_ENV)
    assert session_path(git_repo).name == "session.json"  # sessions opened by older versions
    assert session_path(git_repo, "codex-1-abcdef").parent.name == "sessions"
    monkeypatch.setenv(SESSION_ENV, "codex-1-abcdef")
    assert session_path(git_repo, LEGACY_SESSION).name == "session.json"  # explicit


def test_other_live_sessions_lists_open_ones_and_removes_crashed(git_repo: Path) -> None:
    import os

    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    live = f"codex-{os.getpid()}-aaaaaa"  # this test process: alive
    dead = "claude_code-999999999-bbbbbb"  # no such process: a crashed session
    mine = f"claude_code-{os.getpid()}-cccccc"
    for sid in (live, dead, mine):
        save_session(git_repo, state, sid)
    assert other_live_sessions(git_repo, mine) == ["codex"]
    assert not session_path(git_repo, dead).exists()
    end_session(git_repo, live)
    assert other_live_sessions(git_repo, mine) == []


def test_end_session_keeps_a_fallback_file_owned_by_an_older_session(git_repo: Path) -> None:
    legacy = session_path(git_repo, LEGACY_SESSION)
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    save_session(git_repo, state, LEGACY_SESSION)  # written by a 0.2 session: no owner file
    end_session(git_repo, "claude_code-1-aaaaaa")
    assert legacy.exists()  # that session still relies on it
    claim_legacy_session(git_repo, state, "claude_code-1-aaaaaa")
    end_session(git_repo, "codex-2-bbbbbb")
    assert legacy.exists()  # another session's end leaves it alone
    end_session(git_repo, "claude_code-1-aaaaaa")
    assert not legacy.exists() and not (git_repo / ".codebaton" / "session.owner").exists()
    assert not list((git_repo / ".codebaton").rglob("*.tmp"))


def test_load_session_ignores_keys_from_newer_versions(git_repo: Path) -> None:
    data = {"agent": "codex", "cap": 50, "warn_margin": 5, "next_agent": None, "future": 1}
    session_path(git_repo, LEGACY_SESSION).parent.mkdir(parents=True, exist_ok=True)
    session_path(git_repo, LEGACY_SESSION).write_text(json.dumps(data), encoding="utf-8")
    state = load_session(git_repo, LEGACY_SESSION)
    assert state is not None and state.agent == "codex"


def test_odd_pids_in_session_names_never_crash(git_repo: Path) -> None:
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    for sid in ("codex-0-aaaaaa", f"codex-{10**30}-bbbbbb"):
        save_session(git_repo, state, sid)
    assert other_live_sessions(git_repo) == []  # zero / oversized pids count as gone
    assert not list((git_repo / ".codebaton" / "sessions").glob("*.json"))


def test_fallback_file_of_a_crashed_session_is_removed(git_repo: Path) -> None:
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    claim_legacy_session(git_repo, state, "codex-999999999-aaaaaa")  # its process is gone
    other_live_sessions(git_repo)
    assert not session_path(git_repo, LEGACY_SESSION).exists()
    assert not (git_repo / ".codebaton" / "session.owner").exists()


def test_statusline_names_the_weekly_limit(git_repo: Path) -> None:
    claude_session(git_repo)
    out = statusline(git_repo, status_json(20, week=61), UsageCache(git_repo / "c.json"))
    assert out.endswith(f"{RED}⚠ weekly limit: /exit → Codex{RESET}")
    both = statusline(git_repo, status_json(70, week=61), UsageCache(git_repo / "c.json"))
    assert f"{RED}⚠ 5h and weekly limits: /exit → Codex{RESET}" in both


def test_checkpoints_pause_while_another_session_is_open(git_repo: Path) -> None:
    import os

    from codebaton.hooks import guarded_checkpoint

    (git_repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=git_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "ignore"], cwd=git_repo, check=True)
    HandoffStore(git_repo).save_baseline()
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    other = f"codex-{os.getpid()}-aaaaaa"  # a live session
    save_session(git_repo, state, other)
    msg = "chore(codebaton): checkpoint (claude_code)"
    (git_repo / "shared.txt").write_text("x", encoding="utf-8")
    assert guarded_checkpoint(git_repo, msg, "claude_code-1-me") is None  # paused
    end_session(git_repo, other)
    assert guarded_checkpoint(git_repo, msg, "claude_code-1-me") is None  # resumes, commits nothing
    assert not any(m.startswith("chore(codebaton): checkpoint") for m in git_log(git_repo))
    (git_repo / "mine.txt").write_text("y", encoding="utf-8")
    assert guarded_checkpoint(git_repo, msg, "claude_code-1-me")  # back to normal
    files = subprocess.run(
        ["git", "show", "--name-only", "--format="], cwd=git_repo, capture_output=True, text=True
    ).stdout.split()
    assert files == ["mine.txt"]  # the shared period's edit is left for the user


def test_without_a_session_id_checkpoints_work_as_before(git_repo: Path) -> None:
    import os

    from codebaton.hooks import guarded_checkpoint

    (git_repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
    HandoffStore(git_repo).save_baseline()
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    save_session(git_repo, state, f"codex-{os.getpid()}-aaaaaa")  # maybe our own file
    (git_repo / "a.txt").write_text("x", encoding="utf-8")
    assert guarded_checkpoint(git_repo, "chore(codebaton): checkpoint (codex)")


def test_files_that_are_not_codebaton_sessions_are_ignored(git_repo: Path) -> None:
    state = SessionState(agent="codex", cap=50, warn_margin=5, next_agent=None)
    save_session(git_repo, state, "handmade")
    assert other_live_sessions(git_repo) == []


def test_statusline_says_when_checkpoints_are_paused(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    claude = SessionState(agent="claude_code", cap=50, warn_margin=5, next_agent="codex")
    save_session(git_repo, claude, "claude_code-1-aaaaaa")
    save_session(git_repo, claude, f"codex-{os.getpid()}-bbbbbb")  # another live session
    monkeypatch.setenv(SESSION_ENV, "claude_code-1-aaaaaa")
    out = statusline(git_repo, status_json(20), UsageCache(git_repo / "c.json"))
    assert out.endswith(" · checkpoints paused (2 sessions)")
