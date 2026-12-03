"""Run an agent as a local child process, rooted in the repo directory."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agent_router.plugins.base import ExecResult


class LocalExecutor:
    def run(
        self, argv: list[str], cwd: Path, timeout_seconds: int, stdin: str | None = None
    ) -> ExecResult:
        try:
            proc = subprocess.run(
                argv,
                cwd=cwd,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except FileNotFoundError:
            return ExecResult(127, "", f"executable not found: {argv[0]}")
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout if isinstance(exc.stdout, str) else ""
            err = exc.stderr if isinstance(exc.stderr, str) else ""
            return ExecResult(124, out, err, timed_out=True)
        return ExecResult(proc.returncode, proc.stdout, proc.stderr)
