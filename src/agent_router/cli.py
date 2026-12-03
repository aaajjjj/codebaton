"""agent-router CLI: start (interactive menu), init, run, status."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Annotated

import typer
import yaml

from agent_router.config import (
    MODEL_ROUTING_FILE,
    ROUTER_FILE,
    STATE_DIR,
    ConfigError,
    RouterConfig,
    default_model_routing,
    load_model_routing,
    load_router_config,
)
from agent_router.core.audit import AuditLog
from agent_router.core.budget import BudgetManager
from agent_router.core.handoff import HandoffStore
from agent_router.core.model_routing import HaikuClassifier
from agent_router.core.policy import terminal_confirm
from agent_router.core.router import Orchestrator, select_provider
from agent_router.discovery import codex_tiers, discover_codex_models
from agent_router.launcher import build_menu, detect_ollama, launch_argv, session_prompt
from agent_router.plugins.registry import (
    PluginError,
    make_adapter,
    make_executor,
    make_usage_reader,
)

app = typer.Typer(
    add_completion=False,
    help="Route coding tasks across agents by usage budget. With no command: start.",
)

ROUTER_TEMPLATE = """\
# agent-router config. Never put secrets here: keys come from env vars or the OS keychain.
providers:            # preference order: first provider under its cap wins
  - name: claude_code
    cap_percent: 50   # over 50% of the window -> switch to Codex
    usage:
      window_hours: 5
      # Claude's logs hold tokens, not percent. Set a per-window token budget to get a %;
      # without it the router counts its own runs (manual fallback).
      # token_budget: 20000000
  - name: codex
    cap_percent: 50
profile: per_session  # overnight | per_session | strict
executor: local
# Personal-use switches (the strict profile ignores them):
allow_web: true       # agents may browse / search the web
allow_push: true      # agents may run `git push`
ollama:               # local models; shown in `agent-router start` (chat only in v0)
  enabled: true
  # model: llama3.1   # default: first model from `ollama list`
