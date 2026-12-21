"""Usage reader backed by the per-user usage cache (real provider-reported percentages).

Used for Claude Code: its replies carry the account's five-hour and weekly utilization, which
the router stores after every call. Until the first call there is nothing cached, and the
budget manager falls back to the manual counter (``codebaton status --refresh`` makes one
tiny call to fetch real numbers).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Literal

from codebaton.core.usage_cache import UsageCache
from codebaton.plugins.base import UsageReading

Window = Literal["short", "long", "max"]


class CachedUsageReader:
    def __init__(
        self,
        provider: str,
        cache: UsageCache | None = None,
        window: Window = "max",
        now: Callable[[], float] = time.time,
    ) -> None:
        self.provider = provider
        self.cache = cache or UsageCache()
        self.window = window
        self.now = now

    def used(self, window_hours: float) -> UsageReading:
        entry = self.cache.load(self.provider)
        if entry is None or not entry[1]:
            return UsageReading(None, "reported", "no usage reported yet (updates after a reply)")
        _, windows = entry
        now = self.now()
        values = {
            k: (0.0 if w.resets_at is not None and w.resets_at <= now else w.percent)
            for k, w in windows.items()
        }
        if self.window == "max":
            percent = max(values.values())
        elif self.window in values:
            percent = values[self.window]
        else:
            return UsageReading(None, "reported", f"no {self.window} window reported")
        names = {"short": "5h", "long": "week"}
        detail = ", ".join(f"{names.get(k, k)} {v:.0f}%" for k, v in sorted(values.items()))
        return UsageReading(percent, "reported", detail, dict(values))
