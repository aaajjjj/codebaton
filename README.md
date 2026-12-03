# agent-router

Route coding tasks across coding agents by usage budget. `agent-router` takes a
plain-English task, picks the highest-preference agent that is still under its usage cap,
runs it headlessly in your repo, and keeps shared memory (`AGENTS.md`, `HANDOFF.md`,
`decisions.log`, git checkpoints) so the next agent can pick up where the last one stopped.
If an agent hits a rate limit mid-task, the router writes the handoff and retries on the
next agent.

v0 supports **Claude Code** and **Codex CLI** (plus **Ollama** in the interactive menu).
Status: pre-alpha.

## Install

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and the agent CLIs you want to
route between, installed and signed in (`claude`, and/or `codex` followed by `codex login`).
The router never handles your credentials: each CLI uses its own login, and API keys, if
you use them, stay in environment variables or the OS keychain.

```bash
uvx agent-router --help          # once published
# from source:
git clone <this repo> && cd agent-router
uv sync
uv run agent-router --help
```

## Configure

In the repo you want agents to work on:

```bash
agent-router init
```

This creates (only if missing):

| File | Purpose | Commit it? |
|---|---|---|
| `router.yaml` | provider order, caps, profile | no (gitignored) |
| `model_routing.yaml` | model tier rules; Codex models discovered from your account | yes |
| `AGENTS.md` | project goal and conventions for every agent | yes |
| `HANDOFF.md` | current state: goal, done, next, open questions | yes |
| `decisions.log` | one line per decision | yes |

`router.yaml`:

```yaml
providers:            # preference order: the first provider under its cap wins
  - name: claude_code
    cap_percent: 50   # over 50% of its usage window -> switch to Codex
    usage:
      window_hours: 5
      token_budget: 20000000   # optional, see below
  - name: codex
    cap_percent: 50
profile: per_session  # overnight | per_session | strict
executor: local
allow_web: true       # agents may browse / search the web (default false if omitted)
allow_push: true      # agents may run `git push` (default false if omitted)
ollama:
  enabled: true       # show Ollama in the `start` menu
# gates: ["uv run pytest -q"]  # optional; a failure retries once on the next tier up
```

**How usage is measured.** Codex's local logs record the server's own percent used, so
Codex numbers are exact. Claude Code's logs record only tokens, so set `token_budget` (the
tokens you treat as 100% of one window) to get a percentage. Without it the router counts
its own runs instead (`manual_runs_per_window`, default 20) and `status` says so. A rate
limit from either agent marks it exhausted for one window, whatever the estimate says.

**Profiles** (compiled to each CLI's native permission flags; see `docs/decisions.md` D-009):

- `overnight`: no prompts. Edits plus allow-listed commands; Codex sandboxed.
- `per_session`: same permissions; you approve once per `run`.
- `strict`: you approve every agent attempt; Claude gets no shell; never web or push.

Web access and `git push` follow `allow_web` / `allow_push` (except under `strict`).

## Use

Three commands, one per job:

| Command | What it does | Calls an agent? |
|---|---|---|
| `agent-router init` | One-time setup in a repo: creates the config and shared-memory files | no |
| `agent-router status` | Shows each agent's usage vs threshold and who is next | no |
| `agent-router start` (or just `agent-router`) | Menu: pick an agent, then use its own interactive CLI | yes, you drive it |
| `agent-router run "<task>"` | Hands one task to the best agent and runs it unattended | yes, automatically |

```text
$ agent-router
Which agent do you want to use?

  1) Use claude_code  (current 62% usage / 50% threshold, over cap, via claude_logs)
  2) Use codex        (current 30% usage / 50% threshold, under cap, via codex_logs)  <- recommended
  3) Use ollama       (local model llama3.1, free; chat only, no file tools)
  q) quit

Choose [2]:
```

The agent opens with a short prompt telling it to read `AGENTS.md` and `HANDOFF.md`;
after that it is the normal CLI with all its features. When you exit, the router offers a
git checkpoint.

```bash
agent-router status
# provider          used     cap  source      note
# claude_code       82.0%    70%  claude_logs 16,400,000/20,000,000 tokens in 5h
# codex             12.0%    50%  codex_logs  primary 12%, secondary 4% <- next
# Next: codex

agent-router run "Write tests for the date parser in src/utils/dates.py"
# Done by codex (haiku).
# Attempts: codex:haiku
# Checkpoint: 3f2a9c1d7e4b
```

Options for `run`: `--model haiku|sonnet|opus` pins the tier, `--type write_tests` sets
the task type, `--path src/auth/x.py` declares files the task touches, `--repo DIR`.

**Model tiers.** Rules first: `--model` wins; then anything matching `force_opus_if`
(paths like `**/auth/**`, keywords like "security" or "migration") goes to opus; then task
types (e.g. "write tests" goes to haiku). If nothing matches, Claude Haiku classifies the
task, and below 0.85 confidence it runs on opus. The classifier alone never picks haiku.
When in doubt, go up a tier.

Every decision is logged to `.agent_router/audit.jsonl`.

## Develop

```bash
uv sync
uvx pre-commit install     # ruff, mypy, gitleaks on every commit
scripts/check.sh           # ruff format + lint, mypy, pytest (as CI does)
```

On macOS, if `import agent_router` fails in the venv after `uv sync`, macOS has flagged
the editable install's `.pth` file as hidden, and Python 3.13+ skips hidden `.pth` files.
`scripts/check.sh` avoids this by installing non-editable; or run
`chflags nohidden .venv/lib/python*/site-packages/*.pth`.

More: `docs/architecture.md`, `docs/decisions.md`, `SECURITY.md`, `CONTRIBUTING.md`.

## License

MIT
