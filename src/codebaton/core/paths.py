"""Where codebaton keeps its files in a project.

Since 0.2 everything codebaton owns lives in ``.codebaton/``, so it never collides with a
project's own files. The project's ``AGENTS.md`` / ``CLAUDE.md`` stay where they are and are
only read, never created or moved.

    .codebaton/config.yaml          settings (was router.yaml)           personal, gitignored
    .codebaton/model_routing.yaml   model tiers for autopilot runs        personal, gitignored
    .codebaton/handoff.md           state for the next agent              committed
    .codebaton/decisions.log        one line per decision                 committed
    .codebaton/session.json, ...    runtime state                         gitignored

Projects set up by 0.1 keep their files in the root (router.yaml, HANDOFF.md, ...). They
keep working unchanged until ``migrate()`` moves the files (codebaton offers it at start).
"""

from __future__ import annotations

import shutil
from pathlib import Path

STATE_DIR = ".codebaton"
CONFIG_FILE = "config.yaml"
ROUTING_FILE = "model_routing.yaml"
HANDOFF_FILE = "handoff.md"
DECISIONS_FILE = "decisions.log"

LEGACY_CONFIG = "router.yaml"
LEGACY_ROUTING = "model_routing.yaml"
LEGACY_HANDOFF = "HANDOFF.md"
LEGACY_DECISIONS = "decisions.log"

# Shared notes are committed so checkpoints carry them; everything else in .codebaton/ is not.
GITIGNORE_LINES = [
    f"{STATE_DIR}/*",
    f"!{STATE_DIR}/{HANDOFF_FILE}",
    f"!{STATE_DIR}/{DECISIONS_FILE}",
    ".env",
]
LEGACY_GITIGNORE_LINES = {LEGACY_CONFIG, f"{STATE_DIR}/"}  # written by 0.1


class ProjectFiles:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.state = root / STATE_DIR

    @property
    def legacy(self) -> bool:
        """Set up by codebaton 0.1 (files in the project root) and not moved yet."""
        return (self.root / LEGACY_CONFIG).exists() and not (self.state / CONFIG_FILE).exists()

    @property
    def configured(self) -> bool:
        return self.config.exists()

    def _pick(self, new: str, old: str) -> Path:
        return self.root / old if self.legacy else self.state / new

    @property
    def config(self) -> Path:
        return self._pick(CONFIG_FILE, LEGACY_CONFIG)

    @property
    def model_routing(self) -> Path:
        return self._pick(ROUTING_FILE, LEGACY_ROUTING)

    @property
    def handoff(self) -> Path:
        return self._pick(HANDOFF_FILE, LEGACY_HANDOFF)

    @property
    def decisions(self) -> Path:
        return self._pick(DECISIONS_FILE, LEGACY_DECISIONS)

    @property
    def agents(self) -> Path:
        """The project's own AGENTS.md (read only; codebaton never creates it)."""
        return self.root / "AGENTS.md"

    def rel(self, path: Path) -> str:
        """Path relative to the project, for messages and prompts."""
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    def shared_notes(self) -> set[str]:
        """Files inside .codebaton/ that checkpoints commit."""
        return {self.rel(self.handoff), self.rel(self.decisions)}

    def legacy_moves(self) -> list[tuple[Path, Path]]:
        """(old, new) pairs for a 0.1 project; empty when there is nothing to move."""
        if not self.legacy:
            return []
        pairs = [
            (LEGACY_CONFIG, CONFIG_FILE),
            (LEGACY_ROUTING, ROUTING_FILE),
            (LEGACY_HANDOFF, HANDOFF_FILE),
            (LEGACY_DECISIONS, DECISIONS_FILE),
        ]
        return [
            (self.root / old, self.state / new)
            for old, new in pairs
            if (self.root / old).exists() and not (self.state / new).exists()
        ]

    def migrate(self) -> list[str]:
        """Move a 0.1 project's files into .codebaton/ and fix .gitignore. Returns moves."""
        moves = self.legacy_moves()
        self.state.mkdir(parents=True, exist_ok=True)
        done = []
        # The config goes last: until it moves, the project still counts as legacy.
        for old, new in sorted(moves, key=lambda m: m[0].name == LEGACY_CONFIG):
            shutil.move(str(old), str(new))
            done.append(f"{old.name} -> {self.rel(new)}")
        self.update_gitignore()
        return done

    def update_gitignore(self) -> None:
        """Ensure the .gitignore lines above, replacing the ones 0.1 wrote."""
        path = self.root / ".gitignore"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        kept = [line for line in lines if line.strip() not in LEGACY_GITIGNORE_LINES]
        missing = [line for line in GITIGNORE_LINES if line not in kept]
        if not missing and kept == lines:
            return
        if missing and "# codebaton" in kept:  # keep codebaton's lines under its heading
            at = kept.index("# codebaton") + 1
            kept[at:at] = missing
        elif missing:
            if kept and kept[-1].strip():
                kept.append("")
            kept += ["# codebaton", *missing]
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
