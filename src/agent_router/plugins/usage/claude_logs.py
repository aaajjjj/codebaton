"""Read Claude Code usage from its local session logs.

Location: ``~/.claude/projects/<escaped-cwd>/<session-id>.jsonl`` (override with
``usage.path``). Lines with ``"type": "assistant"`` carry ``timestamp`` (ISO 8601, UTC)
and ``message.usage`` with ``input_tokens``, ``output_tokens``,
``cache_creation_input_tokens`` and ``cache_read_input_tokens``.

The logs hold token counts only, not percent of the subscription window. So percent is
``tokens in the last window_hours / usage.token_budget``. Without a token_budget this
reader returns None and the budget manager uses the manual counter instead.
Cache reads are excluded: they are cheap and would swamp the count.
The same message can appear on several lines (streamed chunks); we de-duplicate by
``message.id`` + ``requestId``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from agent_router.plugins.base import UsageReading

DEFAULT_PATH = Path.home() / ".claude" / "projects"
COUNTED_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens")


class ClaudeLogsReader:
    def __init__(
        self,
        path: Path | None = None,
        token_budget: int | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.path = path or DEFAULT_PATH
        self.token_budget = token_budget
        self.now = now

    def tokens_in_window(self, window_hours: float) -> int:
        cutoff = self.now() - window_hours * 3600
        seen: set[str] = set()
        total = 0
        for file in self.path.rglob("*.jsonl"):
            try:
                if file.stat().st_mtime < cutoff:
                    continue
                lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if '"assistant"' not in line or '"usage"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict) or entry.get("type") != "assistant":
                    continue
                ts = _parse_ts(entry.get("timestamp"))
                if ts is None or ts < cutoff:
                    continue
                message = entry.get("message") or {}
                usage = message.get("usage") if isinstance(message, dict) else None
                if not isinstance(usage, dict):
                    continue
                key = f"{message.get('id')}:{entry.get('requestId')}"
                if key in seen:
                    continue
                seen.add(key)
                total += sum(int(usage.get(f) or 0) for f in COUNTED_FIELDS)
        return total

    def used(self, window_hours: float) -> UsageReading:
        if not self.path.exists():
            return UsageReading(None, "claude_logs", f"no Claude logs at {self.path}")
        tokens = self.tokens_in_window(window_hours)
        if not self.token_budget:
            return UsageReading(
                None,
                "claude_logs",
                f"{tokens:,} tokens in last {window_hours:g}h; set usage.token_budget for a %",
            )
        percent = min(100.0, 100.0 * tokens / self.token_budget)
        return UsageReading(
            percent, "claude_logs", f"{tokens:,}/{self.token_budget:,} tokens in {window_hours:g}h"
        )


def _parse_ts(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
