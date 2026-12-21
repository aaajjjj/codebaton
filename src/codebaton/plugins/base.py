"""Plug-in interfaces. Every outer layer sits behind one of these Protocols.

New providers, usage readers, executors or notifiers implement a Protocol and are named
in .codebaton/config.yaml (built-in name or ``module:Class``); the core never changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

# Receives one human-readable progress line (e.g. "Write index.html") while an agent works.
ProgressCallback = Callable[[str], None]


class RunStatus(StrEnum):
    OK = "ok"
    RATE_LIMITED = "rate_limited"
    ERROR = "error"


@dataclass(frozen=True)
class ExecResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


@dataclass(frozen=True)
class Task:
    text: str
    repo: Path


@dataclass(frozen=True)
class UsageWindow:
    """One provider-reported usage window, e.g. Claude's five_hour or Codex's primary."""

    percent: float
    resets_at: float | None = None


@dataclass(frozen=True)
class RunContext:
    """Everything an adapter needs besides the task itself."""

    prompt: str
    model: str
    reasoning_effort: str | None
    permission_args: list[str]
    timeout_seconds: int
    resume_session: str | None = None  # continue this conversation instead of a new one
    on_progress: ProgressCallback | None = None


@dataclass(frozen=True)
class RunResult:
    status: RunStatus
    output: str
    detail: str = ""
    argv: list[str] = field(default_factory=list)
    session_id: str | None = None  # pass back as resume_session to continue
    # Usage the provider reported with this reply, keyed "short" (5 h) / "long" (weekly).
    usage: dict[str, UsageWindow] = field(default_factory=dict)


@dataclass(frozen=True)
class UsageReading:
    """Percent of the provider's budget used in the current window.

    ``percent`` is None when the reader cannot tell; the budget manager then falls
    back to the manual counter and says so.
    """

    percent: float | None
    source: str
    note: str = ""
    # Percent per window, keyed "short" (5 h) / "long" (weekly), when the reader knows them.
    windows: dict[str, float] = field(default_factory=dict)


@runtime_checkable
class Executor(Protocol):
    """Where an agent process runs (local process now; Docker sandbox later)."""

    def run(
        self,
        argv: list[str],
        cwd: Path,
        timeout_seconds: int,
        stdin: str | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> ExecResult: ...


@runtime_checkable
class ProviderAdapter(Protocol):
    name: str

    def run(self, task: Task, context: RunContext) -> RunResult: ...


@runtime_checkable
class UsageReader(Protocol):
    def used(self, window_hours: float) -> UsageReading: ...


@runtime_checkable
class Notifier(Protocol):
    def send(self, alert: str) -> None: ...
