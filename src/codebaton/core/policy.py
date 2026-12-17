"""Policy engine: approval profiles compiled to each CLI's native permission flags.

Approvals classify actions (read, edit, run command, network, push), not tasks.

Profiles (v0):
- overnight:   no human prompt. Agent may edit files and run only allow-listed commands.
               Codex runs sandboxed (workspace-write) with approval_policy=never.
- per_session: same agent permissions; the human approves once per ``codebaton run``.
- strict:      the human approves every provider attempt; Claude gets no shell at all;
               web and push are always off.

Web access and ``git push`` are switches in .codebaton/config.yaml (``allow_web``, ``allow_push``),
off unless turned on.

Flags verified with ``claude --help`` (2.1.334) and ``codex exec --help`` (0.173.0).
Org-locked minimum profiles and the approval gateway are out of scope for v0.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from codebaton.config import Profile

CLAUDE_FILE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep"]
CLAUDE_WEB_TOOLS = ["WebFetch", "WebSearch"]
CLAUDE_PUSH = "Bash(git push:*)"


class PolicyError(ValueError):
    pass


def compile_flags(
    profile: Profile,
    adapter: str,
    allowed_commands: list[str],
    *,
    allow_web: bool = False,
    allow_push: bool = False,
    allow_all_commands: bool = False,
) -> list[str]:
    """Return the native permission arguments for ``adapter`` under ``profile``.

    ``allow_web`` / ``allow_push`` / ``allow_all_commands`` are personal-use switches from
    .codebaton/config.yaml. The strict profile ignores them.
    """
    if profile == "strict":
        allow_web = allow_push = allow_all_commands = False
    if adapter == "claude_code":
        allowed = list(CLAUDE_FILE_TOOLS)
        if allow_all_commands:
            allowed.append("Bash")  # any shell command (git push still follows allow_push)
        elif profile != "strict":
            allowed += [f"Bash({c}:*)" for c in allowed_commands]
        denied: list[str] = []
        (allowed if allow_web else denied).extend(CLAUDE_WEB_TOOLS)
        (allowed if allow_push else denied).append(CLAUDE_PUSH)
        # dontAsk denies anything not pre-approved instead of hanging on a prompt.
        mode = "acceptEdits" if profile == "per_session" else "dontAsk"
        flags = ["--permission-mode", mode, "--allowedTools", *allowed]
        if denied:
            flags += ["--disallowedTools", *denied]
        return flags
    if adapter == "codex":
        # Verified against codex 0.173.0 config parsing: sandbox_mode is one of
        # read-only|workspace-write|danger-full-access; approval_policy one of
        # untrusted|on-failure|on-request|granular|never; web_search one of
        # disabled|cached|indexed|live; network_access is a boolean. All passed as -c so
        # they work for both `codex exec` and `codex exec resume` (which has no -s).
        # Codex commands already run freely inside its workspace sandbox.
        flags = ["-c", 'sandbox_mode="workspace-write"', "-c", 'approval_policy="never"']
        if allow_web:
            flags += ["-c", 'web_search="live"']
        network = allow_web or allow_push  # push needs the network too
        flags += ["-c", f"sandbox_workspace_write.network_access={str(network).lower()}"]
        return flags
    raise PolicyError(f"no permission mapping for adapter '{adapter}'")


def needs_session_approval(profile: Profile) -> bool:
    return profile == "per_session"


def needs_attempt_approval(profile: Profile) -> bool:
    return profile == "strict"


Confirm = Callable[[str], bool]


def terminal_confirm(question: str) -> bool:
    """Ask on the terminal. No TTY means nobody can answer: default to pause (deny)."""
    if not sys.stdin.isatty():
        return False
    answer = input(f"{question} [y/N] ").strip().lower()
    return answer in {"y", "yes"}
