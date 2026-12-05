# agent-router

**Keep coding when your AI agent hits its usage limit.**

[![CI](https://github.com/aaajjjj/agent-router/actions/workflows/ci.yml/badge.svg)](https://github.com/aaajjjj/agent-router/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent-router)](https://pypi.org/project/agent-router/)
[![Python](https://img.shields.io/pypi/pyversions/agent-router)](https://pypi.org/project/agent-router/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/aaajjjj/agent-router/blob/main/LICENSE)

You're deep in a task with Claude Code and it says you've used most of your 5-hour limit.
agent-router sees that coming. It shows each agent's usage against a threshold you choose,
opens the agent that still has room, and lets the next agent pick up where the last one
stopped, using shared notes and git checkpoints.

- **Native, not a wrapper.** You get the real `claude` or `codex` CLI, with full speed and
  every feature. The router adds a status line and hooks for that session only and never
  touches your own settings.
- **Real usage numbers.** These are the same percentages `/usage` shows, not token guesses.
- **Hand-over without a lost thread.** `HANDOFF.md` and `AGENTS.md` carry the goal and
  progress between agents. A git checkpoint is saved after every reply.
- **Local fallback.** An optional free [Ollama](https://ollama.com) model runs on your
  machine, with a memory check before anything is installed or loaded.
- **Your logins stay yours.** The router never reads, stores or sends credentials. Each CLI
  uses its own sign-in.

> Status: **alpha** (0.x). Tested on macOS with Claude Code and Codex CLI. Linux should work;
> Windows is untested.

## How it works

![agent-router component diagram: the CLI reads usage, the launcher opens Claude Code,
Codex or Ollama, session hooks save checkpoints and handoff notes. Dashed boxes show the
next milestones: quality gates, style contract, MCP server, light local harness.](https://raw.githubusercontent.com/aaajjjj/agent-router/main/docs/assets/architecture.svg)

1. You run `agent-router` in a project.
2. It reads each agent's usage and recommends the first one under its threshold.
3. It opens that agent's **real CLI** in your terminal, with session-only hooks attached.
4. After every reply, a hook saves a git checkpoint and checks usage. Near the threshold the
   agent is asked to update `HANDOFF.md`; over it, you're offered the next agent, which
   starts by reading that file.

More detail: [docs/architecture.md](https://github.com/aaajjjj/agent-router/blob/main/docs/architecture.md). Design decisions:
[docs/decisions.md](https://github.com/aaajjjj/agent-router/blob/main/docs/decisions.md).

## Requirements

- Python 3.11+
- At least one agent CLI, installed and signed in:
  [Claude Code](https://code.claude.com/docs) (`claude`) and/or
  [Codex CLI](https://github.com/openai/codex) (`codex`, then `codex login`)
- git (progress is saved as commits)
- Optional: [Ollama](https://ollama.com) for a free local model

## Install

```bash
pipx install agent-router      # or: uv tool install agent-router
                               # or: pip install agent-router
agent-router --version
```

## Quick start

```bash
cd your-project            # any git repository
agent-router               # first run offers to set the project up
```

```text
  claude_code   27.0% used / 50% threshold  ok   [week 18%, 5h 27%]
  codex          2.0% used / 50% threshold  ok   [5h 2%, week 0%]

Which agent?
  1) claude_code   27.0% used / 50% threshold, under threshold  <- recommended
  2) codex          2.0% used / 50% threshold, under threshold
  3) ollama       local model llama3.2:1b, chat (answers in seconds, no edits)
  q) quit
Choose (Enter = recommended):
```

Press Enter and you're in the real Claude Code. Work as usual. When you `/exit` above the
threshold, agent-router asks **"Continue in codex?"**, and Codex starts by reading
`HANDOFF.md`.

## Everyday commands

| Command | What it does |
|---|---|
| `agent-router` | Show usage, then open the recommended agent |
| `agent-router use claude` / `codex` / `ollama` | Open a specific agent |
| `agent-router use claude "fix the login bug"` | Open it with a first message |
| `agent-router status [--refresh]` | Usage vs thresholds (`--refresh` makes one tiny Claude call for fresh numbers) |
| `agent-router install-model` | Pick and install a local model: shows its size and the memory it needs, then asks first |
| `agent-router use ollama --chat` | Local model as a plain chat: answers in seconds, can't edit files |
| `agent-router run "<task>"` | One task, unattended (scripts, overnight), with model tiers and automatic failover |
| `agent-router help` | Everyday commands with examples |

Options: `--model haiku|sonnet|opus` starts on a tier (Codex uses its matching model);
`--repo DIR` works on another folder. Inside a session, the agent's own `/model` works as
usual.

## What the router adds to a session

| | Claude Code | Codex |
|---|---|---|
| Live usage | status line: `router · Claude · 5h 31% · wk 18% / 50% · next: Codex` | Codex's own `/status` |
| After every reply | git checkpoint if files changed | git checkpoint if files changed |
| Near the threshold | Claude is asked once to update `HANDOFF.md` | desktop notification |
| Over the threshold | "Type /exit to continue in Codex" | desktop notification |

## Configuration

The first run creates these files in your project:

| File | Purpose | Commit it? |
|---|---|---|
| `router.yaml` | agent order, thresholds, permissions | no (added to `.gitignore`) |
| `model_routing.yaml` | which tasks go to haiku / sonnet / opus tiers | yes |
| `AGENTS.md` | project goal and conventions for every agent | yes |
| `HANDOFF.md` | current state: goal, done, next, open questions | yes |
| `decisions.log` | one line per decision | yes |

```yaml
# router.yaml
providers:              # preference order: the first one under its threshold wins
  - name: claude_code
    cap_percent: 50     # above 50% used (as /usage shows it), move to the next agent
  - name: codex
    cap_percent: 50
profile: per_session    # overnight | per_session | strict
warn_margin_percent: 5  # this close to a threshold, ask the agent for a full handoff
git_checkpoint: true    # commit a checkpoint after every agent reply
allow_web: false        # let agents browse / search the web
allow_push: false       # let agents run `git push`
allow_all_commands: false
ollama:
  enabled: true
  mode: agent           # agent (edits code via Codex) | chat (fast, no edits)
```

The full reference is [examples/router.example.yaml](https://github.com/aaajjjj/agent-router/blob/main/examples/router.example.yaml).

**How usage is measured.** Claude reports its 5-hour and weekly usage with every reply.
Codex writes the same figures to its local session logs. The higher of the two windows
counts. A rate-limit error marks an agent as exhausted until its window resets.

## Local models (Ollama)

```bash
agent-router install-model     # choose from models that suit your machine's memory
agent-router use ollama --chat # instant answers, no file edits
agent-router use ollama        # coding agent via Codex's harness (can edit files)
```

Be realistic about speed. Agent mode sends Codex's ~47K-token instructions to the model, so
on a laptop the **first** reply takes about a minute even with a 1B model. Replies after
that take seconds. Small models also make mistakes as agents. Chat mode is the quick way to
confirm local models work. Ollama is started only when you choose it and stopped when you
exit.

## Safety and privacy

- **Credentials:** never read or stored. `router.yaml` refuses keys that look like secrets.
- **Commits:** a checkpoint commits only the files created or changed during the agent's
  turn. Work you already had uncommitted, or staged, when the session opened is left alone,
  unless the agent edits that same file. Checkpoint commits are named
  `chore(agent-router): ...`, hooks such as pre-commit still run, and
  `git_checkpoint: false` turns them off. Unattended `agent-router run` owns the repo and
  commits everything.
- **Permissions:** in interactive sessions each CLI keeps its own permission prompts. The
  `allow_*` switches mainly affect unattended `agent-router run`, and they're off by
  default.
- **Outside git:** the router warns before setting up a folder that isn't a git repository.

Report vulnerabilities privately: see [SECURITY.md](https://github.com/aaajjjj/agent-router/blob/main/SECURITY.md).

## Roadmap

- [x] **v0.1:** native Claude Code / Codex sessions with usage routing, handoff notes, git
  checkpoints, local models with memory checks
- [ ] **Milestone 2:** quality gates (tests, lint and an LLM judge after each task; a low
  score moves to a stronger model) and a shared style contract
- [ ] **Milestone 3:** MCP server, so any MCP client can ask for usage, handoffs and
  checkpoints
- [ ] A lighter local harness, so small local models can edit code in seconds
- [ ] More agents (e.g. Gemini CLI) through the provider plug-in interface

Ideas and votes are welcome in [Issues](https://github.com/aaajjjj/agent-router/issues).

## FAQ

**Is this a proxy? Does it see my prompts?**
No. Your terminal talks directly to the agent CLI. The router only launches it, reads usage
numbers and saves checkpoints.

**Why not an MCP server?**
An MCP server runs inside one agent, so it can't switch you to a different agent. The CLI
does the switching. An MCP server for usage and handoff tools is on the roadmap.

**Do I need both Claude Code and Codex?**
No. With one agent you still get the status line, checkpoints and handoff notes. With Ollama
you also get a free local fallback.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](https://github.com/aaajjjj/agent-router/blob/main/CONTRIBUTING.md).

```bash
git clone https://github.com/aaajjjj/agent-router.git
cd agent-router
uv sync
scripts/check.sh    # format, lint, type-check and tests, as CI runs them
```

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org)
(`feat:`, `fix:`, `docs:`, ...). Releases and the changelog are generated from them: see
[docs/releasing.md](https://github.com/aaajjjj/agent-router/blob/main/docs/releasing.md).

## Disclaimer

agent-router is an independent project. It isn't affiliated with or endorsed by Anthropic,
OpenAI or Ollama. Claude, Claude Code, Codex and Ollama are trademarks of their respective
owners. You're responsible for following each provider's terms of use.

## License

[MIT](https://github.com/aaajjjj/agent-router/blob/main/LICENSE)
