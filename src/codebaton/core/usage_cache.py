"""Per-user cache of provider-reported usage percentages.

Usage is account-wide (not per repo), so the cache lives in ``~/.codebaton/``
(override with ``CODEBATON_HOME``). Adapters return the usage a provider reports with
each reply; the router saves it here and usage readers read it back.

Claude Code reports usage in its ``-p --output-format stream-json`` output as a
``rate_limit_event`` whose ``rate_limit_info.unifiedWindows`` holds ``five_hour`` and
``seven_day`` entries with ``utilization`` (0..1) and ``resetsAt`` (epoch seconds). Verified
against Claude Code 2.1.334. These are the same numbers ``/usage`` shows.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from codebaton.plugins.base import UsageWindow

LEGACY_HOME = ".agent_router"  # name before the project was renamed to codebaton


def router_home() -> Path:
    if "CODEBATON_HOME" in os.environ:
        return Path(os.environ["CODEBATON_HOME"])
    home = Path.home() / ".codebaton"
    legacy = Path.home() / LEGACY_HOME
    if not home.exists() and legacy.is_dir():
        try:
            legacy.rename(home)  # one-time move of the usage cache and model estimates
        except OSError:
            return legacy
    return home


def default_cache_path() -> Path:
    return router_home() / "usage_cache.json"


class UsageCache:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_cache_path()

    def _load(self) -> dict[str, dict[str, object]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, provider: str, windows: dict[str, UsageWindow]) -> None:
        if not windows:
            return
        data = self._load()
        data[provider] = {
            "updated_at": time.time(),
            "windows": {
                k: {"percent": w.percent, "resets_at": w.resets_at} for k, w in windows.items()
            },
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def load(self, provider: str) -> tuple[float, dict[str, UsageWindow]] | None:
        """Return (updated_at, windows) for a provider, or None if never recorded."""
        entry = self._load().get(provider)
        if not isinstance(entry, dict):
            return None
        raw = entry.get("windows")
        if not isinstance(raw, dict):
            return None
        windows: dict[str, UsageWindow] = {}
        for key, value in raw.items():
            if isinstance(value, dict) and isinstance(value.get("percent"), int | float):
                resets = value.get("resets_at")
                windows[key] = UsageWindow(
                    float(value["percent"]),
                    float(resets) if isinstance(resets, int | float) else None,
                )
        updated = entry.get("updated_at")
        return (float(updated) if isinstance(updated, int | float) else 0.0), windows


def claude_windows_from_event(info: object) -> dict[str, UsageWindow]:
    """Parse ``rate_limit_info`` from a Claude ``rate_limit_event`` into usage windows."""
    if not isinstance(info, dict):
        return {}
    unified = info.get("unifiedWindows")
    if not isinstance(unified, dict):
        return {}
    out: dict[str, UsageWindow] = {}
    for src, dst in (("five_hour", "short"), ("seven_day", "long")):
        win = unified.get(src)
        if isinstance(win, dict) and isinstance(win.get("utilization"), int | float):
            resets = win.get("resetsAt")
            out[dst] = UsageWindow(
                round(float(win["utilization"]) * 100, 1),
                float(resets) if isinstance(resets, int | float) else None,
            )
    return out
