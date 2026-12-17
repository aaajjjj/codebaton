from __future__ import annotations

import subprocess
from pathlib import Path

from codebaton.core.handoff import HandoffStore


def test_init_files_creates_missing_only(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    (tmp_path / "AGENTS.md").write_text("mine", encoding="utf-8")
    (tmp_path / "HANDOFF.md").write_text("the project's own notes", encoding="utf-8")
    created = store.init_files()
    assert created == [".codebaton/handoff.md", ".codebaton/decisions.log"]
    # The project's own files are never touched or reused.
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "mine"
    assert (tmp_path / "HANDOFF.md").read_text(encoding="utf-8") == "the project's own notes"
    assert store.init_files() == []


def test_prompt_contains_agents_handoff_task_and_instructions(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.init_files()
    (tmp_path / "AGENTS.md").write_text("GOAL-MARKER", encoding="utf-8")
    prompt = store.build_prompt("add a login page", "codex")
    assert "GOAL-MARKER" in prompt
    assert "# HANDOFF" in prompt
    assert "add a login page" in prompt
    assert "Rewrite .codebaton/handoff.md" in prompt and ".codebaton/decisions.log" in prompt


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
    text = (tmp_path / ".codebaton" / "handoff.md").read_text(encoding="utf-8")
    for heading in ("## Goal", "## Done", "## Next", "## Open questions"):
        assert heading in text
    assert "- (none)" in text


def test_append_decision_is_one_line(tmp_path: Path) -> None:
    store = HandoffStore(tmp_path)
    store.append_decision("router", "multi\nline   decision")
    lines = (tmp_path / ".codebaton" / "decisions.log").read_text(encoding="utf-8").splitlines()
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
    (git_repo / ".gitignore").write_text(".codebaton/\n", encoding="utf-8")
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
    sha = store.checkpoint_turn("chore(codebaton): checkpoint (codex)")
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


def test_checkpoints_commit_shared_notes_but_not_runtime_state(git_repo: Path) -> None:
    from codebaton.core.paths import ProjectFiles

    ProjectFiles(git_repo).update_gitignore()
    store = HandoffStore(git_repo)
    store.save_baseline()
    store.write_handoff("g", ["d"], [], [])
    (git_repo / ".codebaton" / "session.json").write_text("{}", encoding="utf-8")
    assert store.checkpoint_turn("chore(codebaton): checkpoint (test)")
    files = subprocess.run(
        ["git", "show", "--name-only", "--format=", "HEAD"],
        cwd=git_repo,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert ".codebaton/handoff.md" in files and ".codebaton/session.json" not in files


def test_legacy_project_keeps_working_then_migrates(tmp_path: Path) -> None:
    from codebaton.core.paths import ProjectFiles

    for name in ("router.yaml", "HANDOFF.md", "decisions.log", "model_routing.yaml"):
        (tmp_path / name).write_text(f"{name}\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("node_modules\n# codebaton\nrouter.yaml\n.codebaton/\n")
    files = ProjectFiles(tmp_path)
    assert files.legacy and files.handoff == tmp_path / "HANDOFF.md"
    assert HandoffStore(tmp_path).handoff_name == "HANDOFF.md"  # 0.1 projects unchanged
    moved = files.migrate()
    assert len(moved) == 4 and not files.legacy
    assert (tmp_path / ".codebaton" / "config.yaml").read_text() == "router.yaml\n"
    assert (tmp_path / ".codebaton" / "handoff.md").read_text() == "HANDOFF.md\n"
    assert not (tmp_path / "HANDOFF.md").exists()
    ignore = (tmp_path / ".gitignore").read_text().splitlines()
    assert "router.yaml" not in ignore and ".codebaton/" not in ignore
    assert ignore == [
        "node_modules",
        "# codebaton",
        ".codebaton/*",
        "!.codebaton/handoff.md",
        "!.codebaton/decisions.log",
        ".env",
    ]
    assert files.legacy_moves() == []
