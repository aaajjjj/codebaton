# codebaton

![codebaton — Keep your momentum. Watch usage, save context, and continue with the next agent.](docs/assets/hero.svg)

**See your Claude Code and Codex limits live, and never lose your thread when one runs out.
No proxy, no API keys: your own subscriptions, the official CLIs.**

[![CI](https://github.com/aaajjjj/codebaton/actions/workflows/ci.yml/badge.svg)](https://github.com/aaajjjj/codebaton/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/codebaton)](https://pypi.org/project/codebaton/)
[![Python](https://img.shields.io/pypi/pyversions/codebaton)](https://pypi.org/project/codebaton/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/aaajjjj/codebaton/blob/main/LICENSE)

**[Quick start](#quick-start) · [How it works](#how-it-works) · [Commands](#everyday-commands) · [Roadmap](#roadmap)**

## See it in action

<a href="docs/assets/demo.svg">
  <img src="docs/assets/demo.svg" width="100%" alt="Animated codebaton terminal demo: usage, agent selection, threshold warnings, hand-over to Codex, and reporting">
</a>

*Usage → agent selection → threshold warning → hand-over → report.
[Open the full-size demo](docs/assets/demo.svg).*

## Keep coding across limits

You're deep in a task with Claude Code and it says you've used most of your 5-hour limit.
codebaton sees that coming. It shows each agent's usage against a threshold you choose,
opens the agent that still has room, and passes the baton: the next agent picks up where the
last one stopped, using shared notes and git checkpoints.

```text
$ codebaton watch
agent        window usage                   used  status
claude_code  5h     ██████████████│░░░░░    71%  over threshold (threshold 70%)  resets in 1h 12m
claude_code  week   ████░░░░░░░░░░│░░░░░    22%  ok (threshold 70%)  resets in 3d 2h
codex        5h     █░░░░░░░░░│░░░░░░░░░     6%  ok (threshold 50%)  resets in 4h 40m
codex        week   ░░░░░░░░░░│░░░░░░░░░     2%  ok (threshold 50%)  resets in 5d 18h
```

- **No proxy, no API keys.** Your traffic goes straight from the official `claude` and
  `codex` CLIs to their providers, on the subscriptions you already pay for. Nothing sits in
  between, and nothing breaks the providers' terms the way relay proxies can.
- **Native, not a wrapper.** You get the real CLI, with full speed and every feature.
  codebaton adds a status line and hooks for that session only and never touches your own
  settings.
- **Real usage numbers.** These are the same percentages `/usage` shows, not token guesses.
- **Hand-over without a lost thread.** Shared handoff notes (and your `AGENTS.md`) carry the goal and
  progress between agents. A git checkpoint is saved after every reply.
- **Local fallback.** An optional free [Ollama](https://ollama.com) model runs on your
  machine, with a memory check before anything is installed or loaded.
- **Your logins stay yours.** codebaton never reads, stores or sends credentials. Each CLI
  uses its own sign-in.
- **Ready for teams.** An organisation policy file locks permissions and approved agents on
  every machine, and `codebaton report` exports usage and hand-overs as JSON or CSV.

## How it's different

You're not the only one with this problem. Several tools cover parts of it:

- **Model proxies and routers** (e.g. claude-code-router) send traffic to other models
  through a proxy.
- **Usage monitors** (e.g. Claude-Code-Usage-Monitor) show how much you've used.
- **Hand-over tools** (e.g. baton, agentswap, agent-relay-tool, relay-baton, tasuki) carry
  a session or a summary from one agent to the next. Some switch automatically when a
  limit is hit.

codebaton's angle is to put the pieces together around the official CLIs you already use:

| | codebaton |
|---|---|
| Live usage of Claude Code **and** Codex (5-hour and weekly) | ✅ the same numbers `/usage` shows |
| Your own threshold, shown while you work | ✅ status line turns yellow, then red |
| Opens the agent that still has room | ✅ |
| Runs the official CLIs: no proxy, no API keys | ✅ |
| Next agent continues the task | ✅ handoff notes + git history |
| Git checkpoint after every reply | ✅ only the agent's files |
| Free local fallback (Ollama) | ✅ with a memory check |
| Organisation policy and usage reports | ✅ |
| Agents supported | Claude Code, Codex, local Ollama |

**What it doesn't do (yet):** the switch isn't automatic mid-conversation. When you pass
your threshold, codebaton asks the agent to update the handoff notes and tells you to
`/exit`; it then opens the next agent, which starts by reading those notes. It carries a
summary, not the full chat history. If you want the full transcript too, a session
converter like baton works alongside it.

> Status: **alpha** (0.x). Tested on macOS with Claude Code and Codex CLI. Linux should work;
> Windows is untested.

## How it works

![codebaton component diagram: the CLI reads usage, the launcher opens Claude Code,
Codex or Ollama, session hooks save checkpoints and handoff notes. Dashed boxes show the
next milestones: quality gates, style contract, MCP server, light local harness.](docs/assets/architecture.svg)

1. You run `codebaton` in a project.
2. It reads each agent's usage and recommends the first one under its threshold.
3. It opens that agent's **real CLI** in your terminal, with session-only hooks attached.
4. After every reply, a hook saves a git checkpoint and checks usage. Near the threshold the
   agent is asked to update `.codebaton/handoff.md`; over it, you're offered the next
   agent, which starts by reading that file.

More detail: [docs/architecture.md](https://github.com/aaajjjj/codebaton/blob/main/docs/architecture.md). Design decisions:
[docs/decisions.md](https://github.com/aaajjjj/codebaton/blob/main/docs/decisions.md).

## Requirements

- Python 3.11+
- At least one agent CLI, installed and signed in:
  [Claude Code](https://code.claude.com/docs) (`claude`) and/or
  [Codex CLI](https://github.com/openai/codex) (`codex`, then `codex login`)
- git (progress is saved as commits)
- Optional: [Ollama](https://ollama.com) for a free local model

## Install

```bash
pipx install codebaton      # or: uv tool install codebaton
                               # or: pip install codebaton
codebaton --version
```

## Quick start

```bash
cd your-project            # any git repository
codebaton               # first run offers to set the project up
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
threshold, codebaton asks **"Continue in codex?"**, and Codex starts by reading
`.codebaton/handoff.md`.

Give the task up front and it becomes the agent's first message:
`codebaton use claude "fix the login bug"`.

## Everyday commands

| Command | What it does |
|---|---|
| `codebaton` | Show usage, then open the recommended agent |
| `codebaton use claude` / `codex` / `ollama` | Open a specific agent |
| `codebaton use claude "fix the login bug"` | Open it with a first message |
| `codebaton watch` | Live usage bars with reset countdowns for every agent (`--json` for scripts and menu-bar widgets) |
| `codebaton status [--refresh]` | Usage vs thresholds (`--refresh` makes one tiny Claude call for fresh numbers) |
| `codebaton report [--since 7d]` | Sessions, hours, checkpoints and hand-overs per agent (`--json`, `--csv`) |
| `codebaton install-model` | Pick and install a local model: shows its size and the memory it needs, then asks first |
| `codebaton use ollama --chat` | Local model as a plain chat: answers in seconds, can't edit files |
| `codebaton run "<task>"` | One task, unattended (scripts, overnight), with model tiers and automatic failover |
| `codebaton update [VERSION]` | Update to the latest release, or install a specific version (`--dry-run` to only print the command) |
| `codebaton help` | Everyday commands with examples |

Options: `--model haiku|sonnet|opus` starts on a tier (Codex uses its matching model);
`--repo DIR` works on another folder. Inside a session, the agent's own `/model` works as
usual.

## What codebaton adds to a session

| | Claude Code | Codex |
|---|---|---|
| Live usage | status line: `codebaton · Claude · 5h 31%/50% · wk 18%/50% · next: Codex` | Codex's own `/status` |
| After every reply | git checkpoint if files changed | git checkpoint if files changed |
| Near the threshold | status line shows `5h near threshold` in yellow; Claude is asked once to update the handoff notes | desktop notification |
| Over the threshold | status line `… 5h 60%/50% · ⚠ 5h limit: /exit → Codex` in red (or `weekly limit`), plus a message in the chat | desktop notification |
| Not a git repo | status line ends with `· no checkpoints` | warning at start |

Changing a threshold in the config applies to an open session from the next reply.
Each session keeps its own state, so a Claude and a Codex session open in the same project
each show their own status line. While both are open, checkpoints pause (git can't tell
whose edits are whose) and resume when one of them ends; codebaton tells you at start.

## Configuration

codebaton keeps everything it owns in one folder, so it never clashes with your project's
own files:

| File | Purpose | Committed? |
|---|---|---|
| `.codebaton/config.yaml` | agent order, thresholds, model, permissions | no (gitignored) |
| `.codebaton/model_routing.yaml` | task → haiku / sonnet / opus tiers, for `codebaton run` | no |
| `.codebaton/handoff.md` | current state: goal, done, next, open questions | yes |
| `.codebaton/decisions.log` | one line per decision | yes |

Your project's own `AGENTS.md` (or `CLAUDE.md`) is read and followed, never created or
changed. Projects set up with codebaton 0.1 (files in the top folder) keep working, and
codebaton offers once to move the files.

```yaml
# .codebaton/config.yaml
providers:              # preference order: the first one under its threshold wins
  - name: claude_code
    cap_percent: 50     # % used (as /usage shows it) at which codebaton hands over
  - name: codex
    cap_percent: 50
claude_model: opusplan  # Opus while planning, Sonnet while coding; or sonnet, opus, default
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

The full reference is [examples/config.example.yaml](https://github.com/aaajjjj/codebaton/blob/main/examples/config.example.yaml).

**Which model?** Normal sessions open Claude Code on `claude_model`. The default,
`opusplan`, is Claude Code's own alias: Opus while you plan (Shift+Tab), Sonnet while it
writes code, so your limit lasts longer. `/model` inside the session still switches any
time. Claude Code and Codex have no "auto" mode that picks a model per request, so the
task-based tiers in `model_routing.yaml` are used only by autopilot (`codebaton run`),
where the task is known before the agent starts.

**How usage is measured.** Claude reports its 5-hour and weekly usage with every reply.
Codex writes the same figures to its local session logs. The higher of the two windows
counts. A rate-limit error marks an agent as exhausted until its window resets.

## For teams and organisations

codebaton is built for individuals first. The pieces below make it usable by a team today,
but it is **alpha**: try it with a pilot group before rolling it out widely.

**Organisation policy.** IT deploys one file to every machine (for example with MDM) at
`/etc/codebaton/policy.yaml`. It always applies, and projects can only be stricter.
`$CODEBATON_POLICY` can point at an *extra* policy (say, a team's), which can tighten the
rules further but never loosen the machine-wide file.

```yaml
# /etc/codebaton/policy.yaml
minimum_profile: per_session        # projects may be stricter, never looser
deny: [push, all_commands]          # switches no project can turn on (also: web)
allowed_agents: [claude_code, codex] # e.g. no local models
require_checkpoints: true
max_cap_percent: 80                 # keep headroom: hand over by 80% at the latest
```

Whenever the policy changes a project's settings, codebaton says what it enforced.

**Reporting.** `codebaton report --since 30d --json` (or `--csv`) summarises a repository's
audit log (`.codebaton/audit.jsonl`): sessions, hours, checkpoints, hand-overs and rate
limits per agent. There is no server: collect the files with the tools you already use.

**Why it suits companies**
- No proxy and no extra credentials, so no new vendor ever sees your code.
- The official CLIs keep their own permission prompts and sandboxes.
- Every routing decision is logged locally, in plain JSON lines.
- MIT licence, small Python codebase, easy to audit.

**What it isn't (yet)**
- **Not a security boundary.** The policy governs sessions started *through codebaton*.
  Someone can still run `claude` or `codex` directly. For hard enforcement, pair it with
  [Claude Code managed settings](https://code.claude.com/docs/en/settings)
  and your Codex admin controls.
- **No central dashboard.** Reports are per repository. Aggregation is up to you for now.
- **Tested on macOS.** Linux should work; Windows is untested.

## Local models (Ollama)

```bash
codebaton install-model     # choose from models that suit your machine's memory
codebaton use ollama --chat # instant answers, no file edits
codebaton use ollama        # coding agent via Codex's harness (can edit files)
```

Be realistic about speed. Agent mode sends Codex's ~47K-token instructions to the model, so
on a laptop the **first** reply takes about a minute even with a 1B model. Replies after
that take seconds. Small models also make mistakes as agents. Chat mode is the quick way to
confirm local models work. Ollama is started only when you choose it and stopped when you
exit.

## Safety and privacy

- **Credentials:** never read or stored. The config refuses keys that look like secrets.
- **Commits:** a checkpoint commits only the files created or changed during the agent's
  turn. Work you already had uncommitted, or staged, when the session opened is left alone,
  unless the agent edits that same file. Checkpoint commits are named
  `chore(codebaton): ...`, hooks such as pre-commit still run, and
  `git_checkpoint: false` turns them off. Unattended `codebaton run` owns the repo and
  commits everything.
- **Permissions:** in interactive sessions each CLI keeps its own permission prompts. The
  `allow_*` switches mainly affect unattended `codebaton run`, and they're off by
  default.
- **Outside git:** codebaton warns before setting up a folder that isn't a git repository,
  and on every start after that, since no checkpoints can be saved there.
- **Update check:** like gh, codebaton asks PyPI for the latest version in the background
  (at most once a day; an anonymous request, nothing about you or your project is sent) and,
  if there's a newer release, prints this at the end of the command:
  ```text
  A new release of codebaton is available: 0.1.0 → 0.2.0
  To update, run: codebaton update   (or: pipx upgrade codebaton)
  What's new: https://github.com/aaajjjj/codebaton/releases/tag/v0.2.0
  ```
  `codebaton update` runs the right command for how you installed it (pipx, uv or pip);
  `codebaton update 0.1.0` installs a specific version and `--dry-run` only prints it. Set
  `CODEBATON_NO_UPDATE_CHECK=1` to turn it off; it is also off in CI and for source installs.

Report vulnerabilities privately: see [SECURITY.md](https://github.com/aaajjjj/codebaton/blob/main/SECURITY.md).

## Roadmap

- [x] **v0.1:** native Claude Code / Codex sessions with usage routing, handoff notes, git
  checkpoints, local models with memory checks
- [ ] **Milestone 2:** quality gates (tests, lint and an LLM judge after each task; a low
  score moves to a stronger model) and a shared style contract
- [ ] **Milestone 3:** MCP server, so any MCP client can ask for usage, handoffs and
  checkpoints
- [ ] A lighter local harness, so small local models can edit code in seconds
- [x] Live usage monitor (`watch`), team report (`report`), organisation policy
- [ ] More agents (e.g. Gemini CLI) through the provider plug-in interface
- [ ] Menu-bar widget and Linux desktop notifications
- [ ] Use [baton](https://github.com/Kaseban/baton) at hand-over, when installed, so the next
  agent also gets the full transcript

Ideas and votes are welcome in [Issues](https://github.com/aaajjjj/codebaton/issues).

## FAQ

**Is this a proxy? Does it see my prompts?**
No. Your terminal talks directly to the agent CLI. codebaton only launches it, reads usage
numbers and saves checkpoints.

**Why not an MCP server?**
An MCP server runs inside one agent, so it can't switch you to a different agent. The CLI
does the switching. An MCP server for usage and handoff tools is on the roadmap.

**How is this different from claude-code-router or other model proxies?**
Those send your requests through a proxy to other models or API keys. codebaton never
touches the traffic: it runs the official CLIs on your own subscriptions, watches the usage
they report, and hands the work over with shared notes and git checkpoints.

**Do I need both Claude Code and Codex?**
No. With one agent you still get the status line, checkpoints and handoff notes. With Ollama
you also get a free local fallback.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](https://github.com/aaajjjj/codebaton/blob/main/CONTRIBUTING.md).

```bash
git clone https://github.com/aaajjjj/codebaton.git
cd codebaton
uv sync
scripts/check.sh    # format, lint, type-check and tests, as CI runs them
```

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org)
(`feat:`, `fix:`, `docs:`, ...). Releases and the changelog are generated from them: see
[docs/releasing.md](https://github.com/aaajjjj/codebaton/blob/main/docs/releasing.md).

## Disclaimer

codebaton is an independent project. It isn't affiliated with or endorsed by Anthropic,
OpenAI or Ollama. Claude, Claude Code, Codex and Ollama are trademarks of their respective
owners. You're responsible for following each provider's terms of use.

## License

[MIT](https://github.com/aaajjjj/codebaton/blob/main/LICENSE)
