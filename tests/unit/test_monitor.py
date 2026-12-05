from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from codebaton.cli import app
from codebaton.config import ProviderConfig, RouterConfig
from codebaton.core.usage_cache import UsageCache
from codebaton.monitor import collect, render, to_json
from codebaton.plugins.base import UsageWindow
from codebaton.plugins.usage.codex_logs import CodexLogsReader

NOW = 1_800_000_000.0


def config() -> RouterConfig:
    return RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=50),
            ProviderConfig(name="codex", cap_percent=60),
        ]
    )


def codex_logs(tmp_path: Path, primary: float, secondary: float, resets: float) -> CodexLogsReader:
    folder = tmp_path / "sessions" / "2026" / "12" / "05"
    folder.mkdir(parents=True)
    event = {
        "timestamp": "2027-01-15T08:00:00Z",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "primary": {"used_percent": primary, "resets_at": resets},
                "secondary": {"used_percent": secondary, "resets_at": resets + 86400},
            },
        },
    }
    (folder / "rollout-1.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    return CodexLogsReader(tmp_path / "sessions")


def test_collect_and_render_both_agents(tmp_path: Path) -> None:
    cache = UsageCache(tmp_path / "cache.json")
    cache.save(
        "claude_code",
        {"short": UsageWindow(62, NOW + 2 * 3600 + 5 * 60), "long": UsageWindow(18, NOW - 1)},
    )
    rows = collect(config(), cache, codex_logs(tmp_path, 12, 40, NOW + 600), now=NOW)
    assert [(r.provider, r.window, r.percent) for r in rows] == [
        ("claude_code", "5h", 62.0),
        ("claude_code", "week", 0.0),  # reset time passed: counts as 0%
        ("codex", "5h", 12.0),
        ("codex", "week", 40.0),
    ]
    screen = render(rows, now=NOW)
    assert "over threshold (threshold 50%)" in screen
    assert "resets in 2h 05m" in screen and "resets in 10m" in screen
    assert json.loads(to_json(rows))[2]["threshold"] == 60.0


def test_render_without_data_explains_what_to_do() -> None:
    assert "codebaton status --refresh" in render([], now=NOW)


def test_watch_once_works_outside_a_configured_repo(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["watch", "--once", "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    json_out = CliRunner().invoke(app, ["watch", "--json", "--repo", str(tmp_path)])
    assert json_out.exit_code == 0 and isinstance(json.loads(json_out.output), list)


def test_report_counts_sessions_switches_and_checkpoints(tmp_path: Path) -> None:
    from codebaton.report import parse_since, summarize, to_csv
    from codebaton.report import render as render_report

    entries = [
        {"ts": "2027-01-10T10:00:00+00:00", "event": "session_start", "provider": "claude_code"},
        {"ts": "2027-01-10T10:30:00+00:00", "event": "checkpoint", "provider": "claude_code"},
        {"ts": "2027-01-10T11:30:00+00:00", "event": "session_end", "provider": "claude_code"},
        {
            "ts": "2027-01-10T11:30:01+00:00",
            "event": "switch",
            "from_provider": "claude_code",
            "to_provider": "codex",
        },
        {"ts": "2027-01-10T11:30:02+00:00", "event": "session_start", "provider": "codex"},
        {"ts": "2027-01-01T00:00:00+00:00", "event": "session_start", "provider": "old"},
    ]
    since = parse_since("7d", datetime(2027, 1, 12, tzinfo=UTC).timestamp())
    report = summarize(entries, since, "last 7d")
    by_agent = {a.agent: a for a in report.agents}
    assert set(by_agent) == {"claude_code", "codex"}  # the old entry is outside the window
    claude = by_agent["claude_code"]
    assert (claude.sessions, claude.minutes, claude.checkpoints, claude.handed_over) == (
        1,
        90.0,
        1,
        1,
    )
    assert by_agent["codex"].took_over == 1 and report.switches == 1
    assert "Hand-overs at a threshold: 1" in render_report(report)
    assert to_csv(report).splitlines()[0].startswith("agent,sessions,minutes")
    with pytest.raises(ValueError):
        parse_since("soon", 0)
