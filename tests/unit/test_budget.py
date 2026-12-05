from __future__ import annotations

from pathlib import Path

import pytest

from codebaton.config import ProviderConfig
from codebaton.core.budget import BudgetManager
from codebaton.plugins.base import UsageReading
from tests.conftest import FixedReader


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class BrokenReader:
    def used(self, window_hours: float) -> UsageReading:
        raise RuntimeError("boom")


def providers() -> list[ProviderConfig]:
    return [
        ProviderConfig(name="claude_code", cap_percent=70),
        ProviderConfig(name="codex", cap_percent=50, usage={"manual_runs_per_window": 4}),
    ]


def test_reader_percent_is_used(tmp_path: Path) -> None:
    bm = BudgetManager(providers(), {"claude_code": FixedReader(33.0), "codex": None}, tmp_path)
    u = bm.usage("claude_code")
    assert u.percent == 33.0 and u.source == "fixed" and u.under_cap


def test_manual_fallback_when_reader_cannot_tell(tmp_path: Path) -> None:
    clock = Clock()
    bm = BudgetManager(
        providers(), {"claude_code": None, "codex": FixedReader(None, "no logs")}, tmp_path, clock
    )
    assert bm.usage("codex").percent == 0.0
    bm.record_run("codex")
    u = bm.usage("codex")
    assert u.source == "manual"
    assert u.percent == 25.0  # 1 of 4 runs
    assert "manual fallback" in u.note and "no logs" in u.note
    clock.t += 6 * 3600  # window passes
    assert bm.usage("codex").percent == 0.0


def test_broken_reader_falls_back(tmp_path: Path) -> None:
    bm = BudgetManager(providers(), {"claude_code": BrokenReader(), "codex": None}, tmp_path)
    u = bm.usage("claude_code")
    assert u.source == "manual" and "usage reader failed" in u.note


def test_exhausted_reports_100_until_window_resets(tmp_path: Path) -> None:
    clock = Clock()
    bm = BudgetManager(providers(), {"claude_code": FixedReader(5.0)}, tmp_path, clock)
    bm.mark_exhausted("claude_code")
    u = bm.usage("claude_code")
    assert u.exhausted and u.percent == 100.0 and not u.under_cap
    clock.t += 5 * 3600 + 1
    assert not bm.usage("claude_code").exhausted


def test_router_home_moves_legacy_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from codebaton.core.usage_cache import router_home

    monkeypatch.delenv("CODEBATON_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".agent_router").mkdir()
    (tmp_path / ".agent_router" / "models.json").write_text("{}", encoding="utf-8")
    assert router_home() == tmp_path / ".codebaton"
    assert (tmp_path / ".codebaton" / "models.json").exists()
    assert not (tmp_path / ".agent_router").exists()
