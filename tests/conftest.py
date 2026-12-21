"""Shared fakes. Synthetic data only: no real agent is ever called in tests."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from codebaton.plugins.base import ExecResult, UsageReading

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
        self,
        argv: list[str],
        cwd: Path,
        timeout_seconds: int,
        stdin: str | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> ExecResult:
        self.calls.append((argv, cwd, stdin))
        handler = self.handlers.get(argv[0])
        result = ExecResult(0, "", "") if handler is None else handler(argv, cwd, stdin)
        if on_line:
            for line in result.stdout.splitlines():
                on_line(line)
        return result


@dataclass
class FixedReader:
    percent: float | None
    note: str = ""

    def used(self, window_hours: float) -> UsageReading:
        return UsageReading(self.percent, "fixed", self.note)


def agent_writes_handoff(agent: str) -> Callable[[Path], None]:
    """Simulate a well-behaved agent: rewrite the handoff notes and append a decision."""

    def write(cwd: Path) -> None:
        from codebaton.core.handoff import HandoffStore

        store = HandoffStore(cwd)
        store.handoff_path.parent.mkdir(parents=True, exist_ok=True)
        store.handoff_path.write_text(
            f"# HANDOFF\n\n## Goal\nsynthetic goal\n\n## Done\n- {agent} did the task\n\n"
            "## Next\n- next step\n\n## Open questions\n- (none)\n",
            encoding="utf-8",
        )
        with store.decisions_path.open("a", encoding="utf-8") as fh:
            fh.write(f"2026-01-01T00:00:00Z | {agent} | synthetic decision\n")

    return write


def claude_stream(
    text: str = "Done.",
    *,
    session: str = "sess-claude",
    short: float = 0.10,
    long: float = 0.05,
    is_error: bool = False,
    rejected: bool = False,
    tool: str | None = None,
) -> str:
    """Synthetic `claude -p --output-format stream-json --verbose` output."""
    events: list[dict[str, object]] = [
        {"type": "system", "subtype": "init", "session_id": session},
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "rejected" if rejected else "allowed",
                "unifiedWindows": {
                    "five_hour": {"utilization": short, "resetsAt": 4102444800},
                    "seven_day": {"utilization": long, "resetsAt": 4102444800},
                },
            },
        },
    ]
    if tool:
        events.append(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "tool_use", "name": "Write", "input": {"file_path": tool}}]
                },
            }
        )
    events.append({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
    events.append({"type": "result", "is_error": is_error, "result": text, "session_id": session})
    return "\n".join(json.dumps(e) for e in events)


def claude_rate_limited(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    out = claude_stream("You've hit your session limit", short=1.0, is_error=True, rejected=True)
    return ExecResult(1, out, "")


def codex_ok(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    agent_writes_handoff("codex")(cwd)
    events = [
        {"type": "thread.started", "thread_id": "thread-codex"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}},
    ]
    return ExecResult(0, "\n".join(json.dumps(e) for e in events), "")


def claude_ok(argv: list[str], cwd: Path, stdin: str | None) -> ExecResult:
    agent_writes_handoff("claude_code")(cwd)
    return ExecResult(0, claude_stream("Done."), "")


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


@pytest.fixture(autouse=True)
def _no_network_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never ask PyPI for the latest version."""
    monkeypatch.setenv("CODEBATON_NO_UPDATE_CHECK", "1")


@pytest.fixture(autouse=True)
def _isolated_codebaton_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests never read or write the developer's real ~/.codebaton (usage cache, policy,
    update cache) or inherit a running session's id; tests that need their own set them."""
    monkeypatch.setenv("CODEBATON_HOME", str(tmp_path_factory.mktemp("codebaton_home")))
    monkeypatch.delenv("CODEBATON_SESSION", raising=False)