# gates: ["uv run pytest -q"]   # optional checks after each task; failure retries one tier up
"""

GITIGNORE_LINES = [ROUTER_FILE, f"{STATE_DIR}/", ".env"]


def _repo(repo: Path | None) -> Path:
    return (repo or Path.cwd()).resolve()


def _load(repo: Path) -> RouterConfig:
    try:
        return load_router_config(repo / ROUTER_FILE)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc


def _budget(repo: Path, config: RouterConfig) -> BudgetManager:
    readers = {p.name: make_usage_reader(p) for p in config.providers}
    return BudgetManager(config.providers, readers, repo / STATE_DIR)


RepoOpt = Annotated[Path | None, typer.Option("--repo", help="Repository (default: cwd).")]


@app.callback(invoke_without_command=True)
def _default(ctx: typer.Context) -> None:
    """Bare `agent-router` opens the interactive menu."""
    if ctx.invoked_subcommand is None:
        start(task=None, repo=None)


@app.command()
def start(
    task: Annotated[
        str | None, typer.Argument(help="Optional first task to hand the agent.")
    ] = None,
    repo: RepoOpt = None,
) -> None:
    """Pick an agent from a menu (with live budgets) and open its own interactive CLI."""
    root = _repo(repo)
    config = _load(root)
    try:
        usages = _budget(root, config).all_usage()
    except PluginError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    ollama = detect_ollama()
    options = build_menu(usages, config, ollama)
    default = next((i for i, o in enumerate(options, 1) if o.recommended), None)

    typer.echo("Which agent do you want to use?\n")
    for i, option in enumerate(options, 1):
        mark = "  <- recommended" if option.recommended else ""
        color = None if option.available else typer.colors.BRIGHT_BLACK
        typer.secho(f"  {i}) {option.label}{mark}", fg=color)
    typer.echo("  q) quit\n")

    while True:
        raw = typer.prompt("Choose", default=str(default) if default else "q")
        if raw.strip().lower() in {"q", "quit"}:
            raise typer.Exit(0)
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            choice = options[int(raw) - 1]
            if choice.available:
                break
            typer.secho("That one is not available (see the note next to it).", fg="yellow")
        else:
            typer.secho(f"Type a number from 1 to {len(options)}, or q.", fg="yellow")

    over_cap = next((u for u in usages if u.name == choice.key and not u.under_cap), None)
    if over_cap and not typer.confirm(
        f"{choice.key} is over its threshold ({over_cap.percent:.0f}% / "
        f"{over_cap.cap_percent:.0f}%). Use it anyway?",
        default=False,
    ):
        raise typer.Exit(0)

    prompt = session_prompt(root, task) if choice.key != "ollama" else ""
    argv = launch_argv(choice.key, prompt, config, ollama, root)
    audit = AuditLog(root / STATE_DIR / "audit.jsonl")
    audit.record("interactive_session", provider=choice.key, argv=argv[:-1] if prompt else argv)
    if choice.key in {p.name for p in config.providers}:
        _budget(root, config).record_run(choice.key)
    store = HandoffStore(root)
    before = store.snapshot()

    typer.secho(f"\nStarting {argv[0]}... (exit it normally to come back here)\n", fg="green")
    try:
        code = subprocess.run(argv, cwd=root, check=False).returncode
    except FileNotFoundError as exc:
        typer.secho(f"Could not start {argv[0]}: not on PATH.", fg=typer.colors.RED, err=True)
        raise typer.Exit(127) from exc
    audit.record("interactive_session_end", provider=choice.key, exit_code=code)

    handoff_done, _ = store.agent_updated(before)
    if not handoff_done and choice.key != "ollama":
        typer.secho("Note: HANDOFF.md was not updated during this session.", fg="yellow")
    if (root / ".git").exists() and typer.confirm("Save a git checkpoint now?", default=True):
        sha = store.git_checkpoint(f"agent-router: checkpoint after {choice.key} session")
        audit.record("checkpoint", commit=sha)
        typer.echo(f"Checkpoint: {sha[:12]}" if sha else "Nothing to commit.")


@app.command()
def init(repo: RepoOpt = None) -> None:
    """Create router.yaml, model_routing.yaml, AGENTS.md, HANDOFF.md and decisions.log."""
    root = _repo(repo)
    created = HandoffStore(root).init_files()
    if not (root / ROUTER_FILE).exists():
        (root / ROUTER_FILE).write_text(ROUTER_TEMPLATE, encoding="utf-8")
        created.append(ROUTER_FILE)
    if not (root / MODEL_ROUTING_FILE).exists():
        routing = default_model_routing().model_dump(mode="json")
        models = discover_codex_models()
        routing["provider_tiers"]["codex"] = codex_tiers(models)
        header = "# Model tier routing. Rule: when in doubt, go up a tier, never down.\n"
        if models:
            header += (
                "# Codex models found for this account (from ~/.codex/models_cache.json):\n#   "
                + ", ".join(models.slugs)
                + "\n# Codex tiers: top = opus, medium = sonnet, light = haiku. Edit freely.\n"
            )
        else:
            header += "# Codex models not found; empty model = Codex CLI default.\n"
        (root / MODEL_ROUTING_FILE).write_text(
            header + yaml.safe_dump(routing, sort_keys=False), encoding="utf-8"
        )
        created.append(MODEL_ROUTING_FILE)
    gitignore = root / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
    missing = [line for line in GITIGNORE_LINES if line not in existing]
    if missing:
        with gitignore.open("a", encoding="utf-8") as fh:
            if existing and existing[-1].strip():
                fh.write("\n")
            fh.write("# agent-router\n" + "\n".join(missing) + "\n")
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
    """Route TASK to the first agent under its cap and run it headlessly."""
    root = _repo(repo)
    config = _load(root)
    try:
        routing = load_model_routing(root / MODEL_ROUTING_FILE)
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
def status(repo: RepoOpt = None) -> None:
    """Show each provider's percent used, cap, and which would be chosen next."""
    root = _repo(repo)
    config = _load(root)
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


def main() -> None:
    app()


if __name__ == "__main__":
    main()
