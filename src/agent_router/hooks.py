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

Each command reads ``.agent_router/session.json``, written by the router when it opens the
session, so hooks stay fast (no config parsing) and know the agent, threshold and next agent.
Hooks must never break the agent's session: every failure is swallowed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agent_router.core.audit import AuditLog
from agent_router.core.handoff import HandoffStore
from agent_router.core.usage_cache import UsageCache
from agent_router.plugins.base import UsageWindow
from agent_router.plugins.usage.cached import CachedUsageReader
from agent_router.plugins.usage.codex_logs import CodexLogsReader

SESSION_FILE = "session.json"
LABELS = {"claude_code": "Claude", "codex": "Codex", "ollama": "Ollama"}

WRAP_UP_REASON = (
    "agent-router: you are close to your usage threshold and another agent may take over "
    "after this. Before stopping, bring HANDOFF.md fully up to date (## Goal, ## Done, "
    "## Next, ## Open questions) so a different agent can continue without asking, and "
    "append one line to decisions.log. Then stop."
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


def label(name: str | None) -> str:
    return LABELS.get(name or "", name or "none")


def session_path(repo: Path) -> Path:
    return repo / ".agent_router" / SESSION_FILE


def save_session(repo: Path, state: SessionState) -> None:
    path = session_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(state)), encoding="utf-8")


def load_session(repo: Path) -> SessionState | None:
    try:
        data = json.loads(session_path(repo).read_text(encoding="utf-8"))
        return SessionState(**data)
    except (OSError, ValueError, TypeError):
        return None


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
        return "agent-router"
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
    if not windows:
        return f"router · {label(state.agent)} usage n/a / {state.cap:.0f}%"
    five = windows.get("short")
    week = windows.get("long")
    percent = max(w.percent for w in windows.values())
    parts = [f"router · {label(state.agent)}"]
    if five:
        parts.append(f"5h {five.percent:.0f}%")
    if week:
        parts.append(f"wk {week.percent:.0f}%")
    text = " · ".join(parts) + f" / {state.cap:.0f}%"
    if percent >= state.cap:
        target = label(state.next_agent) if state.next_agent else "the next agent"
        text += f" · ⚠ over threshold: /exit to continue in {target}"
    elif percent >= state.cap - state.warn_margin:
        text += " · near threshold"
    elif state.next_agent:
        text += f" · next: {label(state.next_agent)}"
    return text


# -- Claude Stop hook -----------------------------------------------------------------------


def claude_stop(repo: Path, raw: str, cache: UsageCache | None = None) -> dict[str, Any]:
    state = load_session(repo)
    if state is None:
        return {}
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    audit = AuditLog(repo / ".agent_router" / "audit.jsonl")
    if state.git_checkpoint:
        sha = HandoffStore(repo).checkpoint_turn(f"chore(agent-router): checkpoint ({state.agent})")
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
        out = {"decision": "block", "reason": WRAP_UP_REASON}
    if reading.percent >= state.cap:
        target = label(state.next_agent) if state.next_agent else "another agent"
        out["systemMessage"] = (
            f"agent-router: {label(state.agent)} is at {reading.percent:.0f}% of its "
            f"{state.cap:.0f}% threshold. Type /exit to continue in {target}."
        )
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
            'display notification (item 1 of argv) with title "agent-router"',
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
    audit = AuditLog(repo / ".agent_router" / "audit.jsonl")
    if state.git_checkpoint:
        sha = HandoffStore(repo).checkpoint_turn(f"chore(agent-router): checkpoint ({state.agent})")
        if sha:
            audit.record("checkpoint", provider=state.agent, commit=sha)
    if state.agent == "ollama":
        return  # local model: no usage limits to watch
    reading = (reader or CodexLogsReader()).used(5)
    if reading.percent is None:
        return
    target = label(state.next_agent) if state.next_agent else "another agent"
    if reading.percent >= state.cap and not state.over_notified:
        state.over_notified = state.warned = True
        save_session(repo, state)
        notify(
            f"Codex is at {reading.percent:.0f}% of its {state.cap:.0f}% threshold. Ask it to "
            f"update HANDOFF.md, then /exit to continue in {target}."
        )
    elif reading.percent >= state.cap - state.warn_margin and not state.warned:
        state.warned = True
        save_session(repo, state)
        notify(
            f"Codex is near its threshold ({reading.percent:.0f}% / {state.cap:.0f}%). "
            "Good moment to ask it to update HANDOFF.md."
        )


# -- entry point --------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        print(
            "usage: python -m agent_router.hooks <statusline|claude-stop|codex-notify> <repo>",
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
