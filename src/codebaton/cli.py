"""codebaton CLI: start (default: open an agent with routing), init, run, status."""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated

import typer
import yaml

from codebaton import monitor, report, update_check
from codebaton.config import (
    STATE_DIR,
    TIER_ORDER,
    ConfigError,
    RouterConfig,
    apply_org_policy,
    default_model_routing,
    load_model_routing,
    load_org_policy,
    load_router_config,
)
from codebaton.core.audit import AuditLog
from codebaton.core.budget import BudgetManager, ProviderUsage
from codebaton.core.handoff import HandoffStore
from codebaton.core.model_routing import HaikuClassifier, native_model
from codebaton.core.paths import ProjectFiles
from codebaton.core.policy import terminal_confirm
from codebaton.core.router import Orchestrator, select_provider
from codebaton.core.usage_cache import UsageCache
from codebaton.discovery import codex_tiers, discover_codex_models
from codebaton.hooks import (
    SESSION_ENV,
    SessionState,
    claim_legacy_session,
    end_session,
    label,
    new_session_id,
    other_live_sessions,
    save_session,
)
from codebaton.launcher import (
    MenuOption,
    build_menu,
    detect_ollama,
    launch_argv,
    next_agent,
    session_prompt,
)
from codebaton.local_models import (
    RECOMMENDED_MODEL,
    Assessment,
    ModelEstimate,
    agent_variant_name,
    assess,
    choices,
    free_memory_gb,
    load_estimate,
    modelfile,
    ollama_running,
    registry_estimate,
    rough_estimate,
    save_estimate,
    set_router_model,
    start_ollama_server,
    stop_ollama_server,
    total_memory_gb,
)
from codebaton.plugins.base import RunContext, Task
from codebaton.plugins.registry import (
    PluginError,
    make_adapter,
    make_executor,
    make_usage_reader,
)

HELP = """Use Claude Code, Codex and Ollama as one tool: codebaton opens the real CLI
and switches agent when one reaches its usage threshold.

Everyday use (run inside your project folder):

\b
  codebaton              show usage, then open the recommended agent
  codebaton use claude   open Claude Code directly (also: codex, ollama)
  codebaton status       usage of each agent vs its threshold
  codebaton watch        live usage with reset countdowns (Ctrl+C to stop)
  codebaton report       sessions, hours and hand-overs per agent (--json, --csv)
  codebaton update       update codebaton (or: codebaton update 0.2.0)

\b
First time in a project? codebaton offers to set it up (same as `init`).
Unattended one-off task (scripts, overnight)? codebaton run "<task>"
Settings live in .codebaton/config.yaml. Details: codebaton COMMAND --help"""

app = typer.Typer(
    add_completion=False,
    help=HELP,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
)

AGENT_ALIASES = {
    "claude": "claude_code",
    "claude_code": "claude_code",
    "codex": "codex",
    "ollama": "ollama",
}

ROUTER_TEMPLATE = """\
# codebaton config. Never put secrets here: keys come from env vars or the OS keychain.
providers:            # preference order: first provider under its cap wins
  - name: claude_code
    cap_percent: 50   # % used (as /usage shows it) at which codebaton hands over
  - name: codex
    cap_percent: 50
# Changes here apply to an open session from its next reply.
claude_model: opusplan  # Opus while planning, Sonnet while coding. Or: sonnet, opus, default
profile: per_session  # overnight | per_session | strict
executor: local
# Extra permissions for unattended `codebaton run` (and Codex web search). Off by
# default; set to true if you trust the agents in this repo. `strict` ignores them.
allow_web: false          # agents may browse / search the web
allow_push: false         # agents may run `git push`
allow_all_commands: false # agents may run any shell command (npm, python, ...)
warn_margin_percent: 5    # this close to a threshold, the agent is asked for a full handoff
git_checkpoint: true      # commit a checkpoint after every agent reply
ollama:               # local model, shown in the agent menu; runs through Codex's agent
  enabled: true
  # model: llama3.2:1b   # set by `codebaton install-model`; default: first installed
# gates: ["uv run pytest -q"]   # optional checks after each task; failure retries one tier up
"""


