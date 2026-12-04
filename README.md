# agent-router

Route coding tasks across coding agents by usage budget. `agent-router` takes a
plain-English task, picks the highest-preference agent that is still under its usage cap,
runs it headlessly in your repo, and keeps shared memory (`AGENTS.md`, `HANDOFF.md`,
`decisions.log`, git checkpoints) so the next agent can pick up where the last one stopped.
If an agent hits a rate limit mid-task, the router writes the handoff and retries on the
next agent.

v0 supports **Claude Code** and **Codex CLI**, plus **Ollama** for local chat.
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
providers:            # preference order: the first provider under its threshold wins
  - name: claude_code
    cap_percent: 50   # over 50% used (as /usage shows it) -> switch to Codex
  - name: codex
    cap_percent: 50
profile: per_session  # overnight | per_session | strict
executor: local
allow_web: true           # agents may browse / search the web (default false if omitted)
allow_push: true          # agents may run `git push` (default false if omitted)
allow_all_commands: true  # agents may run any shell command, e.g. npm (default false)
warn_margin_percent: 5    # this close to a threshold, the agent is asked for a full handoff
git_checkpoint: true      # commit a checkpoint after every agent reply
ollama:
  enabled: true           # shown in the agent menu (chat only, no file tools)
```

**How usage is measured.** Real percentages, the same numbers `/usage` shows. Claude
reports its 5-hour and weekly usage with every reply; Codex writes them to its local logs.
The higher of the two windows counts. Before Claude's first reply through the router,
`agent-router status --refresh` makes one tiny call to fetch its numbers. A rate limit from
either agent marks it exhausted until its window resets.

**Profiles** (compiled to each CLI's native permission flags; see `docs/decisions.md` D-009):

- `overnight`: no prompts. Edits plus allowed commands; Codex sandboxed.
- `per_session`: same permissions; you approve once per chat or `run`.
- `strict`: you approve every agent attempt; Claude gets no shell; never web or push.

## Use

```bash
cd your-project
agent-router              # shows usage, then opens the recommended agent
agent-router use codex    # open a specific agent: claude, codex or ollama
agent-router help         # everyday commands, with examples
```

The first time in a project, `agent-router` offers to set it up (creates `router.yaml`,
`AGENTS.md`, `HANDOFF.md`); `agent-router init` does the same explicitly.

```text
agent-router
  claude_code   27.0% used / 50% threshold  ok   [week 18%, 5h 27%]
  codex          2.0% used / 50% threshold  ok   [5h 2%, week 0%]

Which agent?
  1) claude_code   27.0% used / 50% threshold, under threshold  <- recommended
  2) codex          2.0% used / 50% threshold, under threshold
  q) quit
Choose (Enter = recommended):
Opening claude_code. Exit it normally (/exit) to come back here.
```

Then you are in the **real** Claude Code (or Codex): same speed, every feature, your own
settings. The router adds, for that session only:

| | Claude Code | Codex |
|---|---|---|
| Live usage | status bar: `router · Claude · 5h 31% · wk 18% / 50% · next: Codex` | Codex's own `/status` |
| After every reply | git checkpoint if files changed | git checkpoint if files changed |
| Near the threshold (`warn_margin_percent`) | Claude is asked once to update HANDOFF.md | desktop notification |
| Over the threshold | message: "Type /exit to continue in Codex" | desktop notification |

When you `/exit` over the threshold, the router asks **"Continue in codex?"** (Enter = yes)
and opens Codex, which starts by reading HANDOFF.md and continues where Claude stopped. If
an agent changed files without updating HANDOFF.md, the router adds the changed-file list
to it (free, from git).

Options: `agent-router use claude "first message"`, `--agent codex` (skip the menu),
`--model haiku|sonnet|opus` (start on a tier; Codex uses its matching model), `--repo DIR`.
Inside the session, the agent's own `/model` works as usual.

| Other commands | What they do |
|---|---|
| `agent-router status [--refresh]` | Usage vs thresholds; `--refresh` makes one tiny Claude call for fresh numbers |
| `agent-router init` | One-time setup in a repo |
| `agent-router install-model [name]` | Install a local Ollama model safely: shows download size and memory needed, asks first (default `qwen3:4b`) |
| `agent-router use ollama --chat` | Local model as a plain chat: answers in seconds, cannot edit files (agent mode via Codex is the default) |
| `agent-router run "<task>"` | One task, unattended (scripts, overnight), with automatic model tiers and failover |

**Model tiers for `run`.** Rules first: `--model` wins; then anything matching
`force_opus_if` (paths like `**/auth/**`, keywords like "security" or "migration") goes to
opus; then task types (e.g. "write tests" goes to haiku). If nothing matches, Claude Haiku
classifies the task, and below 0.85 confidence it runs on opus. When in doubt, go up a tier.
Codex uses its matching models (haiku = `gpt-6-luna`, sonnet = `gpt-6.2-sol`,
opus = `gpt-6.2-astra`).

Every decision is logged to `.agent_router/audit.jsonl`.

## Develop

```bash
uv sync
uvx pre-commit install     # ruff, mypy, gitleaks on every commit
scripts/check.sh           # ruff format + lint, mypy, pytest (as CI does)
```

Keep the project out of iCloud-synced folders (Desktop, Documents): iCloud creates
`file 2.py` duplicates inside `.venv` and flags files hidden, which breaks the install.

More: `docs/architecture.md`, `docs/decisions.md`, `SECURITY.md`, `CONTRIBUTING.md`.

## License

MIT
