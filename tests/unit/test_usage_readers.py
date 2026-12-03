from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_router.plugins.usage.claude_logs import ClaudeLogsReader
from agent_router.plugins.usage.codex_logs import CodexLogsReader
from tests.conftest import FIXTURE_NOW, FIXTURES

CODEX = FIXTURES / "codex_sessions"
CLAUDE = FIXTURES / "claude_projects"


def test_codex_reads_latest_event_max_window() -> None:
    r = CodexLogsReader(CODEX).used(5)
    assert r.percent == 42.0 and r.source == "codex_logs"
    assert "primary 42%" in r.note and "secondary 12%" in r.note


@pytest.mark.parametrize(("window", "expected"), [("primary", 42.0), ("secondary", 12.0)])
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


def test_claude_counts_tokens_in_window_and_dedupes() -> None:
    reader = ClaudeLogsReader(CLAUDE, now=lambda: FIXTURE_NOW)
    # msg_1 (1000+500+500, logged twice) + msg_2 (2000+1000); msg_old is outside 5h;
    # cache reads are excluded.
    assert reader.tokens_in_window(5) == 5000


def test_claude_percent_needs_token_budget() -> None:
    no_budget = ClaudeLogsReader(CLAUDE, now=lambda: FIXTURE_NOW).used(5)
    assert no_budget.percent is None and "token_budget" in no_budget.note
    with_budget = ClaudeLogsReader(CLAUDE, token_budget=10_000, now=lambda: FIXTURE_NOW).used(5)
    assert with_budget.percent == 50.0


def test_claude_missing_logs_returns_none(tmp_path: Path) -> None:
    assert ClaudeLogsReader(tmp_path / "nope", token_budget=10).used(5).percent is None
