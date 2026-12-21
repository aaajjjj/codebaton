"""Read Codex usage from its local session logs.

Location: ``~/.codex/sessions/YYYY/MM/DD/rollout-<timestamp>-<id>.jsonl`` (override with
``usage.path``). Each ``{"type": "event_msg", "payload": {"type": "token_count", ...}}``
line carries ``payload.rate_limits.primary`` (short window, e.g. 300 min) and
``.secondary`` (weekly, 10080 min), each with ``used_percent`` and ``resets_at`` (epoch s).
These are the server's own numbers, so no estimation is needed. The newest event wins;
a window whose ``resets_at`` has passed counts as 0%.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from codebaton.plugins.base import UsageReading, UsageWindow

DEFAULT_PATH = Path.home() / ".codex" / "sessions"


class CodexLogsReader:
    def __init__(
        self,
        path: Path | None = None,
        window: Literal["short", "long", "max"] = "max",
        now: Callable[[], float] = time.time,
        max_files: int = 20,
    ) -> None:
        self.path = path or DEFAULT_PATH
        self.window = window
        self.now = now
        self.max_files = max_files

    def _latest(self) -> tuple[str, dict[str, Any]] | None:
        if not self.path.exists():
            return None
        files = sorted(
            self.path.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        latest: tuple[str, dict[str, Any]] | None = None
        for file in files[: self.max_files]:
            found = _last_rate_limits(file)
            if found and (latest is None or found[0] > latest[0]):
                latest = found
        return latest

    def windows(self) -> tuple[str, dict[str, UsageWindow]] | None:
        """(timestamp of the event, {"short"/"long": window}) from the newest Codex log."""
        latest = self._latest()
        if latest is None:
            return None
        out: dict[str, UsageWindow] = {}
        for src, key in (("primary", "short"), ("secondary", "long")):
            win = latest[1].get(src)
            if not isinstance(win, dict) or win.get("used_percent") is None:
                continue
            resets = win.get("resets_at")
            out[key] = UsageWindow(
                float(win["used_percent"]),
                float(resets) if isinstance(resets, int | float) else None,
            )
        return latest[0], out

    def used(self, window_hours: float) -> UsageReading:
        # window_hours is unused: Codex reports its own windows.
        if not self.path.exists():
            return UsageReading(None, "codex_logs", f"no Codex session logs at {self.path}")
        latest = self._latest()
        if latest is None:
            return UsageReading(None, "codex_logs", "no rate_limits events in recent sessions")
        limits = latest[1]
        now = self.now()
        values: dict[str, float] = {}
        for src, key in (("primary", "short"), ("secondary", "long")):
            win = limits.get(src)
            if not isinstance(win, dict) or win.get("used_percent") is None:
                continue
            resets = win.get("resets_at")
            expired = isinstance(resets, int | float) and resets <= now
            values[key] = 0.0 if expired else float(win["used_percent"])
        if not values:
            return UsageReading(None, "codex_logs", "rate_limits event had no used_percent")
        if self.window == "max":
            percent = max(values.values())
        elif self.window in values:
            percent = values[self.window]
        else:
            return UsageReading(None, "codex_logs", f"no {self.window} window in logs")
        names = {"short": "5h", "long": "week"}
        detail = ", ".join(f"{names[k]} {v:.0f}%" for k, v in values.items())
        return UsageReading(percent, "codex_logs", detail, dict(values))


def _last_rate_limits(file: Path) -> tuple[str, dict[str, Any]] | None:
    result: tuple[str, dict[str, Any]] | None = None
    try:
        with file.open(encoding="utf-8") as fh:
            for line in fh:
                if '"rate_limits"' not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload") if isinstance(event, dict) else None
                if not isinstance(payload, dict) or payload.get("type") != "token_count":
                    continue
                limits = payload.get("rate_limits")
                # Some events carry an empty rate_limits block; only keep ones with numbers.
                if isinstance(limits, dict) and any(
                    isinstance(limits.get(k), dict) and limits[k].get("used_percent") is not None
                    for k in ("primary", "secondary")
                ):
                    result = (str(event.get("timestamp", "")), limits)
    except OSError:
        return None
    return result