def _git_root(path: Path) -> Path | None:
    """Top folder of the git repository containing ``path``, or None outside git."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=path,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:  # git not installed
        return None
    return Path(out.stdout.strip()).resolve() if out.returncode == 0 else None


def _repo(repo: Path | None) -> Path:
    """--repo if given; otherwise the git repo around the current folder (or the folder)."""
    if repo is not None:
        return repo.resolve()
    cwd = Path.cwd().resolve()
    return _git_root(cwd) or cwd


def _ensure_setup(repo: Path) -> None:
    """First use in a folder: offer to set it up. Older projects: offer to tidy their files."""
    files = ProjectFiles(repo)
    if files.configured:
        moves = files.legacy_moves()
        if moves:
            names = ", ".join(old.name for old, _ in moves)
            typer.secho(
                f"codebaton now keeps its files in {STATE_DIR}/ so they never clash with "
                f"your project's own files.\nThis project still has them in the top folder: "
                f"{names}.",
                fg=typer.colors.CYAN,
            )
            if typer.confirm(f"Move them into {STATE_DIR}/?", default=True):
                for line in files.migrate():
                    typer.echo(f"  moved {line}")
                typer.echo()
        return
    typer.echo(f"{repo} is not set up for codebaton yet.")
    if _git_root(repo) is None:
        typer.secho(
            "Warning: this folder is not a git repository. codebaton saves progress as git\n"
            "commits, so there would be no checkpoints. Usually you want to `cd` into a\n"
            "project first (or run `git init`).",
            fg=typer.colors.YELLOW,
        )
        if not typer.confirm("Set up this folder anyway?", default=False):
            raise typer.Exit(0)
    elif not typer.confirm(
        f"Set it up now? (creates a {STATE_DIR}/ folder; your files are not touched)",
        default=True,
    ):
        raise typer.Exit(0)
    init(repo=repo)
    typer.echo()


def _load(repo: Path) -> RouterConfig:
    try:
        return _with_org_policy(load_router_config(ProjectFiles(repo).config))
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc


def _with_org_policy(config: RouterConfig) -> RouterConfig:
    """Enforce the machine-wide organisation policy, if one is installed."""
    found = load_org_policy()
    if found is None:
        return config
    policy, path = found
    config, notes = apply_org_policy(config, policy)
    if notes:
        typer.secho(f"Organisation policy ({path}): {'; '.join(notes)}", fg="cyan", err=True)
    return config


def _budget(repo: Path, config: RouterConfig) -> BudgetManager:
    readers = {p.name: make_usage_reader(p) for p in config.providers}
    return BudgetManager(config.providers, readers, repo / STATE_DIR, usage_cache=UsageCache())


RepoOpt = Annotated[
    Path | None, typer.Option("--repo", help="Repository (default: the git repo you are in).")
]


def _print_version(value: bool) -> None:
    if value:
        from codebaton import __version__

        typer.echo(f"codebaton {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def _default(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version", "-V", callback=_print_version, is_eager=True, help="Show version."
        ),
    ] = False,
) -> None:
    """Bare `codebaton` opens an agent session (same as `codebaton start`)."""
    if ctx.invoked_subcommand is None:
        start(task=None, agent=None, model=None, chat=False, repo=None)


def _print_usage(usages: list[ProviderUsage]) -> None:
    typer.secho("codebaton", bold=True)
    for u in usages:
        flag = "rate-limited" if u.exhausted else ("ok" if u.under_cap else "over threshold")
        color = typer.colors.GREEN if u.under_cap else typer.colors.YELLOW
        typer.secho(
            f"  {u.name:<12} {u.percent:5.1f}% used / {u.cap_percent:.0f}% threshold  "
            f"{flag:<15} [{u.note}]",
            fg=color,
        )
    typer.echo()


def _choose(options: list[MenuOption]) -> MenuOption:
    default = next((i for i, o in enumerate(options, 1) if o.recommended), None)
    typer.echo("Which agent?")
    for i, option in enumerate(options, 1):
        mark = "  <- recommended" if option.recommended else ""
        color = None if option.available else typer.colors.BRIGHT_BLACK
        typer.secho(f"  {i}) {option.label}{mark}", fg=color)
    typer.echo("  q) quit")
    while True:
        raw = typer.prompt("Choose (Enter = recommended)", default=str(default) if default else "q")
        if raw.strip().lower() in {"q", "quit"}:
            raise typer.Exit(0)
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            choice = options[int(raw) - 1]
            if choice.available:
                return choice
            typer.secho("That one is not available (see the note next to it).", fg="yellow")
        else:
            typer.secho(f"Type a number from 1 to {len(options)}, or q.", fg="yellow")


def _session_summary(store: HandoffStore, start_sha: str | None) -> list[str]:
    """Files changed since the session started (from git, no tokens)."""
    if not start_sha:
        return []
    out = (
        subprocess.run(
            ["git", "diff", "--stat", "--stat-width=80", f"{start_sha}..HEAD"],
            cwd=store.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        .stdout.strip()
        .splitlines()
    )
    return out[:-1][:15] if len(out) > 1 else []


def _run_agent(argv: list[str], cwd: Path) -> int:
    """Hand the terminal to the agent's own CLI and wait until the user exits it."""
    return subprocess.run(argv, cwd=cwd, check=False).returncode


