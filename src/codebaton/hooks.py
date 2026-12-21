"""Hooks the router installs into a native agent session (for that session only).

The router opens the real Claude Code / Codex CLI and stays out of the conversation. These
small commands run inside the session, so routing still works:

``statusline`` (Claude Code ``statusLine``)
    Claude pipes session JSON on stdin, including ``rate_limits.five_hour`` /
    ``rate_limits.seven_day`` with ``used_percentage`` (0-100) and ``resets_at`` (Unix epoch
    seconds); verified against Claude Code 2.1.334. We save it to the usage cache and print
    one line: usage vs threshold and what happens next.

``claude-stop`` (Claude Code ``Stop`` hook, after every reply)
    Git checkpoint if files changed. Near the threshold, once per session, returns
    ``{"decision": "block", "reason": ...}`` so Claude brings HANDOFF.md up to date before
    stopping (guarded by ``stop_hook_active`` so it cannot loop). Over the threshold, adds a
    ``systemMessage`` telling the user to /exit and continue in the next agent.

``codex-notify`` (Codex ``notify`` program, after every turn; JSON is the last argv item)
    Git checkpoint, then reads Codex's usage from its logs and, near/over the threshold,
    shows a desktop notification (Codex has no way to inject text into its own UI).

Each command reads its session's state file, written by the router when it opens the
session, so hooks know the agent, threshold and next agent. Every session has its own file,
``.codebaton/sessions/<id>.json``; the id reaches the hooks through the ``CODEBATON_SESSION``
environment variable, which the agent passes on to the commands it runs. Without it (a
session opened by codebaton 0.1/0.2), the shared ``.codebaton/session.json`` is used.
When the settings file changes during a session, the threshold is re-read from it (only
then, so hooks stay fast).
Hooks must never break the agent's session: every failure is swallowed.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from codebaton.core.audit import AuditLog
from codebaton.core.handoff import HandoffStore
from codebaton.core.paths import ProjectFiles
from codebaton.core.usage_cache import UsageCache
from codebaton.plugins.base import UsageWindow
from codebaton.plugins.usage.cached import CachedUsageReader
from codebaton.plugins.usage.codex_logs import CodexLogsReader

SESSION_FILE = "session.json"  # used only by sessions opened before per-session state
SESSIONS_DIR = "sessions"
LEGACY_SESSION = "legacy"  # pass as session_id to address the shared session.json explicitly
LEGACY_OWNER_FILE = "session.owner"  # which session wrote session.json last (kept out of it,
# so sessions opened by older versions can still load that file)
SESSION_ENV = "CODEBATON_SESSION"
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RED, YELLOW, RESET = "\033[1;31m", "\033[33m", "\033[0m"
LABELS = {"claude_code": "Claude", "codex": "Codex", "ollama": "Ollama"}


def wrap_up_reason(repo: Path) -> str:
    store = HandoffStore(repo)
    return (
        "codebaton: you are close to your usage threshold and another agent may take over "
        f"after this. Before stopping, bring {store.handoff_name} fully up to date (## Goal, "
        "## Done, ## Next, ## Open questions) so a different agent can continue without "
        f"asking, and append one line to {store.decisions_name}. Then stop."
    )


@dataclass
class SessionState:
    agent: str
    cap: float
    warn_margin: float
    next_agent: str | None
    git_checkpoint: bool = True
    warned: bool = False  # handoff already requested this session
    over_notified: bool = False  # "over threshold" already announced (Codex)
    config_mtime: float | None = None  # settings file version the threshold was read from


WINDOW_NAMES = {"short": "5-hour", "long": "weekly"}
SHORT_WINDOW_NAMES = {"short": "5h", "long": "weekly"}


def limit_names(percents: dict[str, float], cap: float, short: bool = False) -> str:
    """Which limit is past ``cap``: '5-hour limit', 'weekly limit' or both."""
    names = SHORT_WINDOW_NAMES if short else WINDOW_NAMES
    over = [names[k] for k in ("short", "long") if percents.get(k, -1.0) >= cap]
    if not over:
        return ""
    return " and ".join(over) + (" limits" if len(over) > 1 else " limit")


def over_windows(windows: dict[str, UsageWindow], cap: float, short: bool = False) -> str:
    return limit_names({k: w.percent for k, w in windows.items()}, cap, short)


def label(name: str | None) -> str:
    return LABELS.get(name or "", name or "none")


def new_session_id(agent: str) -> str:
    """Unique per launch; starts with the agent and the codebaton process id."""
    return f"{agent}-{os.getpid()}-{secrets.token_hex(3)}"


def current_session_id() -> str | None:
    value = os.environ.get(SESSION_ENV, "")
    return value if _SESSION_ID.match(value) else None


def session_path(repo: Path, session_id: str | None = None) -> Path:
    """This session's state file; the shared legacy file when no id is known."""
    if session_id == LEGACY_SESSION:
        return repo / ".codebaton" / SESSION_FILE
    sid = session_id or current_session_id()
    if sid and _SESSION_ID.match(sid):
        return repo / ".codebaton" / SESSIONS_DIR / f"{sid}.json"
    return repo / ".codebaton" / SESSION_FILE


