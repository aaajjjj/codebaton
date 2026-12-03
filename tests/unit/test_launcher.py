from __future__ import annotations

from pathlib import Path

from agent_router.config import OllamaConfig, ProviderConfig, RouterConfig
from agent_router.core.budget import ProviderUsage
from agent_router.launcher import OllamaInfo, build_menu, launch_argv, session_prompt


def cfg(**kw: object) -> RouterConfig:
    return RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=50),
            ProviderConfig(name="codex", cap_percent=50),
        ],
        **kw,  # type: ignore[arg-type]
    )


def usage(name: str, percent: float, exhausted: bool = False) -> ProviderUsage:
    return ProviderUsage(name, percent, 50, "fixed", "", exhausted)


def everything(_: str) -> str | None:
    return "/usr/bin/x"


def test_menu_shows_usage_and_threshold_and_recommends_first_under_cap() -> None:
    menu = build_menu(
        [usage("claude_code", 62), usage("codex", 30)],
        cfg(ollama=OllamaConfig()),
        OllamaInfo(True, ["llama3.1"]),
        which=everything,
    )
    assert [o.key for o in menu] == ["claude_code", "codex", "ollama"]
    assert "current 62% usage / 50% threshold, over cap" in menu[0].label
    assert "current 30% usage / 50% threshold, under cap" in menu[1].label
    assert [o.recommended for o in menu] == [False, True, False]
    assert "llama3.1" in menu[2].label and menu[2].available


def test_menu_marks_missing_binaries_unavailable() -> None:
    def only_claude(binary: str) -> str | None:
        return "/x" if binary == "claude" else None

    menu = build_menu(
        [usage("claude_code", 80), usage("codex", 10)],
        cfg(ollama=OllamaConfig()),
        OllamaInfo(False, []),
        which=only_claude,
    )
    codex, ollama = menu[1], menu[2]
    assert not codex.available and "not installed" in codex.label and not codex.recommended
    assert not ollama.available and "not installed" in ollama.label
    assert not any(o.recommended for o in menu)  # claude over cap, rest missing


def test_menu_rate_limited_and_no_ollama_section() -> None:
    menu = build_menu(
        [usage("claude_code", 100, exhausted=True), usage("codex", 0)],
        cfg(),
        OllamaInfo(True, ["m"]),
        which=everything,
    )
    assert "rate-limited" in menu[0].label
    assert [o.key for o in menu] == ["claude_code", "codex"]  # ollama not configured


def test_ollama_without_models() -> None:
    menu = build_menu([], cfg(ollama=OllamaConfig()), OllamaInfo(True, []), which=everything)
    assert not menu[0].available and "ollama pull" in menu[0].label


def test_session_prompt(tmp_path: Path) -> None:
    assert session_prompt(tmp_path, None) == ""
    assert session_prompt(tmp_path, "fix bug") == "Task: fix bug"
    (tmp_path / "HANDOFF.md").write_text("x", encoding="utf-8")
    prompt = session_prompt(tmp_path, None)
    assert "AGENTS.md and HANDOFF.md" in prompt and "wait for me" in prompt
    assert "rewrite HANDOFF.md" in prompt


def test_launch_argv(tmp_path: Path) -> None:
    info = OllamaInfo(True, ["llama3.1"])
    assert launch_argv("claude_code", "hi", cfg(), info, tmp_path) == ["claude", "hi"]
    assert launch_argv("claude_code", "", cfg(), info, tmp_path) == ["claude"]
    assert launch_argv("codex", "hi", cfg(allow_web=True), info, tmp_path) == [
        "codex",
        "-C",
        str(tmp_path),
        "--search",
        "hi",
    ]
    assert launch_argv("codex", "", cfg(), info, tmp_path) == ["codex", "-C", str(tmp_path)]
    assert launch_argv("ollama", "", cfg(ollama=OllamaConfig(model="qwen")), info, tmp_path) == [
        "ollama",
        "run",
        "qwen",
    ]
    assert launch_argv("ollama", "", cfg(ollama=OllamaConfig()), info, tmp_path)[-1] == "llama3.1"
