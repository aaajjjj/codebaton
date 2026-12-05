from __future__ import annotations

import subprocess
from pathlib import Path

from agent_router.core.handoff import HandoffStore


def test_init_files_creates_missing_only(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    (tmp_path / "AGENTS.md").write_text("mine", encoding="utf-8")
    created = store.init_files()
    assert created == ["HANDOFF.md", "decisions.log"]
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "mine"
    assert store.init_files() == []


def test_prompt_contains_agents_handoff_task_and_instructions(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.init_files()
    (tmp_path / "AGENTS.md").write_text("GOAL-MARKER", encoding="utf-8")
    prompt = store.build_prompt("add a login page", "codex")
    assert "GOAL-MARKER" in prompt
    assert "# HANDOFF" in prompt
    assert "add a login page" in prompt
    assert "Rewrite HANDOFF.md" in prompt and "decisions.log" in prompt


def test_agent_updated_detects_changes(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.init_files()
    before = store.snapshot()
    assert store.agent_updated(before) == (False, False)
    store.write_handoff("g", ["d"], ["n"], [])
    store.append_decision("agent", "chose X\nbecause Y")
    assert store.agent_updated(before) == (True, True)


def test_write_handoff_has_all_sections(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.write_handoff("ship v0", ["layout"], ["tests"], [])
    text = (tmp_path / "HANDOFF.md").read_text(encoding="utf-8")
    for heading in ("## Goal", "## Done", "## Next", "## Open questions"):
        assert heading in text
    assert "- (none)" in text


def test_append_decision_is_one_line(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.append_decision("router", "multi\nline   decision")
    lines = (tmp_path / "decisions.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].endswith("| router | multi line decision")


def test_git_checkpoint_commits_and_skips_when_clean(git_repo: Path) -> None:
    store = HandoffStore(git_repo)
    assert store.git_checkpoint("nothing") is None
    store.init_files()
    sha = store.git_checkpoint("checkpoint")
    assert sha
    log = subprocess.run(
        ["git", "log", "-1", "--format=%s"], cwd=git_repo, capture_output=True, text=True
    )
    assert log.stdout.strip() == "checkpoint"


def test_git_checkpoint_outside_repo_is_skipped(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.init_files()
    assert store.git_checkpoint("x") is None


# --- per-turn checkpoints: never commit work that was already uncommitted ---------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def _committed_files(repo: Path) -> set[str]:
    return set(_git(repo, "show", "--name-only", "--format=", "HEAD").split())


def test_checkpoint_turn_leaves_pre_existing_work_alone(git_repo: Path) -> None:
    (git_repo / ".gitignore").write_text(".agent_router/\n", encoding="utf-8")
    _git(git_repo, "add", ".gitignore")
    _git(git_repo, "commit", "-qm", "ignore state")
    # The user's own unfinished work, before the agent session starts:
    (git_repo / "mine.txt").write_text("user draft", encoding="utf-8")
    (git_repo / "README.md").write_text("user edit\n", encoding="utf-8")
    (git_repo / "staged.txt").write_text("staged by user", encoding="utf-8")
    _git(git_repo, "add", "staged.txt")
    store = HandoffStore(git_repo)
    store.save_baseline()
    # The agent's turn: a new file, and a further edit to a file that was already dirty.
    (git_repo / "agent.py").write_text("print('hi')\n", encoding="utf-8")
    (git_repo / "README.md").write_text("user edit\nagent line\n", encoding="utf-8")
    sha = store.checkpoint_turn("chore(agent-router): checkpoint (codex)")
    assert sha is not None
    assert _committed_files(git_repo) == {"agent.py", "README.md"}
    status = _git(git_repo, "status", "--porcelain")
    assert "?? mine.txt" in status and "A  staged.txt" in status  # untouched, still staged
    # Nothing new: no empty commit.
    assert store.checkpoint_turn("again") is None


def test_checkpoint_turn_commits_deletions(git_repo: Path) -> None:
    store = HandoffStore(git_repo)
    store.save_baseline()
    (git_repo / "README.md").unlink()
    assert store.checkpoint_turn("chore: remove readme") is not None
    assert "README.md" not in _git(git_repo, "ls-files")


def test_checkpoint_turn_without_baseline_commits_nothing(git_repo: Path) -> None:
    store = HandoffStore(git_repo)
    (git_repo / "unknown.txt").write_text("whose is this?", encoding="utf-8")
    assert store.checkpoint_turn("checkpoint") is None  # session from an older version
    assert store.load_baseline() is not None
    (git_repo / "next.txt").write_text("agent", encoding="utf-8")
    assert store.checkpoint_turn("checkpoint") is not None
    assert _committed_files(git_repo) == {"next.txt"}


def test_checkpoint_turn_retries_after_refused_commit(git_repo: Path) -> None:
    hook = git_repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    store = HandoffStore(git_repo)
    store.save_baseline()
    (git_repo / "secret.txt").write_text("blocked", encoding="utf-8")
    assert store.checkpoint_turn("checkpoint") is None
    hook.unlink()
    assert store.checkpoint_turn("checkpoint") is not None  # still pending, not adopted
    assert _committed_files(git_repo) == {"secret.txt"}
