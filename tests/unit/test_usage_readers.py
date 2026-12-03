from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_router.core.usage_cache import UsageCache, claude_windows_from_event
from agent_router.plugins.base import UsageWindow
from agent_router.plugins.usage.cached import CachedUsageReader
from agent_router.plugins.usage.codex_logs import CodexLogsReader
from tests.conftest import FIXTURES

CODEX = FIXTURES / "codex_sessions"


# --- Codex: percentages straight from its session logs -------------------------------------


def test_codex_reads_latest_event_max_window() -> None:
    r = CodexLogsReader(CODEX).used(5)
    assert r.percent == 42.0 and r.source == "codex_logs"
    assert "5h 42%" in r.note and "week 12%" in r.note


@pytest.mark.parametrize(("window", "expected"), [("short", 42.0), ("long", 12.0)])
def test_codex_window_choice(window: str, expected: float) -> None:
    assert CodexLogsReader(CODEX, window=window).used(5).percent == expected  # type: ignore[arg-type]


def test_codex_expired_window_counts_as_zero(tmp_path: Path) -> None:
    day = tmp_path / "2026" / "01" / "01"
    day.mkdir(parents=True)
    event = {
        "timestamp": "2026-01-01T00:00:00Z",
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "primary": {"used_percent": 99.0, "resets_at": 100},
                "secondary": {"used_percent": 7.0, "resets_at": 10**12},
            },
        },
    }
    (day / "rollout-x.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    assert CodexLogsReader(tmp_path, now=lambda: 1000.0).used(5).percent == 7.0


def test_codex_missing_logs_returns_none(tmp_path: Path) -> None:
    assert CodexLogsReader(tmp_path / "nope").used(5).percent is None
    assert CodexLogsReader(tmp_path).used(5).percent is None


# --- Claude: percentages reported with each reply, kept in the usage cache -----------------


def test_claude_event_parsing() -> None:
    info = {
        "status": "allowed",
        "unifiedWindows": {
            "five_hour": {"utilization": 0.18, "resetsAt": 1796279400},
            "seven_day": {"utilization": 0.17, "resetsAt": 1796767200},
        },
    }
    assert claude_windows_from_event(info) == {
        "short": UsageWindow(18.0, 1796279400),
        "long": UsageWindow(17.0, 1796767200),
    }
    assert claude_windows_from_event({"status": "allowed"}) == {}
    assert claude_windows_from_event(None) == {}


def test_cache_round_trip_and_reader(tmp_path: Path) -> None:
    cache = UsageCache(tmp_path / "usage.json")
    reader = CachedUsageReader("claude_code", cache, now=lambda: 1000.0)
    first = reader.used(5)
    assert first.percent is None and "no usage reported yet" in first.note

    cache.save("claude_code", {"short": UsageWindow(38.0, 5000), "long": UsageWindow(12.0, 9000)})
    r = reader.used(5)
    assert r.percent == 38.0 and r.source == "reported"
    assert "5h 38%" in r.note and "week 12%" in r.note
    assert CachedUsageReader("claude_code", cache, "long", lambda: 1000.0).used(5).percent == 12.0
    assert CachedUsageReader("codex", cache).used(5).percent is None  # per provider


def test_cached_window_past_reset_counts_as_zero(tmp_path: Path) -> None:
    cache = UsageCache(tmp_path / "usage.json")
    cache.save("claude_code", {"short": UsageWindow(90.0, 100), "long": UsageWindow(20.0, 10**12)})
    assert CachedUsageReader("claude_code", cache, now=lambda: 1000.0).used(5).percent == 20.0


def test_cache_ignores_empty_and_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "usage.json"
    cache = UsageCache(path)
    cache.save("claude_code", {})
    assert not path.exists()
    path.write_text("not json", encoding="utf-8")
    assert cache.load("claude_code") is None