def _which_limit(usage: ProviderUsage) -> str:
    """' on the 5-hour limit' / ' on the weekly limit', read from the usage note."""
    import re

    names = {"5h": "5-hour", "week": "weekly"}
    over = [
        names[m.group(1)]
        for m in re.finditer(r"\b(5h|week) (\d+(?:\.\d+)?)%", usage.note)
        if float(m.group(2)) >= usage.cap_percent
    ]
    if not over:
        return ""
    return " on the " + " and ".join(over) + (" limits" if len(over) > 1 else " limit")


def _save_session_state(root: Path, state: SessionState, session_id: str) -> None:
    """This session's own file, plus the shared legacy file as a fallback for hooks that
    don't receive CODEBATON_SESSION (there the last session opened wins, as before)."""
    save_session(root, state, session_id)
    with contextlib.suppress(OSError):  # the fallback must never stop a session opening
        claim_legacy_session(root, state, session_id)


def _head(repo: Path) -> str | None:
    if not (repo / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=False
    )
    return result.stdout.strip() or None


@app.command()
def start(
    task: Annotated[
        str | None, typer.Argument(help="Optional first message for the agent.")
    ] = None,
    agent: Annotated[
        str | None,
        typer.Option("--agent", "-a", help="Open this agent directly: claude, codex, ollama."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", "-m", help="Start on a tier: haiku, sonnet or opus."),
    ] = None,
    chat: Annotated[
        bool,
        typer.Option("--chat", help="Ollama only: plain chat (answers in seconds, no file edits)."),
    ] = False,
    repo: RepoOpt = None,
) -> None:
    """Show usage and open the recommended agent's real CLI (the default command)."""
    root = _repo(repo)
    _ensure_setup(root)
    config = _load(root)
    if config.git_checkpoint and not (root / ".git").exists():
        typer.secho(
            "Not a git repository: no checkpoints will be saved. Run `git init` to turn them "
            "on, or set git_checkpoint: false to hide this.",
            fg=typer.colors.YELLOW,
        )
    if model and model not in TIER_ORDER:
        typer.secho("--model must be haiku, sonnet or opus.", fg=typer.colors.RED, err=True)
        raise typer.Exit(2)
    try:
        routing = load_model_routing(ProjectFiles(root).model_routing)
        budget = _budget(root, config)
    except (ConfigError, PluginError) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    known = {p.name: p for p in config.providers}
    agent = AGENT_ALIASES.get(agent, agent) if agent else None
    if agent and agent not in {*known, "ollama"}:
        typer.secho(
            f"Unknown agent '{agent}'. Choose from: {', '.join(known)}, ollama.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(2)

    store = HandoffStore(root)
    audit = AuditLog(root / STATE_DIR / "audit.jsonl")
    ollama = detect_ollama()
    takeover_from: str | None = None
    pick = agent
    while True:
        usages = budget.all_usage()
        _print_usage(usages)
        options = build_menu(usages, config, ollama)
        if pick is not None:
            choice = (
                next(o for o in options if o.key == pick)
                if any(o.key == pick for o in options)
                else None
            )
            if choice is None or not choice.available:
                typer.secho(f"{pick} is not available.", fg=typer.colors.RED, err=True)
                raise typer.Exit(2)
        else:
            choice = _choose(options)
        usage = next((u for u in usages if u.name == choice.key), None)
        if (
            usage
            and not usage.under_cap
            and takeover_from is None
            and not typer.confirm(
                f"{choice.key} is over its threshold{_which_limit(usage)} ({usage.percent:.0f}% / "
                f"{usage.cap_percent:.0f}%). Use it anyway?",
                default=False,
            )
        ):
            raise typer.Exit(0)

        name = choice.key
        nxt = next_agent(usages, name) if name in known else None
        session_id = new_session_id(name)
        others = other_live_sessions(root, session_id)
        if others:
            typer.secho(
                f"Another codebaton session ({', '.join(label(a) for a in others)}) is open in "
                "this project. Each keeps its own status line, but a checkpoint from either "
                "can include the other's edits; one session per project is safest.",
                fg=typer.colors.YELLOW,
            )
        if name in known:
            _save_session_state(
                root,
                SessionState(
                    agent=name,
                    cap=known[name].cap_percent,
                    warn_margin=config.warn_margin_percent,
                    next_agent=nxt,
                    git_checkpoint=config.git_checkpoint,
                ),
                session_id,
            )
            budget.record_run(name)
        native, effort = (
            native_model(routing, known[name].adapter_name, model)
            if model and name in known
            else ("", None)
        )
        if not native and name == "claude_code" and config.claude_model != "default":
            native = config.claude_model  # e.g. opusplan; --model picks a tier instead
        mode = "chat" if chat else (config.ollama.mode if config.ollama else "agent")
        via_codex = name == "ollama" and mode == "agent" and shutil.which("codex") is not None
        server = None
        if name == "ollama":
            local = (config.ollama.model if config.ollama else None) or (
                ollama.models[0] if ollama.models else ""
            )
            if not _memory_check(local, ollama_models_gb().get(local)):
                raise typer.Exit(0)
            _save_session_state(
                root,
                SessionState(
                    agent="ollama",
                    cap=100,
                    warn_margin=0,
                    next_agent=None,
                    git_checkpoint=config.git_checkpoint,
                ),
                session_id,
            )
            server = start_ollama_server(root / STATE_DIR / "ollama.log")
            if server is None and not ollama_running():
                typer.secho(
                    "Could not start Ollama. Try: ollama serve", fg=typer.colors.RED, err=True
                )
                end_session(root, session_id)
                raise typer.Exit(1)
            if via_codex:
                typer.secho(
                    "Local model via Codex: the first reply takes about a minute, because "
                    "Codex sends ~47K tokens of instructions. For instant answers: "
                    "codebaton use ollama --chat",
                    fg=typer.colors.YELLOW,
                )
        prompt = (
            session_prompt(task, takeover_from, store.handoff_name)
            if name != "ollama" or via_codex
            else ""
        )
        argv = launch_argv(
            name,
            prompt,
            config,
            ollama,
            root,
            model=native,
            reasoning_effort=effort,
            ollama_via_codex=via_codex,
        )
        audit.record(
            "session_start",
            provider=name,
            model=native or "(cli default)",
            takeover_from=takeover_from,
            next_agent=nxt,
        )
        start_sha = _head(root)
        before = store.snapshot()
        store.save_baseline()  # checkpoints will leave already-uncommitted work alone

        where = f" on {native}" if native else ""
        typer.secho(
            f"Opening {name}{where}. Exit it normally (/exit) to come back here.\n",
            fg=typer.colors.GREEN,
        )
        # The agent passes its environment on to the hooks it runs, so they find this
        # session's own state file even when another session is open in the same project.
        previous_env = os.environ.get(SESSION_ENV)
        os.environ[SESSION_ENV] = session_id
        try:
            code = _run_agent(argv, root)
        except FileNotFoundError as exc:
            typer.secho(f"Could not start {argv[0]}: not on PATH.", fg=typer.colors.RED, err=True)
            raise typer.Exit(127) from exc
        except KeyboardInterrupt:
            code = 130
        finally:
            if previous_env is None:
                os.environ.pop(SESSION_ENV, None)
            else:
                os.environ[SESSION_ENV] = previous_env
            end_session(root, session_id)
            if name == "ollama":
                stop_ollama_server(server)  # only stops a server this session started
        audit.record("session_end", provider=name, exit_code=code)

        # Default behaviour after every session: save a checkpoint (free, no tokens).
        sha = (
            store.checkpoint_turn(f"chore(codebaton): end of {name} session")
            if (config.git_checkpoint)
            else None
        )
        changed = _session_summary(store, start_sha)
        if changed and not store.agent_updated(before)[0] and name != "ollama":
            # Safety net: the agent changed files but never updated the handoff notes.
            with store.handoff_path.open("a", encoding="utf-8") as fh:
                fh.write(
                    f"\n## Last session ({name}, written by codebaton)\n"
                    "Files changed (see git log for details):\n"
                    + "\n".join(f"- {line.strip()}" for line in changed)
                    + "\n"
                )
            sha = store.checkpoint_turn("chore(codebaton): handoff note") or sha
        if sha:
            typer.echo(f"Checkpoint saved: {sha[:12]}")

        if name not in known:
            break
        after = budget.usage(name)
        over = after.exhausted or not after.under_cap
        nxt = next_agent(budget.all_usage(), name)
        if over and nxt:
            typer.secho(
                f"\n{name} reached its threshold{_which_limit(after)} ({after.percent:.0f}% / "
                f"{after.cap_percent:.0f}%).",
                fg=typer.colors.YELLOW,
            )
            if typer.confirm(
                f"Continue in {nxt}? It will pick up from {store.handoff_name}.", default=True
            ):
                audit.record("switch", from_provider=name, to_provider=nxt, percent=after.percent)
                store.append_decision(
                    "codebaton",
                    f"switched {name} -> {nxt} at {after.percent:.0f}% of {after.cap_percent:.0f}%",
                )
                takeover_from, pick, task = name, nxt, None
                continue
        elif over:
            typer.secho(
                f"{name} is over its threshold and no other agent is available.",
                fg=typer.colors.YELLOW,
            )
        break
    typer.echo(f"Done. Progress is in {store.handoff_name} and git log.")


@app.command()
def use(
    agent: Annotated[str, typer.Argument(help="claude, codex or ollama.")],
    task: Annotated[
        str | None, typer.Argument(help="Optional first message for the agent.")
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", "-m", help="Start on a tier: haiku, sonnet or opus."),
    ] = None,
    chat: Annotated[
        bool,
        typer.Option("--chat", help="Ollama only: plain chat (answers in seconds, no file edits)."),
    ] = False,
    repo: RepoOpt = None,
) -> None:
    """Open a specific agent: codebaton use claude | codex | ollama [--chat]."""
    if agent.lower() not in AGENT_ALIASES:
        typer.secho(
            f"Unknown agent '{agent}'. Use: claude, codex or ollama.", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(2)
    start(task=task, agent=AGENT_ALIASES[agent.lower()], model=model, chat=chat, repo=repo)


def ollama_models_gb() -> dict[str, float]:
    """Installed Ollama models and their sizes in GB, from `ollama list`."""
    try:
        out = subprocess.run(
            ["ollama", "list"], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    sizes: dict[str, float] = {}
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4:
            try:
                value = float(parts[2])
            except ValueError:
                continue
            sizes[parts[0]] = value / 1000 if parts[3].upper() == "MB" else value
    return sizes


def _show_assessment(title: str, estimate: ModelEstimate, verdict: Assessment) -> None:
    color = {"ok": typer.colors.GREEN, "tight": typer.colors.YELLOW, "too_big": typer.colors.RED}[
        verdict.level
    ]
    how = "" if estimate.exact else " (rough estimate)"
    typer.echo(f"\n{title}")
    typer.echo(f"  model:            {estimate.name}")
    if estimate.download_gb:
        typer.echo(f"  download size:    {estimate.download_gb:.1f} GB")
    typer.echo(
        f"  memory needed:    ~{verdict.need_gb:.1f} GB while running{how} "
        f"({estimate.context // 1024}K context for Codex)"
    )
    free = f"{verdict.free_gb:.1f} GB" if verdict.free_gb is not None else "unknown"
    typer.echo(f"  your Mac:         {verdict.total_gb:.0f} GB total, {free} free right now")
    label = {
        "ok": "fits comfortably",
        "tight": "tight: close other apps first",
        "too_big": "too big: your Mac may freeze",
    }[verdict.level]
    typer.secho(f"  verdict:          {label}", fg=color, bold=True)


def _memory_check(local_name: str, size_gb: float | None) -> bool:
    """Before loading a local model: show the memory picture and ask unless it clearly fits."""
    estimate = load_estimate(local_name) or (
        rough_estimate(local_name, size_gb) if size_gb else None
    )
    if estimate is None:
        return True
    verdict = assess(estimate.need_gb, total_memory_gb(), free_memory_gb())
    if verdict.level == "ok":
        typer.secho(f"Memory check: {verdict.summary()}", fg=typer.colors.GREEN)
        return True
    _show_assessment("Memory check before loading the local model", estimate, verdict)
    return typer.confirm("Load it anyway?", default=False)


def _pick_model() -> str:
    """Show the curated models, judged against this Mac, and let the user choose one."""
    total = total_memory_gb()
    free = free_memory_gb()
    typer.echo("Checking models in the Ollama library (nothing is downloaded yet)...")
    rows = choices(total)
    free_text = f", {free:.1f} GB free right now" if free is not None else ""
    typer.echo(f"\nYour Mac: {total:.0f} GB total{free_text}\n")
    labels = {
        "ok": "fits",
        "tight": "tight",
        "too_big": "too big for this Mac",
        "unknown": "size unknown",
    }
    colors = {
        "ok": typer.colors.GREEN,
        "tight": typer.colors.YELLOW,
        "too_big": typer.colors.RED,
        "unknown": None,
    }
    default = 1
    for i, row in enumerate(rows, 1):
        sizes = (
            f"{row.estimate.download_gb:4.1f} GB download, ~{row.estimate.need_gb:4.1f} GB running"
            if row.estimate
            else "sizes unavailable"
        )
        mark = "  <- recommended" if row.recommended else ""
        default = i if row.recommended else default
        typer.secho(
            f"  {i}) {row.name:<16} {sizes}   {labels[row.fit]:<20} ({row.note}){mark}",
            fg=colors[row.fit],
        )
    typer.echo("  or type any Ollama model name\n")
    raw = str(typer.prompt("Choose", default=str(default))).strip()
    if raw.isdigit() and 1 <= int(raw) <= len(rows):
        return rows[int(raw) - 1].name
    return raw


@app.command("install-model")
def install_model(
    name: Annotated[
        str | None,
        typer.Argument(help="Ollama model to install. Leave out to pick from a list."),
    ] = None,
    repo: RepoOpt = None,
) -> None:
    """Install a local model safely: shows download size and memory needed, then asks."""
    if shutil.which("ollama") is None:
        typer.secho(
            "Ollama is not installed. Install it with: brew install ollama && "
            "brew services start ollama",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(2)
    if name is None:
        name = _pick_model()
    typer.echo(f"Checking {name} in the Ollama library (nothing is downloaded yet)...")
    try:
        estimate = registry_estimate(name)
    except Exception as exc:
        typer.secho(f"Could not look up {name}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    if estimate.max_context is not None and estimate.max_context < estimate.context:
        typer.secho(
            f"{name} supports at most {estimate.max_context:,} tokens of context, but Codex "
            f"needs about {estimate.context:,}. It would not work as a coding agent here. "
            f"Try {RECOMMENDED_MODEL}.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(2)
    verdict = assess(estimate.need_gb, total_memory_gb(), free_memory_gb())
    _show_assessment("Before installing", estimate, verdict)
    if not typer.confirm(
        f"\nDownload {name} ({estimate.download_gb:.1f} GB) now?",
        default=verdict.level != "too_big",
    ):
        typer.echo("Nothing was downloaded.")
        raise typer.Exit(0)

    server = start_ollama_server(_repo(repo) / STATE_DIR / "ollama.log")
    try:
        _pull_and_prepare(name, estimate, _repo(repo))
    finally:
        stop_ollama_server(server)


def _pull_and_prepare(name: str, estimate: ModelEstimate, root: Path) -> None:
    if subprocess.run(["ollama", "pull", name], check=False).returncode != 0:
        typer.secho(
            "Download failed; run the command again to resume.", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(1)
    variant = agent_variant_name(name)
    state = root / STATE_DIR
    state.mkdir(parents=True, exist_ok=True)
    spec = state / "Modelfile.agent"
    spec.write_text(modelfile(name, estimate.context), encoding="utf-8")
    created = subprocess.run(
        ["ollama", "create", variant, "-f", str(spec)], capture_output=True, text=True, check=False
    )
    if created.returncode != 0:
        typer.secho(
            f"Could not create {variant}: {created.stderr[-300:]}", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(1)
    save_estimate(variant, estimate)
    save_estimate(name, estimate)
    files = ProjectFiles(root)
    if files.configured:
        set_router_model(files.config, variant)
        typer.echo(f"{files.rel(files.config)} now uses {variant} for Ollama.")
    typer.secho(
        f"\nInstalled. Try it with: codebaton use ollama   ({variant}: "
        f"{name} with a {estimate.context // 1024}K context, no extra disk)",
        fg=typer.colors.GREEN,
    )


@app.command("help")
def help_(ctx: typer.Context) -> None:
    """Show this help."""
    typer.echo(ctx.parent.get_help() if ctx.parent else HELP)


@app.command()
def init(repo: RepoOpt = None) -> None:
    """One-time setup of a project (codebaton also offers this on first use)."""
    root = _repo(repo)
    files = ProjectFiles(root)
    files.state.mkdir(parents=True, exist_ok=True)
    created = HandoffStore(root).init_files()
    if not files.config.exists():
        files.config.write_text(ROUTER_TEMPLATE, encoding="utf-8")
        created.append(files.rel(files.config))
    if not files.model_routing.exists():
        routing = default_model_routing().model_dump(mode="json")
        models = discover_codex_models()
        routing["provider_tiers"]["codex"] = codex_tiers(models)
        header = (
            '# Model tiers for autopilot runs (`codebaton run "<task>"`) and --model.\n'
            "# The task decides the tier; normal sessions use claude_model in config.yaml.\n"
            "# Rule: when in doubt, go up a tier, never down.\n"
        )
        if models:
            header += (
                "# Codex models found for this account (from ~/.codex/models_cache.json):\n#   "
                + ", ".join(models.slugs)
                + "\n# Codex tiers: top = opus, medium = sonnet, light = haiku. Edit freely.\n"
            )
        else:
            header += "# Codex models not found; empty model = Codex CLI default.\n"
        files.model_routing.write_text(
            header + yaml.safe_dump(routing, sort_keys=False), encoding="utf-8"
        )
        created.append(files.rel(files.model_routing))
    if not files.legacy:
        files.update_gitignore()
    typer.echo("Created: " + ", ".join(created) if created else "Everything already exists.")


@app.command()
def run(
    task: Annotated[str, typer.Argument(help="Plain-English coding task.")],
    model: Annotated[
        str | None, typer.Option("--model", help="Pin tier: haiku|sonnet|opus.")
    ] = None,
    task_type: Annotated[
        str | None, typer.Option("--type", help="Task type, e.g. write_tests.")
    ] = None,
    path: Annotated[list[str] | None, typer.Option("--path", help="File the task touches.")] = None,
    repo: RepoOpt = None,
) -> None:
    """Autopilot: give one task to the best agent and run it unattended."""
    root = _repo(repo)
    config = _load(root)
    try:
        routing = load_model_routing(ProjectFiles(root).model_routing)
        executor = make_executor(config.executor)
        adapters = {p.name: make_adapter(p, executor) for p in config.providers}
        budget = _budget(root, config)
    except (ConfigError, PluginError) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    orchestrator = Orchestrator(
        repo=root,
        config=config,
        routing=routing,
        budget=budget,
        adapters=adapters,
        audit=AuditLog(root / STATE_DIR / "audit.jsonl"),
        executor=executor,
        confirm=terminal_confirm,
        classifier=HaikuClassifier(executor, root),
    )
    try:
        outcome = orchestrator.run(task, override=model, task_type=task_type, paths=path)
    except ValueError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    color = typer.colors.GREEN if outcome.status == "ok" else typer.colors.YELLOW
    typer.secho(outcome.message, fg=color)
    if outcome.attempts:
        typer.echo("Attempts: " + " -> ".join(outcome.attempts))
    if outcome.commit:
        typer.echo(f"Checkpoint: {outcome.commit[:12]}")
    raise typer.Exit(0 if outcome.status == "ok" else 1)


@app.command()
def status(
    repo: RepoOpt = None,
    refresh: Annotated[
        bool,
        typer.Option("--refresh", help="Make one tiny Claude Haiku call to fetch real usage."),
    ] = False,
) -> None:
    """Usage of each agent vs its threshold, and which one would open next."""
    root = _repo(repo)
    config = _load(root)
    if refresh:
        _refresh_claude_usage(root, config)
    try:
        usages = _budget(root, config).all_usage()
    except PluginError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    chosen = select_provider(usages, set())
    typer.echo(f"{'provider':<14}{'used':>8}{'cap':>8}  {'source':<12}note")
    for u in usages:
        mark = " <- next" if chosen and u.name == chosen.name else ""
        typer.echo(
            f"{u.name:<14}{u.percent:>7.1f}%{u.cap_percent:>7.0f}%  {u.source:<12}{u.note}{mark}"
        )
    typer.echo(f"Next: {chosen.name if chosen else 'none (all providers at or over cap)'}")


@app.command()
def update(
    version: Annotated[
        str | None,
        typer.Argument(help="A specific version, e.g. 0.2.0 (default: the latest)."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Only print the command it would run.")
    ] = False,
) -> None:
    """Update codebaton to the latest version (or install a specific one)."""
    if version is not None and update_check.parse_version(version) is None:
        typer.secho(f"Not a version number: {version} (expected e.g. 0.2.0)", fg="red", err=True)
        raise typer.Exit(2)
    current = update_check.installed_version() or "unknown"
    if update_check.is_editable_install():
        typer.echo(f"codebaton {current} runs from a source checkout; update it with `git pull`.")
        raise typer.Exit(0)
    argv = update_check.upgrade_argv(version)
    typer.echo(f"codebaton {current} -> {version or 'latest'}: {shlex.join(argv)}")
    if dry_run:
        return
    if shutil.which(argv[0]) is None and not Path(argv[0]).exists():
        typer.secho(f"{argv[0]} not found; run the command above yourself.", fg="red", err=True)
        raise typer.Exit(1)
    code = subprocess.run(argv, check=False).returncode
    raise typer.Exit(code)


@app.command()
def watch(
    interval: Annotated[
        int, typer.Option("--interval", "-n", min=2, help="Seconds between refreshes.")
    ] = 10,
    once: Annotated[bool, typer.Option("--once", help="Print once and exit.")] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Machine-readable output (implies --once).")
    ] = False,
    repo: RepoOpt = None,
) -> None:
    """Live usage of every agent: bars, thresholds and when each window resets."""
    root = _repo(repo)
    # Works in any folder: without a config, the default thresholds are shown.
    if ProjectFiles(root).configured:
        config = _load(root)
    else:
        try:
            config = _with_org_policy(_default_config())
        except ConfigError as exc:
            typer.secho(str(exc), fg=typer.colors.RED, err=True)
            raise typer.Exit(2) from exc
    if as_json:
        typer.echo(monitor.to_json(monitor.collect(config)))
        return
    try:
        while True:
            screen = monitor.render(monitor.collect(config))
            if once:
                typer.echo(screen)
                return
            stamp = time.strftime("%H:%M:%S")
            typer.echo(f"\033[2J\033[Hcodebaton watch · {stamp} · Ctrl+C to stop\n\n{screen}")
            time.sleep(interval)
    except KeyboardInterrupt:
        typer.echo()


@app.command("report")
def report_(
    since: Annotated[str, typer.Option("--since", help="Period: 24h, 7d, 4w or all.")] = "7d",
    as_json: Annotated[bool, typer.Option("--json", help="JSON output.")] = False,
    as_csv: Annotated[bool, typer.Option("--csv", help="CSV output (one row per agent).")] = False,
    repo: RepoOpt = None,
) -> None:
    """Usage report for this repository from its audit log."""
    root = _repo(repo)
    try:
        cutoff = report.parse_since(since, time.time())
    except ValueError as exc:
        typer.secho(f"--since: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    label = "all time" if since == "all" else f"last {since}"
    entries = AuditLog(root / STATE_DIR / "audit.jsonl").read()
    result = report.summarize(entries, cutoff, label)
    if as_json:
        typer.echo(report.to_json(result))
    elif as_csv:
        typer.echo(report.to_csv(result), nl=False)
    else:
        typer.echo(report.render(result))


def _default_config() -> RouterConfig:
    return RouterConfig.model_validate(yaml.safe_load(ROUTER_TEMPLATE))


def _refresh_claude_usage(root: Path, config: RouterConfig) -> None:
    """Claude reports usage with each reply; ask for a one-word reply to get fresh numbers."""
    budget = _budget(root, config)
    executor = make_executor(config.executor)
    for provider in config.providers:
        if provider.adapter_name != "claude_code":
            continue
        adapter = make_adapter(provider, executor)
        context = RunContext(
            "Reply with just: ok", "haiku", None, ["--permission-mode", "dontAsk"], 120
        )
        result = adapter.run(Task("usage probe", root), context)
        budget.record_usage(provider.name, result.usage)
        if not result.usage:
            typer.secho(
                f"{provider.name}: no usage reported ({result.detail[-200:]})",
                fg=typer.colors.YELLOW,
            )


# No lookup for these: `update` itself, and quick informational commands.
NO_UPDATE_COMMANDS = {"update", "help"}
NO_UPDATE_FLAGS = {"--help", "-h", "--version", "-V"}


def _wants_update_notice(argv: list[str]) -> bool:
    """Decided before the command runs: only in a terminal, and never for `update`, `help`,
    `--help` or `--version`. The command is the first argument that isn't an option, so
    options before it are handled and a task text like "help" later on doesn't count."""
    if not sys.stderr.isatty():
        return False
    args = argv[1:]
    command = next((a for a in args if not a.startswith("-")), None)
    return command not in NO_UPDATE_COMMANDS and not NO_UPDATE_FLAGS.intersection(args)


def _print_update_notice(lines: list[str]) -> None:
    if lines:
        typer.echo(err=True)
    for line in lines:
        typer.secho(line, fg=typer.colors.YELLOW, err=True)


def _finish_update_notice(check: update_check.BackgroundCheck | None) -> None:
    if check is not None:
        with contextlib.suppress(Exception):  # must never change how a command ends
            _print_update_notice(check.lines())


def main() -> None:
    """Run the CLI; like gh, end a successful command with the update notice if any."""
    check = update_check.BackgroundCheck() if _wants_update_notice(sys.argv) else None
    try:
        app()
    except SystemExit as done:
        # Only after a successful finish: not after Ctrl+C or errors.
        if done.code in (None, 0):
            _finish_update_notice(check)
        raise
    _finish_update_notice(check)  # app() returned normally (non-standalone use)


if __name__ == "__main__":
    main()
