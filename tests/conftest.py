"""Shared fakes. Synthetic data only: no real agent is ever called in tests."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_router.plugins.base import ExecResult, UsageReading

FIXTURES = Path(__file__).parent / "fixtures"
# 2026-01-01T12:00:00Z: "now" for the static Claude fixture (5h window covers 07:00-12:00).
FIXTURE_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC).timestamp()


@dataclass
class FakeExecutor:
    """Records calls and answers with a scripted handler per binary."""

    handlers: dict[str, Callable[[list[str], Path, str | None], ExecResult]] = field(
        default_factory=dict
    )
    calls: list[tuple[list[str], Path, str | None]] = field(default_factory=list)

    def run(
        self, argv: list[str], cwd: Path, timeout_seconds: int, stdin: str | None = None
    ) -> ExecResult:
        self.calls.append((argv, cwd, stdin))
        handler = self.handlers.get(argv[0])
        if handler is None:
            return ExecResult(0, "", "")
        return handler(argv, cwd, stdin)


@dataclass
class FixedReader:
    percent: float | None
    note: str = ""

    def used(self, window_hours: float) -> UsageReading:
        return UsageReading(self.percent, "fixed", self.note)


def agent_writes_handoff(agent: str) -> Callable[[Path], None]:
    """Simulate a well-behaved agent: rewrite HANDOFF.md and append to decisions.log."""

    def write(cwd: Path) -> None:
        (cwd / "HANDOFF.md").write_text(
            f"# HANDOFF\n\n## Goal\nsynthetic goal\n\n## Done\n- {agent} did the task\n\n"
            "## Next\n- next step\n\n## Open questions\n- (none)\n",
            encoding="utf-8",
        )
        with (cwd / "decisions.log").open("a", encoding="utf-8") as fh:
            fh.write(f"2026-01-01T00:00:00Z | {agent} | synthetic decision\n")

    return write


def claude_rate_limited(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    payload = {"type": "result", "is_error": True, "result": "Claude AI usage limit reached."}
    return ExecResult(1, json.dumps(payload), "")


def codex_ok(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    agent_writes_handoff("codex")(cwd)
    events = [
        {"type": "thread.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}},
    ]
    return ExecResult(0, "\n".join(json.dumps(e) for e in events), "")


def claude_ok(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    agent_writes_handoff("claude_code")(cwd)
    return ExecResult(0, json.dumps({"type": "result", "is_error": False, "result": "Done."}), "")


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("synthetic\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    return repo
