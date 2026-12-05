"""Live usage monitor: every agent's usage windows, thresholds and reset countdowns.

Data sources (no network calls, no tokens):
- Claude Code: the usage cache, written by the session status line on every refresh and by
  ``codebaton status --refresh``.
- Codex: the newest ``token_count`` event in ``~/.codex/sessions``.
A window whose reset time has passed is shown as 0%.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime

from codebaton.config import RouterConfig
from codebaton.core.usage_cache import UsageCache
from codebaton.plugins.base import UsageWindow
from codebaton.plugins.usage.codex_logs import CodexLogsReader

WINDOW_LABELS = {"short": "5h", "long": "week"}
BAR_WIDTH = 20


@dataclass(frozen=True)
class WindowRow:
    provider: str
    window: str  # "5h" or "week"
    percent: float
    threshold: float
    resets_at: float | None
    updated_at: float | None  # when the provider last reported this number


def _rows(
    provider: str,
    threshold: float,
    windows: dict[str, UsageWindow],
    updated_at: float | None,
    now: float,
) -> list[WindowRow]:
    rows = []
    for key in ("short", "long"):
        win = windows.get(key)
        if win is None:
            continue
        expired = win.resets_at is not None and win.resets_at <= now
        rows.append(
            WindowRow(
                provider,
                WINDOW_LABELS[key],
                0.0 if expired else win.percent,
                threshold,
                None if expired else win.resets_at,
                updated_at,
            )
        )
    return rows


def _parse_ts(value: str) -> float | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def collect(
    config: RouterConfig,
    cache: UsageCache | None = None,
    codex: CodexLogsReader | None = None,
    now: float | None = None,
) -> list[WindowRow]:
    """Usage rows for every configured provider that has reported numbers."""
    now = time.time() if now is None else now
    rows: list[WindowRow] = []
    for provider in config.providers:
        kind = provider.adapter_name
        if kind == "claude_code":
            entry = (cache or UsageCache()).load(provider.name)
            if entry:
                rows += _rows(provider.name, provider.cap_percent, entry[1], entry[0], now)
        elif kind == "codex":
            found = (codex or CodexLogsReader()).windows()
            if found:
                rows += _rows(
                    provider.name, provider.cap_percent, found[1], _parse_ts(found[0]), now
                )
    return rows


def _duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def _bar(percent: float, threshold: float) -> str:
    filled = round(min(percent, 100) / 100 * BAR_WIDTH)
    mark = min(BAR_WIDTH - 1, round(threshold / 100 * BAR_WIDTH))
    cells = ["█" if i < filled else "░" for i in range(BAR_WIDTH)]
    if mark >= filled:
        cells[mark] = "│"  # where the threshold sits
    return "".join(cells)


def render(rows: list[WindowRow], now: float | None = None) -> str:
    now = time.time() if now is None else now
    if not rows:
        return (
            "No usage reported yet. Open a session with `codebaton`, or run\n"
            "`codebaton status --refresh` for Claude. Codex numbers appear after its first reply."
        )
    lines = [f"{'agent':<13}{'window':<7}{'usage':<{BAR_WIDTH + 2}}{'used':>6}  status"]
    for r in rows:
        state = "over threshold" if r.percent >= r.threshold else "ok"
        reset = f"resets in {_duration(r.resets_at - now)}" if r.resets_at else ""
        age = f"updated {_duration(now - r.updated_at)} ago" if r.updated_at else ""
        extra = ", ".join(x for x in (reset, age) if x)
        lines.append(
            f"{r.provider:<13}{r.window:<7}{_bar(r.percent, r.threshold)}  {r.percent:>4.0f}%  "
            f"{state} (threshold {r.threshold:.0f}%)  {extra}"
        )
    lines.append("")
    lines.append("│ marks the threshold. Claude refreshes while a Claude session is open.")
    return "\n".join(lines)


def to_json(rows: list[WindowRow]) -> str:
    return json.dumps([asdict(r) for r in rows], indent=2)
