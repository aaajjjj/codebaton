"""Run an agent as a local child process, rooted in the repo directory."""

from __future__ import annotations

import contextlib
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from agent_router.plugins.base import ExecResult


class LocalExecutor:
    def run(
        self,
        argv: list[str],
        cwd: Path,
        timeout_seconds: int,
        stdin: str | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> ExecResult:
        if on_line is None:
            return self._run_captured(argv, cwd, timeout_seconds, stdin)
        return self._run_streaming(argv, cwd, timeout_seconds, stdin, on_line)

    def _run_captured(
        self, argv: list[str], cwd: Path, timeout_seconds: int, stdin: str | None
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

    def _run_streaming(
        self,
        argv: list[str],
        cwd: Path,
        timeout_seconds: int,
        stdin: str | None,
        on_line: Callable[[str], None],
    ) -> ExecResult:
        """Like _run_captured, but hands each stdout line to ``on_line`` as it arrives."""
        try:
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except FileNotFoundError:
            return ExecResult(127, "", f"executable not found: {argv[0]}")
        timed_out = threading.Event()

        def kill() -> None:
            timed_out.set()
            proc.kill()

        timer = threading.Timer(timeout_seconds, kill)
        timer.start()
        err_chunks: list[str] = []
        err_thread = threading.Thread(
            target=lambda: err_chunks.append(proc.stderr.read() if proc.stderr else ""),
            daemon=True,
        )
        err_thread.start()
        out_lines: list[str] = []
        try:
            if proc.stdin:
                proc.stdin.write(stdin or "")
                proc.stdin.close()
            assert proc.stdout is not None  # noqa: S101 - set by PIPE above
            for line in proc.stdout:
                out_lines.append(line)
                # A display bug must never kill the agent run.
                with contextlib.suppress(Exception):
                    on_line(line.rstrip("\n"))
            proc.wait()
        finally:
            timer.cancel()
            err_thread.join(timeout=5)
        code = 124 if timed_out.is_set() else proc.returncode
        return ExecResult(code, "".join(out_lines), "".join(err_chunks), timed_out.is_set())
