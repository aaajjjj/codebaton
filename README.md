# agent-router

Route coding tasks across coding agents by usage budget. `agent-router` takes a
plain-English task, picks the highest-preference agent that is still under its usage cap,
runs it headlessly in your repo, and keeps shared memory (`AGENTS.md`, `HANDOFF.md`,
`decisions.log`, git checkpoints) so the next agent can pick up where the last one stopped.
If an agent hits a rate limit mid-task, the router writes the handoff and retries on the
next agent.

v0 supports **Claude Code** and **Codex CLI**, with **Ollama** as a chat-only fallback.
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
warn_margin_percent: 5    # this close to a threshold, the agent writes a full handoff
ollama:
  enabled: true           # last-resort fallback (chat only)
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

| Command | What it does | Calls an agent? |
|---|---|---|
| `agent-router` (or `agent-router chat`) | **Chat.** Talk to your agents; switches automatically at thresholds | yes |
| `agent-router status [--refresh]` | Each agent's usage vs threshold, and who is next | only with `--refresh` (one tiny call) |
| `agent-router init` | One-time setup in a repo: config and shared-memory files | no |
| `agent-router start` | Menu that opens an agent's own app with all its native features | yes, you drive it |
| `agent-router run "<task>"` | One task, unattended (scripts, overnight) | yes |

### Chat

```text
$ agent-router
agent-router chat
  claude_code   27.0% used / 50% threshold  ok  [week 18%, 5h 27%]
  codex          2.0% used / 50% threshold  ok  [5h 2%, week 0%]
  model tier: auto

you> build a landing page for my bakery
  · Write index.html
  · Write styles.css
[claude_code · opus (opus)]
Done: index.html and styles.css ...

you> /use codex
Agent pinned to codex. Use /use auto to go back to automatic.
you> /model haiku
Model tier pinned to haiku (Codex uses its matching model).
```

Commands inside the chat: `/status`, `/use <agent>|auto`, `/model haiku|sonnet|opus|auto`,
`/handoff`, `/new`, `/help`, `/quit`.

What happens on its own:

- Each message continues the current agent's conversation.
- After every reply the router knows the agent's real usage. Within `warn_margin_percent` of
  the threshold it asks the agent once to bring `HANDOFF.md` fully up to date.
- At the threshold, the next message goes to the next agent, which starts with `AGENTS.md`,
  `HANDOFF.md` and the recent conversation, and the switch is noted in `decisions.log`.
- On a hard rate limit mid-reply, the router writes the handoff itself and retries the same
  message on the next agent.
- If every coding agent is over its threshold, Ollama answers (chat only, no file edits).
- After each reply that changed files, a git checkpoint is committed.

**Model tiers.** Rules first: `/model` (or `--model`) wins; then anything matching
`force_opus_if` (paths like `**/auth/**`, keywords like "security" or "migration") goes to
opus; then task types (e.g. "write tests" goes to haiku). If nothing matches, Claude Haiku
classifies the task, and below 0.85 confidence it runs on opus. The classifier alone never
picks haiku. When in doubt, go up a tier. Codex uses its matching models
(haiku = `gpt-6-luna`, sonnet = `gpt-6.2-sol`, opus = `gpt-6.2-astra`).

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
