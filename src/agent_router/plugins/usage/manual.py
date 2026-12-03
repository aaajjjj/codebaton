"""Manual budget counter: the fallback when a provider's logs cannot be read.

Counts runs the router itself started per provider, in a rolling window, and reports
``runs / runs_per_window`` as percent. Stored in ``.agent_router/manual_budget.json``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

from agent_router.plugins.base import UsageReading


class ManualCounter:
    def __init__(
        self,
        state_file: Path,
        provider: str,
        runs_per_window: int,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.state_file = state_file
        self.provider = provider
        self.runs_per_window = max(1, runs_per_window)
        self.now = now

    def _load(self) -> dict[str, list[float]]:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def record_run(self) -> None:
        data = self._load()
        data.setdefault(self.provider, []).append(self.now())
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(data), encoding="utf-8")

    def used(self, window_hours: float) -> UsageReading:
        cutoff = self.now() - window_hours * 3600
        runs = [t for t in self._load().get(self.provider, []) if t >= cutoff]
        percent = min(100.0, 100.0 * len(runs) / self.runs_per_window)
        return UsageReading(
            percent, "manual", f"{len(runs)}/{self.runs_per_window} runs in {window_hours:g}h"
        )
