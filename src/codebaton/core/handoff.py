"""Shared memory: handoff notes, the decision log and git checkpoints.

File locations come from ``core.paths`` (``.codebaton/`` since 0.2; the project root for
projects set up by 0.1). The project's own AGENTS.md is read, never created.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from codebaton.core.paths import STATE_DIR, ProjectFiles

BASELINE_FILE = "baseline.json"
DELETED = "<deleted>"

HANDOFF_TEMPLATE = """# HANDOFF

## Goal
<!-- Current overall goal. -->

## Done
- (nothing yet)

## Next
- (nothing yet)

## Open questions
- (none)
"""


def handoff_instructions(handoff: str, decisions: str) -> str:
    return f"""
---
When you finish (or must stop), you MUST:
1. Rewrite {handoff} with exactly these sections: "## Goal", "## Done", "## Next",
   "## Open questions". Write it so a different agent can resume with no other context.
2. Append one line to {decisions}: "<ISO timestamp> | <agent> | <decision and why>".
Do not commit; the router makes the git checkpoint.
"""


@dataclass(frozen=True)
class Snapshot:
    handoff_hash: str
    decisions_size: int


class HandoffStore:
    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.files = ProjectFiles(repo)

    @property
    def agents_path(self) -> Path:
        return self.files.agents

    @property
    def handoff_path(self) -> Path:
        return self.files.handoff

    @property
    def decisions_path(self) -> Path:
        return self.files.decisions

    @property
    def handoff_name(self) -> str:
        return self.files.rel(self.handoff_path)

    @property
    def decisions_name(self) -> str:
        return self.files.rel(self.decisions_path)

    def init_files(self) -> list[str]:
        """Create the handoff notes and decision log if missing. Returns created paths."""
        created: list[str] = []
        for path, content in ((self.handoff_path, HANDOFF_TEMPLATE), (self.decisions_path, "")):
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
                created.append(self.files.rel(path))
        return created

    def _read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def build_prompt(self, task: str, agent: str, instructions: str = "") -> str:
        agents = self._read(self.agents_path).strip()
        return (
            f"You are {agent}, working in this repository as part of a multi-agent rotation.\n\n"
            + (f"=== AGENTS.md (project instructions) ===\n{agents}\n\n" if agents else "")
            + f"=== {self.handoff_name} (state left by the previous agent) ===\n"
            f"{self._read(self.handoff_path).strip()}\n\n"
            f"=== TASK ===\n{task.strip()}\n"
            f"{instructions or handoff_instructions(self.handoff_name, self.decisions_name)}"
        )

    def snapshot(self) -> Snapshot:
        data = self._read(self.handoff_path).encode()
        size = self.decisions_path.stat().st_size if self.decisions_path.exists() else 0
        return Snapshot(hashlib.sha256(data).hexdigest(), size)

    def agent_updated(self, before: Snapshot) -> tuple[bool, bool]:
        """Return (handoff rewritten, decisions appended) since ``before``."""
        after = self.snapshot()
        return (
            after.handoff_hash != before.handoff_hash,
            after.decisions_size > before.decisions_size,
        )

    def write_handoff(
        self, goal: str, done: list[str], next_steps: list[str], questions: list[str]
    ) -> None:
        def bullets(items: list[str]) -> str:
            return "\n".join(f"- {i}" for i in items) if items else "- (none)"

        self.handoff_path.parent.mkdir(parents=True, exist_ok=True)
        self.handoff_path.write_text(
            f"# HANDOFF\n\n## Goal\n{goal}\n\n## Done\n{bullets(done)}\n\n"
            f"## Next\n{bullets(next_steps)}\n\n## Open questions\n{bullets(questions)}\n",
            encoding="utf-8",
        )

    def append_decision(self, actor: str, decision: str) -> None:
        ts = datetime.now(UTC).isoformat(timespec="seconds")
        line = f"{ts} | {actor} | {' '.join(decision.split())}\n"
        self.decisions_path.parent.mkdir(parents=True, exist_ok=True)
        with self.decisions_path.open("a", encoding="utf-8") as fh:
            fh.write(line)

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=self.repo, capture_output=True, text=True, check=False
        )

    def git_checkpoint(self, message: str, paths: list[str] | None = None) -> str | None:
        """Commit a checkpoint. Returns the commit SHA, or None if skipped.

        ``paths=None`` commits every change (used by unattended ``run``, which owns the repo).
        With ``paths``, only those files are staged and committed; anything else the user
        has changed or staged is left exactly as it was.
        """
        if not (self.repo / ".git").exists():
            return None
        if paths is None:
            self._git("add", "-A")
            if self._git("diff", "--cached", "--quiet").returncode == 0:
                return None  # nothing to commit
            commit = ["commit", "-m", message]
        else:
            if not paths:
                return None
            self._git("add", "-A", "--", *paths)
            if self._git("diff", "--cached", "--quiet", "--", *paths).returncode == 0:
                return None
            commit = ["commit", "-m", message, "--", *paths]  # commits only these paths
        # Hooks stay on: a secret scanner in pre-commit must be able to block a checkpoint.
        if self._git(*commit).returncode != 0:
            return None
        sha = self._git("rev-parse", "HEAD").stdout.strip()
        return sha or None

    # -- per-turn checkpoints for interactive sessions --------------------------------------

    @property
    def baseline_path(self) -> Path:
        return self.repo / STATE_DIR / BASELINE_FILE

    def dirty_files(self) -> dict[str, str]:
        """Uncommitted files (tracked or new, not ignored) -> fingerprint of their content."""
        out = self._git("status", "--porcelain=v1", "-z", "--untracked-files=all")
        if out.returncode != 0:
            return {}
        entries = out.stdout.split("\0")
        paths: list[str] = []
        i = 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if len(entry) < 4:
                continue
            status, path = entry[:2], entry[3:]
            paths.append(path)
            if "R" in status or "C" in status:  # rename/copy: next field is the old path
                if i < len(entries) and entries[i]:
                    paths.append(entries[i])
                i += 1
        state: dict[str, str] = {}
        shared = self.files.shared_notes()
        for path in paths:
            if (path == STATE_DIR or path.startswith(f"{STATE_DIR}/")) and path not in shared:
                continue  # the router's own state is never committed; shared notes are
            full = self.repo / path
            try:
                state[path] = hashlib.sha256(full.read_bytes()).hexdigest()
            except IsADirectoryError:
                state[path] = "<dir>"
            except OSError:
                state[path] = DELETED
        return state

    def save_baseline(self, state: dict[str, str] | None = None) -> None:
        """Remember what was already uncommitted, so checkpoints leave it alone."""
        self.baseline_path.parent.mkdir(parents=True, exist_ok=True)
        data = self.dirty_files() if state is None else state
        self.baseline_path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")

    def load_baseline(self) -> dict[str, str] | None:
        try:
            data = json.loads(self.baseline_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def checkpoint_turn(self, message: str) -> str | None:
        """Commit only files created or changed since the last baseline, then move it on.

        Files that were already uncommitted when the session started, and that the agent
        did not touch, are never committed. Without a baseline (a session opened by an
        older version), the current state becomes the baseline and nothing is committed.
        """
        if not (self.repo / ".git").exists():
            return None
        baseline = self.load_baseline()
        current = self.dirty_files()
        if baseline is None:
            self.save_baseline(current)
            return None
        changed = sorted(p for p, h in current.items() if baseline.get(p) != h)
        # A file that was dirty at the baseline and is now clean again was reverted or
        # committed by someone else: nothing to do for it.
        sha = self.git_checkpoint(message, changed) if changed else None
        after = self.dirty_files()
        if changed and sha is None:
            # The commit was refused (e.g. a pre-commit hook): keep those files "changed" so
            # the next checkpoint tries again instead of silently adopting them.
            for path in changed:
                if after.get(path) == current.get(path):
                    if path in baseline:
                        after[path] = baseline[path]
                    else:
                        after.pop(path, None)
        self.save_baseline(after)
        return sha