def save_session(repo: Path, state: SessionState, session_id: str | None = None) -> None:
    path = session_path(repo, session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")  # per process: sessions may race
    try:
        tmp.write_text(json.dumps(asdict(state)), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def load_session(repo: Path, session_id: str | None = None) -> SessionState | None:
    try:
        data = json.loads(session_path(repo, session_id).read_text(encoding="utf-8"))
        known = SessionState.__dataclass_fields__
        state = SessionState(**{k: v for k, v in data.items() if k in known})  # newer keys ok
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return refresh_threshold(repo, state, session_id)


def end_session(repo: Path, session_id: str) -> None:
    """Remove a finished session's state file, and the shared fallback file if this session
    wrote it last (a session opened by an older version owns it otherwise and still needs it)."""
    session_path(repo, session_id).unlink(missing_ok=True)
    owner_file = repo / ".codebaton" / LEGACY_OWNER_FILE
    try:
        owner = owner_file.read_text(encoding="utf-8").strip()
    except OSError:
        return
    if owner == session_id:
        session_path(repo, LEGACY_SESSION).unlink(missing_ok=True)
        owner_file.unlink(missing_ok=True)


PAUSED_FLAG = "checkpoints_paused"


def guarded_checkpoint(repo: Path, message: str, session_id: str | None = None) -> str | None:
    """Checkpoint, unless another codebaton session is open in this repo: git can't tell
    which agent changed a file, so committing then could put one agent's edits under the
    other's name. Edits made while two sessions were open are left uncommitted for the user
    to review: when the pause ends, the baseline moves past them instead of committing them.
    Without a session id (hooks of a session opened by an older version), checkpoints work
    as before rather than mistaking the session's own file for another session."""
    store = HandoffStore(repo)
    flag = repo / ".codebaton" / PAUSED_FLAG
    sid = session_id or current_session_id()
    if sid and other_live_sessions(repo, sid):
        with contextlib.suppress(OSError):
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
        return None
    if flag.exists():
        store.save_baseline()  # leave the shared period's edits for the user to review
        flag.unlink(missing_ok=True)
        return None
    return store.checkpoint_turn(message)


def claim_legacy_session(repo: Path, state: SessionState, session_id: str) -> None:
    """Write the shared fallback file (for hooks without CODEBATON_SESSION) and record that
    this session wrote it, so only this session removes it when it ends."""
    # Owner first, then the state, both atomic: if two sessions start together, the owner
    # can only ever be the session whose state is in the file, or one about to replace it.
    owner_file = repo / ".codebaton" / LEGACY_OWNER_FILE
    owner_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = owner_file.with_name(f"{owner_file.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(session_id, encoding="utf-8")
        os.replace(tmp, owner_file)
    finally:
        tmp.unlink(missing_ok=True)
    save_session(repo, state, LEGACY_SESSION)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:  # 0 would address the whole process group
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:  # exists, owned by someone else
        return True
    except (OSError, OverflowError, ValueError):  # gone, or not a real pid
        return False
    return True


def other_live_sessions(repo: Path, session_id: str | None = None) -> list[str]:
    """Agents of other codebaton sessions still open in this repo (stale files are removed)."""
    folder = repo / ".codebaton" / SESSIONS_DIR
    agents: list[str] = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        sid = path.stem
        if sid == session_id:
            continue
        parts = sid.rsplit("-", 2)
        pid_text = parts[1] if len(parts) == 3 else ""
        if pid_text.isascii() and pid_text.isdigit() and not _pid_alive(int(pid_text)):
            path.unlink(missing_ok=True)  # its codebaton process is gone: a crashed session
            continue
        if not (pid_text.isascii() and pid_text.isdigit()):
            continue  # not a codebaton session id: ignore it
        agents.append(parts[0])
    _drop_orphaned_legacy(repo)
    return agents


def _drop_orphaned_legacy(repo: Path) -> None:
    """Remove the shared fallback file if the session that wrote it is gone (it crashed
    before it could clean up)."""
    owner_file = repo / ".codebaton" / LEGACY_OWNER_FILE
    try:
        owner = owner_file.read_text(encoding="utf-8").strip()
    except OSError:
        return
    parts = owner.rsplit("-", 2)
    pid_text = parts[1] if len(parts) == 3 else ""
    if pid_text.isascii() and pid_text.isdigit() and not _pid_alive(int(pid_text)):
        session_path(repo, LEGACY_SESSION).unlink(missing_ok=True)
        owner_file.unlink(missing_ok=True)


def refresh_threshold(
    repo: Path, state: SessionState, session_id: str | None = None
) -> SessionState:
    """Pick up threshold edits made while the session is open (org policy still applies)."""
    path = ProjectFiles(repo).config
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return state
    if mtime == state.config_mtime:
        return state
    try:
        from codebaton.config import apply_org_policy, load_org_policy, load_router_config

        config = load_router_config(path)
        found = load_org_policy()
        if found:
            config, _ = apply_org_policy(config, found[0])
    except Exception:  # a half-saved or invalid file: keep the last good threshold
        return state
    for provider in config.providers:
        if provider.name == state.agent:
            state.cap = provider.cap_percent
    state.warn_margin = config.warn_margin_percent
    state.config_mtime = mtime
    save_session(repo, state, session_id)
    return state


def _no_checkpoints(repo: Path, state: SessionState) -> bool:
    return state.git_checkpoint and not (repo / ".git").exists()


# -- status line ------------------------------------------------------------------------------


def _windows_from_statusline(data: dict[str, Any]) -> dict[str, UsageWindow]:
    limits = data.get("rate_limits")
    if not isinstance(limits, dict):
        return {}
    out: dict[str, UsageWindow] = {}
    for src, dst in (("five_hour", "short"), ("seven_day", "long")):
        win = limits.get(src)
        if isinstance(win, dict) and isinstance(win.get("used_percentage"), int | float):
            resets = win.get("resets_at")
            out[dst] = UsageWindow(
                float(win["used_percentage"]),
                float(resets) if isinstance(resets, int | float) else None,
            )
    return out


def statusline(repo: Path, raw: str, cache: UsageCache | None = None) -> str:
    state = load_session(repo)
    if state is None:
        return "codebaton"
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    windows = _windows_from_statusline(data if isinstance(data, dict) else {})
    cache = cache or UsageCache()
    if windows:
        cached = cache.load(state.agent)
        if cached is None or cached[1] != windows:  # avoid rewriting on every refresh
            cache.save(state.agent, windows)
    tail = " · no checkpoints" if _no_checkpoints(repo, state) else ""
    sid = current_session_id()
    if not tail and state.git_checkpoint and sid and other_live_sessions(repo, sid):
        tail = " · checkpoints paused (2 sessions)"
    if not windows:
        return f"codebaton · {label(state.agent)} usage n/a / {state.cap:.0f}%{tail}"
    five = windows.get("short")
    week = windows.get("long")
    percent = max(w.percent for w in windows.values())
    parts = [f"codebaton · {label(state.agent)}"]
    # Each window is shown against the threshold, so it's clear what 60% is compared with.
    if five:
        parts.append(f"5h {five.percent:.0f}%/{state.cap:.0f}%")
    if week:
        parts.append(f"wk {week.percent:.0f}%/{state.cap:.0f}%")
    text = " · ".join(parts)
    # Short on purpose: the action must still fit in a narrow terminal. Claude Code renders
    # ANSI colours in the status line: red over the threshold, yellow near it.
    if percent >= state.cap:
        which = over_windows(windows, state.cap, short=True) or "threshold"
        action = (
            f"⚠ {which}: /exit → {label(state.next_agent)}" if state.next_agent else (f"⚠ {which}")
        )
        text += f" · {RED}{action}{RESET}"
    elif percent >= state.cap - state.warn_margin:
        near = over_windows(windows, state.cap - state.warn_margin, short=True)
        near = near.removesuffix(" limits").removesuffix(" limit")
        text += f" · {YELLOW}{near + ' ' if near else ''}near threshold{RESET}"
    elif state.next_agent:
        text += f" · next: {label(state.next_agent)}"
    return text + tail


# -- Claude Stop hook -----------------------------------------------------------------------


def claude_stop(repo: Path, raw: str, cache: UsageCache | None = None) -> dict[str, Any]:
    state = load_session(repo)
    if state is None:
        return {}
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    audit = AuditLog(repo / ".codebaton" / "audit.jsonl")
    if state.git_checkpoint:
        sha = guarded_checkpoint(repo, f"chore(codebaton): checkpoint ({state.agent})")
        if sha:
            audit.record("checkpoint", provider=state.agent, commit=sha)
    reading = CachedUsageReader(state.agent, cache or UsageCache()).used(5)
    if reading.percent is None:
        return {}
    out: dict[str, Any] = {}
    already_continuing = isinstance(data, dict) and bool(data.get("stop_hook_active"))
    if (
        reading.percent >= state.cap - state.warn_margin
        and not state.warned
        and not already_continuing
    ):
        state.warned = True
        save_session(repo, state)
        audit.record("wrap_up", provider=state.agent, percent=reading.percent)
        out = {"decision": "block", "reason": wrap_up_reason(repo)}
    if reading.percent >= state.cap:
        which = limit_names(reading.windows, state.cap)  # from this same reading
        where = (
            f"{label(state.agent)} is over its threshold"
            f"{' on the ' + which if which else ''} "
            f"({reading.percent:.0f}% / {state.cap:.0f}%)"
        )
        if state.next_agent:
            out["systemMessage"] = (
                f"codebaton: {where}. Type /exit to switch to {label(state.next_agent)}; it "
                f"will pick up from {HandoffStore(repo).handoff_name}."
            )
        else:
            out["systemMessage"] = f"codebaton: {where}, and no other agent has room right now."
    return out


# -- Codex notify -----------------------------------------------------------------------------


def desktop_notify(message: str) -> None:
    """Best-effort macOS notification; silently does nothing elsewhere."""
    if sys.platform != "darwin":
        return
    subprocess.run(
        [
            "osascript",
            "-e",
            "on run argv",
            "-e",
            'display notification (item 1 of argv) with title "codebaton"',
            "-e",
            "end run",
            message,
        ],
        capture_output=True,
        check=False,
        timeout=5,
    )


def codex_notify(
    repo: Path,
    payload: str,
    reader: CodexLogsReader | None = None,
    notify: Any = desktop_notify,
) -> None:
    state = load_session(repo)
    if state is None:
        return
    try:
        event = json.loads(payload) if payload.strip() else {}
    except json.JSONDecodeError:
        event = {}
    if isinstance(event, dict) and event.get("type") not in {None, "agent-turn-complete"}:
        return
    audit = AuditLog(repo / ".codebaton" / "audit.jsonl")
    if state.git_checkpoint:
        sha = guarded_checkpoint(repo, f"chore(codebaton): checkpoint ({state.agent})")
        if sha:
            audit.record("checkpoint", provider=state.agent, commit=sha)
    if state.agent == "ollama":
        return  # local model: no usage limits to watch
    reading = (reader or CodexLogsReader()).used(5)
    if reading.percent is None:
        return
    target = label(state.next_agent) if state.next_agent else "another agent"
    handoff = HandoffStore(repo).handoff_name
    if reading.percent >= state.cap and not state.over_notified:
        state.over_notified = state.warned = True
        save_session(repo, state)
        notify(
            f"Codex is at {reading.percent:.0f}% of its {state.cap:.0f}% threshold. Ask it to "
            f"update {handoff}, then /exit to continue in {target}."
        )
    elif reading.percent >= state.cap - state.warn_margin and not state.warned:
        state.warned = True
        save_session(repo, state)
        notify(
            f"Codex is near its threshold ({reading.percent:.0f}% / {state.cap:.0f}%). "
            f"Good moment to ask it to update {handoff}."
        )


# -- entry point --------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        print(
            "usage: python -m codebaton.hooks <statusline|claude-stop|codex-notify> <repo>",
            file=sys.stderr,
        )
        return 2
    command, repo = args[0], Path(args[1])
    try:
        if command == "statusline":
            print(statusline(repo, sys.stdin.read()))
        elif command == "claude-stop":
            out = claude_stop(repo, sys.stdin.read())
            if out:
                print(json.dumps(out))
        elif command == "codex-notify":
            codex_notify(repo, args[2] if len(args) > 2 else "")
        else:
            return 2
    except Exception:  # a hook must never break the agent session
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
