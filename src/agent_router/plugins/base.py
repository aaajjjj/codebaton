"""Plug-in interfaces. Every outer layer sits behind one of these Protocols.

New providers, usage readers, executors or notifiers implement a Protocol and are named
in router.yaml (built-in name or ``module:Class``); the core never changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable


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
class RunContext:
    """Everything an adapter needs besides the task itself."""

    prompt: str
    model: str
    reasoning_effort: str | None
    permission_args: list[str]
    timeout_seconds: int


@dataclass(frozen=True)
class RunResult:
    status: RunStatus
    output: str
    detail: str = ""
    argv: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class UsageReading:
    """Percent of the provider's budget used in the current window.

    ``percent`` is None when the reader cannot tell; the budget manager then falls
    back to the manual counter and says so.
    """

    percent: float | None
    source: str
    note: str = ""


@runtime_checkable
class Executor(Protocol):
    """Where an agent process runs (local process now; Docker sandbox later)."""

    def run(
        self, argv: list[str], cwd: Path, timeout_seconds: int, stdin: str | None = None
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
