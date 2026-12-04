"""Open the real agent CLI with routing attached (the default ``agent-router`` command).

The router never sits between you and the agent: it shows usage, picks (or lets you pick)
an agent, then hands the terminal to that agent's own interactive CLI, so every native
feature works at native speed. Routing comes from hooks added for that session only:

- Claude Code: ``claude --settings <json>`` adds a ``statusLine`` (live usage vs threshold)
  and a ``Stop`` hook (checkpoint, handoff request, threshold warning). ``--append-system-prompt``
  points Claude at AGENTS.md / HANDOFF.md, which Codex reads natively. Verified flags:
  ``--settings <file-or-json>``, ``--append-system-prompt``, ``--model``, ``[prompt]``
  (Claude Code 2.1.334). The user's own settings files are not modified.
- Codex: ``-c notify=[...]`` runs our hook after every turn (``notify`` must be a list;
  verified with codex 0.173.0), plus ``-C``, ``-m``, ``-c model_reasoning_effort``,
  ``--search`` and ``[PROMPT]``.
- Ollama: a local model driven by the Codex CLI's own agent (``codex --oss --local-provider
  ollama -m <model>``, flags verified with codex 0.173.0), so it can read, edit and run code
  like the cloud agents, with the same checkpoint hook. Without Codex installed, falls back to
  ``ollama run <model>``, a plain chat.
"""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_router.config import RouterConfig
from agent_router.core.budget import ProviderUsage

INTERACTIVE_BINARIES = {"claude_code": "claude", "codex": "codex"}

CLAUDE_CONVENTIONS = (
    "This repository uses shared notes for a multi-agent workflow (managed by agent-router): "
    "AGENTS.md holds the goal and conventions, HANDOFF.md the current state (Goal, Done, Next, "
    "Open questions). Read them before substantial work. After work that changes files, update "
    "HANDOFF.md's Done/Next in a line or two and keep the file short (under ~60 lines; move "
    "old detail to decisions.log); plain questions need no update. Do not make git "
    "commits yourself: agent-router saves a checkpoint after every reply."
)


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
    """Is Ollama installed, and which models are on disk (works while the server is off)."""
    from agent_router.local_models import installed_models

    which = which or shutil.which
    if which("ollama") is None:
        return OllamaInfo(False, [])
    return OllamaInfo(True, installed_models())


def build_menu(
    usages: list[ProviderUsage],
    config: RouterConfig,
    ollama: OllamaInfo,
    which: Callable[[str], str | None] | None = None,
    exclude: set[str] | None = None,
) -> list[MenuOption]:
    which = which or shutil.which
    exclude = exclude or set()
    options: list[MenuOption] = []
    recommended_set = False
    for u in usages:
        binary = INTERACTIVE_BINARIES.get(u.name, u.name)
        installed = which(binary) is not None
        if u.exhausted:
            state = "rate-limited"
        elif u.under_cap:
            state = "under threshold"
        else:
            state = "over threshold"
        label = (
            f"{u.name:<12} {u.percent:5.1f}% used / {u.cap_percent:.0f}% threshold, {state}"
            f"  [{u.note}]"
        )
        if not installed:
            label += f"  [not installed: '{binary}' not on PATH]"
        recommend = installed and u.under_cap and not recommended_set and u.name not in exclude
        recommended_set = recommended_set or recommend
        options.append(MenuOption(u.name, label, installed, recommend))
    if config.ollama is not None and config.ollama.enabled:
        model = config.ollama.model or (ollama.models[0] if ollama.models else None)
        if not ollama.installed:
            label, ok = "ollama       [not installed: 'ollama' not on PATH]", False
        elif model is None:
            label, ok = "ollama       [no local model yet: run 'agent-router install-model']", False
        elif not _downloaded(model, ollama.models):
            label, ok = (
                f"ollama       [{model} not installed: run 'agent-router install-model']",
                False,
            )
        elif config.ollama.mode == "chat":
            label, ok = (
                f"ollama       local model {model}, chat (answers in seconds, no edits)",
                True,
            )
        elif which("codex") is not None:
            label, ok = (
                f"ollama       local model {model} via Codex (edits code; first reply ~1 min)",
                True,
            )
        else:
            label, ok = f"ollama       local model {model}, free (chat only: install codex)", True
        recommend = ok and not recommended_set
        options.append(MenuOption("ollama", label, ok, recommend))
    return options


def _downloaded(model: str, models: list[str]) -> bool:
    """`ollama list` shows "name:tag"; a bare name means ":latest"."""
    wanted = model if ":" in model else f"{model}:latest"
    return wanted in models or model in models


def next_agent(
    usages: list[ProviderUsage],
    current: str,
    which: Callable[[str], str | None] | None = None,
) -> str | None:
    """First other installed agent under its threshold, in router.yaml order."""
    which = which or shutil.which
    for u in usages:
        if u.name == current or not u.under_cap:
            continue
        if which(INTERACTIVE_BINARIES.get(u.name, u.name)) is not None:
            return u.name
    return None


def session_prompt(task: str | None, takeover_from: str | None) -> str:
    """First message for a session. Empty for a fresh start, so the CLI opens instantly."""
    if takeover_from:
        text = (
            f"You are taking over this project from {takeover_from}, which reached its usage "
            "threshold. Read HANDOFF.md (and AGENTS.md if present) and continue where it left "
            "off. Start with a two-line summary of where things stand."
        )
        return f"{text} Then: {task}" if task else text
    return task or ""


def hook_command(python: str, *args: str) -> str:
    return " ".join(shlex.quote(a) for a in [python, "-m", "agent_router.hooks", *args])


def claude_settings(repo: Path, python: str) -> dict[str, object]:
    return {
        "statusLine": {"type": "command", "command": hook_command(python, "statusline", str(repo))},
        "hooks": {
            "Stop": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": hook_command(python, "claude-stop", str(repo)),
                        }
                    ]
                }
            ]
        },
    }


def launch_argv(
    key: str,
    prompt: str,
    config: RouterConfig,
    ollama: OllamaInfo,
    repo: Path,
    *,
    model: str = "",
    reasoning_effort: str | None = None,
    python: str = sys.executable,
    ollama_via_codex: bool = False,
) -> list[str]:
    if key == "claude_code":
        argv = [
            "claude",
            "--settings",
            json.dumps(claude_settings(repo, python)),
            "--append-system-prompt",
            CLAUDE_CONVENTIONS,
        ]
        if model:
            argv += ["--model", model]
        return [*argv, prompt] if prompt else argv
    if key == "codex":
        argv = ["codex", "-C", str(repo)]
        if config.allow_web:
            argv.append("--search")
        if model:
            argv += ["-m", model]
        if reasoning_effort:
            argv += ["-c", f'model_reasoning_effort="{reasoning_effort}"']
        notify = [python, "-m", "agent_router.hooks", "codex-notify", str(repo)]
        argv += ["-c", f"notify={json.dumps(notify)}"]  # a JSON string list is valid TOML
        return [*argv, prompt] if prompt else argv
    if key == "ollama":
        chosen = (config.ollama.model if config.ollama else None) or (
            ollama.models[0] if ollama.models else ""
        )
        if not ollama_via_codex:
            return ["ollama", "run", chosen]
        notify = [python, "-m", "agent_router.hooks", "codex-notify", str(repo)]
        argv = [
            "codex",
            "--oss",
            "--local-provider",
            "ollama",
            "-m",
            chosen,
            "-C",
            str(repo),
            "-c",
            f"notify={json.dumps(notify)}",
        ]
        return [*argv, prompt] if prompt else argv
    raise ValueError(f"no interactive launcher for '{key}'")
