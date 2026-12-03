from __future__ import annotations

import pytest

from agent_router.core.policy import (
    PolicyError,
    compile_flags,
    needs_attempt_approval,
    needs_session_approval,
    terminal_confirm,
)

CMDS = ["pytest", "git status"]


def test_claude_overnight_is_dont_ask_with_allow_list() -> None:
    flags = compile_flags("overnight", "claude_code", CMDS)
    assert flags[:2] == ["--permission-mode", "dontAsk"]
    assert "Bash(pytest:*)" in flags and "Bash(git status:*)" in flags
    assert "Bash(git push:*)" in flags[flags.index("--disallowedTools") :]
    assert "WebFetch" in flags[flags.index("--disallowedTools") :]


def test_claude_per_session_accepts_edits() -> None:
    flags = compile_flags("per_session", "claude_code", CMDS)
    assert flags[:2] == ["--permission-mode", "acceptEdits"]


def test_claude_strict_has_no_shell() -> None:
    flags = compile_flags("strict", "claude_code", CMDS)
    allowed = flags[flags.index("--allowedTools") + 1 : flags.index("--disallowedTools")]
    assert not any(a.startswith("Bash(") for a in allowed)


def test_codex_is_sandboxed_and_never_prompts() -> None:
    for profile in ("overnight", "per_session", "strict"):
        flags = compile_flags(profile, "codex", CMDS)  # type: ignore[arg-type]
        assert flags[:2] == ["-c", 'sandbox_mode="workspace-write"']
        assert 'approval_policy="never"' in flags
    assert "sandbox_workspace_write.network_access=false" in compile_flags("strict", "codex", [])


def test_never_bypasses_sandbox() -> None:
    for adapter in ("claude_code", "codex"):
        for profile in ("overnight", "per_session", "strict"):
            flags = " ".join(compile_flags(profile, adapter, CMDS))  # type: ignore[arg-type]
            assert "dangerously" not in flags and "bypassPermissions" not in flags
            assert "danger-full-access" not in flags


def test_unknown_adapter_raises() -> None:
    with pytest.raises(PolicyError):
        compile_flags("overnight", "mystery", CMDS)


def test_approval_points() -> None:
    assert not needs_session_approval("overnight") and not needs_attempt_approval("overnight")
    assert needs_session_approval("per_session") and not needs_attempt_approval("per_session")
    assert needs_attempt_approval("strict")


def test_no_tty_defaults_to_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert terminal_confirm("proceed?") is False


def test_web_and_push_are_off_by_default() -> None:
    flags = compile_flags("overnight", "claude_code", CMDS)
    denied = flags[flags.index("--disallowedTools") :]
    assert {"WebFetch", "WebSearch", "Bash(git push:*)"} <= set(denied)
    codex = compile_flags("overnight", "codex", CMDS)
    assert "sandbox_workspace_write.network_access=false" in codex
    assert not any("web_search" in f for f in codex)


def test_allow_web_and_push_for_claude() -> None:
    flags = compile_flags("overnight", "claude_code", CMDS, allow_web=True, allow_push=True)
    allowed = flags[flags.index("--allowedTools") + 1 :]
    assert {"WebFetch", "WebSearch", "Bash(git push:*)"} <= set(allowed)
    assert "--disallowedTools" not in flags


def test_allow_web_for_codex_turns_on_search_and_network() -> None:
    flags = compile_flags("per_session", "codex", CMDS, allow_web=True)
    assert 'web_search="live"' in flags
    assert "sandbox_workspace_write.network_access=true" in flags


def test_allow_push_alone_opens_network_for_codex() -> None:
    flags = compile_flags("overnight", "codex", CMDS, allow_push=True)
    assert "sandbox_workspace_write.network_access=true" in flags
    assert not any("web_search" in f for f in flags)


def test_strict_ignores_web_and_push() -> None:
    claude = compile_flags("strict", "claude_code", CMDS, allow_web=True, allow_push=True)
    assert "WebFetch" in claude[claude.index("--disallowedTools") :]
    codex = compile_flags("strict", "codex", CMDS, allow_web=True, allow_push=True)
    assert "sandbox_workspace_write.network_access=false" in codex
