from __future__ import annotations

import json
from pathlib import Path

from codebaton.config import OllamaConfig, ProviderConfig, RouterConfig
from codebaton.core.budget import ProviderUsage
from codebaton.launcher import (
    OllamaInfo,
    build_menu,
    claude_settings,
    conventions,
    launch_argv,
    next_agent,
    session_prompt,
)


def cfg(**kw: object) -> RouterConfig:
    return RouterConfig(
        providers=[
            ProviderConfig(name="claude_code", cap_percent=50),
            ProviderConfig(name="codex", cap_percent=50),
        ],
        **kw,  # type: ignore[arg-type]
    )


def usage(name: str, percent: float, exhausted: bool = False) -> ProviderUsage:
    return ProviderUsage(name, percent, 50, "fixed", "5h x%", exhausted)


def everything(_: str) -> str | None:
    return "/usr/bin/x"


INFO = OllamaInfo(True, ["llama3.1"])


def test_menu_shows_usage_and_recommends_first_under_threshold() -> None:
    menu = build_menu(
        [usage("claude_code", 62), usage("codex", 30)],
        cfg(ollama=OllamaConfig()),
        INFO,
        which=everything,
    )
    assert [o.key for o in menu] == ["claude_code", "codex", "ollama"]
    assert "62.0% used / 50% threshold, over threshold" in menu[0].label
    assert "30.0% used / 50% threshold, under threshold" in menu[1].label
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
    assert not menu[1].available and "not installed" in menu[1].label
    assert not menu[2].available and "not installed" in menu[2].label
    assert not any(o.recommended for o in menu)


def test_menu_rate_limited_and_ollama_without_models() -> None:
    menu = build_menu(
        [usage("claude_code", 100, exhausted=True)],
        cfg(ollama=OllamaConfig()),
        OllamaInfo(True, []),
        which=everything,
    )
    assert "rate-limited" in menu[0].label
    assert not menu[1].available and "codebaton install-model" in menu[1].label


def test_next_agent_skips_current_over_threshold_and_missing() -> None:
    usages = [usage("claude_code", 60), usage("codex", 10)]
    assert next_agent(usages, "claude_code", which=everything) == "codex"
    assert (
        next_agent([usage("claude_code", 10), usage("codex", 70)], "claude_code", which=everything)
        is None
    )
    assert next_agent(usages, "claude_code", which=lambda b: None) is None


def test_session_prompt() -> None:
    assert session_prompt(None, None) == ""  # fresh start: CLI opens instantly
    assert session_prompt("fix the bug", None) == "fix the bug"
    takeover = session_prompt(None, "claude_code")
    assert (
        "taking over" in takeover
        and ".codebaton/handoff.md" in takeover
        and "claude_code" in takeover
    )
    assert session_prompt("add a footer", "codex").endswith("Then: add a footer")


def test_claude_argv_carries_session_only_hooks(tmp_path: Path) -> None:
    argv = launch_argv("claude_code", "", cfg(), INFO, tmp_path, python="/py")
    assert argv[0] == "claude" and argv[1] == "--settings"
    settings = json.loads(argv[2])
    assert settings == claude_settings(tmp_path, "/py")
    assert "codebaton.hooks statusline" in settings["statusLine"]["command"]
    stop = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert "codebaton.hooks claude-stop" in stop and str(tmp_path) in stop
    assert argv[3:5] == ["--append-system-prompt", conventions(tmp_path)]
    assert "--model" not in argv and len(argv) == 5  # no model, no prompt
    with_model = launch_argv("claude_code", "hi", cfg(), INFO, tmp_path, model="sonnet")
    assert with_model[-3:] == ["--model", "sonnet", "hi"]


def test_claude_hook_command_quotes_paths_with_spaces() -> None:
    settings = claude_settings(Path("/my repo"), "/py thon")
    assert "'/my repo'" in settings["statusLine"]["command"]  # type: ignore[index]
    assert "'/py thon'" in settings["statusLine"]["command"]  # type: ignore[index]


def test_codex_argv(tmp_path: Path) -> None:
    argv = launch_argv(
        "codex",
        "go",
        cfg(allow_web=True),
        INFO,
        tmp_path,
        model="gpt-6-luna",
        reasoning_effort="low",
        python="/py",
    )
    assert argv[:4] == ["codex", "-C", str(tmp_path), "--search"]
    assert argv[argv.index("-m") + 1] == "gpt-6-luna"
    assert 'model_reasoning_effort="low"' in argv
    notify = next(a for a in argv if a.startswith("notify="))
    assert json.loads(notify.removeprefix("notify=")) == [
        "/py",
        "-m",
        "codebaton.hooks",
        "codex-notify",
        str(tmp_path),
    ]
    assert argv[-1] == "go"
    plain = launch_argv("codex", "", cfg(), INFO, tmp_path)
    assert "--search" not in plain and "-m" not in plain
    # Codex gets the same notes conventions as Claude, without touching AGENTS.md.
    assert plain[-1] == f"developer_instructions={json.dumps(conventions(tmp_path))}"


def test_conventions_point_at_notes_and_project_agents_md(tmp_path: Path) -> None:
    text = conventions(tmp_path)
    assert ".codebaton/handoff.md" in text and "AGENTS.md" not in text
    (tmp_path / "AGENTS.md").write_text("# our own rules\n", encoding="utf-8")
    assert "AGENTS.md; follow them" in conventions(tmp_path)
    (tmp_path / "router.yaml").write_text("providers: []\n", encoding="utf-8")  # a 0.1 project
    assert "HANDOFF.md holds" in conventions(tmp_path)


def test_ollama_argv(tmp_path: Path) -> None:
    assert launch_argv("ollama", "", cfg(ollama=OllamaConfig(model="qwen")), INFO, tmp_path) == [
        "ollama",
        "run",
        "qwen",
    ]
    assert launch_argv("ollama", "", cfg(ollama=OllamaConfig()), INFO, tmp_path)[-1] == "llama3.1"


def test_ollama_runs_through_codex_agent_when_available(tmp_path: Path) -> None:
    argv = launch_argv(
        "ollama",
        "hi",
        cfg(ollama=OllamaConfig(model="gpt-oss:20b")),
        INFO,
        tmp_path,
        python="/py",
        ollama_via_codex=True,
    )
    assert argv[:6] == ["codex", "--oss", "--local-provider", "ollama", "-m", "gpt-oss:20b"]
    assert any(a.startswith("notify=") for a in argv) and argv[-1] == "hi"
    menu = build_menu([], cfg(ollama=OllamaConfig()), INFO, which=everything)
    assert "via Codex" in menu[0].label and "edits code" in menu[0].label


def test_ollama_model_not_downloaded_is_unavailable() -> None:
    menu = build_menu(
        [],
        cfg(ollama=OllamaConfig(model="gpt-oss:20b")),
        OllamaInfo(True, ["qwen3:8b"]),
        which=everything,
    )
    assert not menu[0].available and "gpt-oss:20b not installed" in menu[0].label
    ok = build_menu(
        [],
        cfg(ollama=OllamaConfig(model="llama3.1")),
        OllamaInfo(True, ["llama3.1:latest"]),
        which=everything,
    )
    assert ok[0].available


def test_ollama_chat_mode_label() -> None:
    menu = build_menu(
        [],
        cfg(ollama=OllamaConfig(model="llama3.2:1b", mode="chat")),
        OllamaInfo(True, ["llama3.2:1b"]),
        which=everything,
    )
    assert "chat (answers in seconds" in menu[0].label and menu[0].available
