"""Interactive launcher: show each agent's budget, let the user pick, open the real CLI.

Unlike ``run`` (headless, one task), this hands the terminal to the agent's own
interactive CLI, so every native feature (slash commands, /model, plan mode, MCP, ...)
is available. The router only adds context: the agent is told to read AGENTS.md and
HANDOFF.md first and to update them before the session ends.

Verified interactive usage: ``claude [options] [prompt]`` (Claude Code 2.1.334) and
``codex [OPTIONS] [PROMPT]`` with ``--search`` for live web search (codex 0.173.0).
``ollama run <model>`` is a plain chat: it has no file or shell tools.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_router.config import RouterConfig
from agent_router.core.budget import ProviderUsage

INTERACTIVE_BINARIES = {"claude_code": "claude", "codex": "codex"}


@dataclass(frozen=True)
class MenuOption:
    key: str  # provider name, or "ollama"
    label: str
    available: bool  # binary installed (and, for ollama, a model exists)
    recommended: bool = False


@dataclass(frozen=True)
class OllamaInfo:
    installed: bool
    models: list[str]


def detect_ollama(which: Callable[[str], str | None] | None = None) -> OllamaInfo:
    which = which or shutil.which
    if which("ollama") is None:
        return OllamaInfo(False, [])
    try:
        out = subprocess.run(
            ["ollama", "list"], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return OllamaInfo(True, [])
    # `ollama list` prints a header row, then "NAME  ID  SIZE  MODIFIED" per model.
    models = [line.split()[0] for line in out.splitlines()[1:] if line.strip()]
    return OllamaInfo(True, models)


def build_menu(
    usages: list[ProviderUsage],
    config: RouterConfig,
    ollama: OllamaInfo,
    which: Callable[[str], str | None] | None = None,
) -> list[MenuOption]:
    which = which or shutil.which
    options: list[MenuOption] = []
    recommended_set = False
    for u in usages:
        binary = INTERACTIVE_BINARIES.get(u.name, u.name)
        installed = which(binary) is not None
        if u.exhausted:
            state = "rate-limited"
        elif u.under_cap:
            state = "under cap"
        else:
            state = "over cap"
        label = (
            f"Use {u.name:<12} (current {u.percent:.0f}% usage / {u.cap_percent:.0f}% "
            f"threshold, {state}, via {u.source})"
        )
        if not installed:
            label += f"  [not installed: '{binary}' not on PATH]"
        recommend = installed and u.under_cap and not recommended_set
        recommended_set = recommended_set or recommend
        options.append(MenuOption(u.name, label, installed, recommend))
    if config.ollama is not None and config.ollama.enabled:
        model = config.ollama.model or (ollama.models[0] if ollama.models else None)
        if not ollama.installed:
            label, ok = "Use ollama       [not installed: 'ollama' not on PATH]", False
        elif model is None:
            label, ok = "Use ollama       [no local models: run 'ollama pull <model>']", False
        else:
            label, ok = (
                f"Use ollama       (local model {model}, free; chat only, no file tools)",
                True,
            )
        recommend = ok and not recommended_set
        options.append(MenuOption("ollama", label, ok, recommend))
    return options


def session_prompt(repo: Path, task: str | None) -> str:
    has_memory = (repo / "HANDOFF.md").exists() or (repo / "AGENTS.md").exists()
    parts = []
    if has_memory:
        parts.append(
            "First read AGENTS.md and HANDOFF.md in this repo for the goal and the current "
            "state left by the previous agent."
        )
    if task:
        parts.append(f"Task: {task}")
    elif has_memory:
        parts.append("Then summarise where things stand in 3 bullets and wait for me.")
    if has_memory:
        parts.append(
            "Before we finish, rewrite HANDOFF.md (Goal, Done, Next, Open questions) and "
            "append one line to decisions.log."
        )
    return " ".join(parts)


def launch_argv(
    key: str, prompt: str, config: RouterConfig, ollama: OllamaInfo, repo: Path
) -> list[str]:
    if key == "claude_code":
        return ["claude", prompt] if prompt else ["claude"]
    if key == "codex":
        argv = ["codex", "-C", str(repo)]
        if config.allow_web:
            argv.append("--search")
        return [*argv, prompt] if prompt else argv
    if key == "ollama":
        model = (config.ollama.model if config.ollama else None) or (
            ollama.models[0] if ollama.models else ""
        )
        # ollama run takes no system context from files; the user chats directly.
        return ["ollama", "run", model]
    raise ValueError(f"no interactive launcher for '{key}'")
