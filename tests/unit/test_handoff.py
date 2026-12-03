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
