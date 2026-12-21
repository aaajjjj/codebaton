"""Budget manager: percent used per provider, with manual fallback and exhaustion marks."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from codebaton.config import ProviderConfig
from codebaton.core.usage_cache import UsageCache
from codebaton.plugins.base import UsageReader, UsageReading, UsageWindow
from codebaton.plugins.usage.manual import ManualCounter


@dataclass(frozen=True)
class ProviderUsage:
    name: str
    percent: float
    cap_percent: float
    source: str
    note: str
    exhausted: bool
    windows: dict[str, float] = field(default_factory=dict)  # percent per window, if known

    @property
    def under_cap(self) -> bool:
        return not self.exhausted and self.percent < self.cap_percent


class BudgetManager:
    def __init__(
        self,
        providers: list[ProviderConfig],
        readers: Mapping[str, UsageReader | None],
        state_dir: Path,
        now: Callable[[], float] = time.time,
        usage_cache: UsageCache | None = None,
    ) -> None:
        self.providers = {p.name: p for p in providers}
        self.readers = readers
        self.state_dir = state_dir
        self.now = now
        self.usage_cache = usage_cache

    @property
    def _exhausted_file(self) -> Path:
        return self.state_dir / "exhausted.json"

    def _manual(self, provider: ProviderConfig) -> ManualCounter:
        return ManualCounter(
            self.state_dir / "manual_budget.json",
            provider.name,
            provider.usage.manual_runs_per_window,
            now=self.now,
        )

    def _load_exhausted(self) -> dict[str, float]:
        try:
            data = json.loads(self._exhausted_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return {k: float(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def mark_exhausted(self, name: str) -> float:
        """Mark a provider exhausted for one usage window. Returns the expiry time."""
        until = self.now() + self.providers[name].usage.window_hours * 3600
        data = self._load_exhausted()
        data[name] = until
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._exhausted_file.write_text(json.dumps(data), encoding="utf-8")
        return until

    def is_exhausted(self, name: str) -> bool:
        return self._load_exhausted().get(name, 0.0) > self.now()

    def record_run(self, name: str) -> None:
        self._manual(self.providers[name]).record_run()

    def record_usage(self, name: str, windows: dict[str, UsageWindow]) -> None:
        """Save usage a provider reported with a reply, so the next reading is real."""
        if not windows:
            return
        # Write where this provider's reader looks (its own cache), else the shared one.
        cache = getattr(self.readers.get(name), "cache", None)
        target = cache if isinstance(cache, UsageCache) else self.usage_cache
        if target is not None:
            target.save(name, windows)

    def usage(self, name: str) -> ProviderUsage:
        provider = self.providers[name]
        reader = self.readers.get(name)
        reading: UsageReading | None = None
        if reader is not None:
            try:
                reading = reader.used(provider.usage.window_hours)
            except Exception as exc:  # a broken reader must never stop routing
                reading = UsageReading(None, "error", f"usage reader failed: {exc}")
        note = ""
        if reading is None or reading.percent is None:
            why = reading.note if reading else "no usage reader for this provider"
            fallback = self._manual(provider).used(provider.usage.window_hours)
            note = f"manual fallback ({why}); {fallback.note}"
            reading = UsageReading(fallback.percent, "manual", note)
        exhausted = self.is_exhausted(name)
        return ProviderUsage(
            name=name,
            percent=100.0 if exhausted else float(reading.percent or 0.0),
            cap_percent=provider.cap_percent,
            source=reading.source,
            note=("rate-limited: exhausted until window resets; " if exhausted else "")
            + reading.note,
            exhausted=exhausted,
            windows=dict(reading.windows),
        )

    def all_usage(self) -> list[ProviderUsage]:
        return [self.usage(name) for name in self.providers]
