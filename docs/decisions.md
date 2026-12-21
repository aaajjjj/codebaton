# Decisions

Decisions made while building v0, newest last. Each one is open to change; say so and it
gets a new entry rather than a silent edit.

## Plan (v0 build order)

1. Discover real tool behaviour first: `claude --help`, `codex exec --help`, and the
   on-disk log formats of both CLIs (see `docs/architecture.md`).
2. Config + plug-in Protocols, then adapters, usage readers, executor.
3. Core: budget, handoff, policy, model tier routing, router/orchestrator, audit.
4. CLI (`init`, `run`, `status`), MCP stub.
5. Tests (unit with fakes, integration with a fake executor in a temp git repo).
6. Repo hygiene: CI, pre-commit, security docs.

The brief asks to show the plan before writing code. The user explicitly said to start
building without waiting (they were away overnight), so the plan is recorded here instead.

---

**D-001 Project location and name.** The package lives in `codebaton/` next to the
architecture PDF. Distribution `codebaton`, import package `codebaton`, console
script `codebaton` (the brief's `router init` / `router run` / `router status`).
A bare `router` script was not added: the name is generic and likely to collide.

**D-002 Environment.** A project-local `.venv` holds everything, including `uv` itself;
nothing is installed globally. `uv.lock` pins every dependency.

**D-003 Build backend: `uv_build`.** The brief's stack lists uv, not hatchling or
setuptools, so the backend is uv's own. Build-time only.

**D-004 Non-editable local installs.** On this macOS machine the editable-install `.pth`
file kept receiving the `hidden` file flag, and Python 3.13+ ignores hidden `.pth` files,
so `import codebaton` failed. `scripts/check.sh` therefore runs
`uv run --no-editable --reinstall-package codebaton`, which also satisfies the brief's
"tests run against the installed package". CI (Linux) uses a plain `uv sync --locked`.

**D-005 Claude usage is token-based.** Claude Code's logs
(`~/.claude/projects/*/*.jsonl`) contain per-message token usage but no percent-of-plan.
Percent = tokens in the last `window_hours` / `usage.token_budget`. Cache reads are
excluded (they are cheap and would dwarf everything else). Duplicate log lines for the same
message are de-duplicated by `message.id` + `requestId`. Without a `token_budget` the
router falls back to the manual run counter and says so in `status`. The right budget for
a given plan is not published; calibrate it from your own usage.

**D-006 Codex usage is exact.** Codex logs (`~/.codex/sessions/**/rollout-*.jsonl`)
carry the server's `used_percent` for a primary (5 h) and secondary (weekly) window. The
default takes the max of the two, since hitting either blocks work. Windows whose
`resets_at` has passed count as 0%. Events with an empty `rate_limits` block are skipped
(found by smoke-testing against real logs).

**D-007 No `types-PyYAML`.** mypy is told to ignore missing stubs for `yaml` instead of
adding a dependency not on the approved list. Easy to add later if wanted.

**D-008 Codex flags verified, CLI not installed globally.** `codex` was not on PATH, so
the official `@openai/codex@0.173.0` (the version in the local Codex cache) was fetched into
a throwaway directory just to read `codex exec --help`. Notable: `codex exec` has no
`--ask-for-approval`; the approval policy is passed as `-c approval_policy="never"`.

**D-009 Profiles compile to native flags (verified).**
| profile | Claude Code | Codex | human approval |
|---|---|---|---|
| overnight | `--permission-mode dontAsk`, file tools + allow-listed `Bash(...)` | `-s workspace-write -c approval_policy="never"` | none |
| per_session | `--permission-mode acceptEdits`, same allow-list | same | once per `run` |
| strict | `--permission-mode dontAsk`, file tools only (no shell) | same + network explicitly off | before every provider attempt |

All profiles deny `git push`, `WebFetch` and `WebSearch` for Claude. No profile ever uses
`bypassPermissions`, `--dangerously-*` or `danger-full-access`. With no TTY, approval
defaults to "no" (pause, not proceed). The brief named profiles autonomous / per-session /
per-task / org; v0 uses the `router.yaml` example's names (overnight / per_session /
strict). Org-locked minimum profiles are deferred.

**D-010 Handoff is enforced, not trusted.** The prompt tells the agent to rewrite
HANDOFF.md and append to decisions.log. The router hashes both before the run; if the agent
skipped either, the router writes them itself and logs `agent_skipped_handoff`. On a rate
limit the router writes the handoff *before* switching provider.

**D-011 Checkpoint commits keep hooks on.** `git commit` is run without `--no-verify` so
gitleaks in pre-commit can block a checkpoint that would leak a secret. If a commit fails,
the run continues and the audit log records `commit: null`.

**D-012 Codex model tiers.** `init` reads the account's model list from
`~/.codex/models_cache.json` (the Codex CLI's own cache; there is no list command). That
file does not say which model is smallest, so instead of guessing, every tier uses the
highest-priority model and only `reasoning_effort` varies (low / medium / high). The model
list is written as a comment in `model_routing.yaml` for the user to pick lighter models.
When no cache exists, the model is left empty and the CLI default is used.

**D-013 Task type detection.** Plain-English tasks are matched to task types by phrase
lists (`task_type_keywords` in `model_routing.yaml`), or given with `--type`. Force-opus
keywords match word prefixes ("auth" also catches "authentication"): when in doubt, go up.
The Haiku classifier only runs if no rule matches, is called through `claude -p --model
haiku` (no direct model API, per the brief), and is capped at sonnet.

**D-014 Gates.** `gates` in `router.yaml` is an optional list of commands run after a
successful task. If one fails, the task is retried once on the next tier up. Empty by
default; full eval harness is milestone 2.

**D-015 Generic errors do not fail over.** Only rate limits switch providers (as the brief
specifies). Any other failure writes the handoff, checkpoints and stops, so a broken task is
not silently burned through every provider.

**D-018 Codex tier models (supersedes D-012's "same model for every tier").** The user chose
the mapping: top (= opus) `gpt-6.2-astra`, medium (= sonnet) `gpt-6.2-sol`, light (= haiku)
`gpt-6-luna`, with reasoning effort high / medium / low. These are defaults in
`discovery.py`, checked against the account's model list at `init`; a missing model falls
back to the account's highest-priority model (go up, never down). Users edit
`model_routing.yaml` to change them.

**D-016 License: MIT.** Placeholder choice so the repo is publishable; change freely.

**D-017 Release workflow deferred.** The brief lists `release.yml` in the layout but also
says the release workflow and badges come before going public, not in v0. Not created yet.

**D-019 Claude threshold 50%.** The user set Claude's default cap to 50% (was 70%): once
Claude is over half its window, work goes to Codex. Changed in the `init` template and the
example config.

**D-020 Web and push are switches, on for personal use.** The user wants agents to browse
the web and push. Rather than removing the guard, `router.yaml` has `allow_web` and
`allow_push`: default false in code (safe if the repo goes public), true in the `init`
template. Claude: `WebFetch`/`WebSearch`/`Bash(git push:*)` move from disallowed to
allowed. Codex: `-c web_search="live"` and `-c sandbox_workspace_write.network_access=true`
(push needs the network too). Both keys were verified by running codex 0.173.0 with an
empty `CODEX_HOME`: invalid values are rejected with the list of valid ones. The strict
profile ignores both switches. Still never: `--dangerously-*`, `bypassPermissions`,
`danger-full-access`.

**D-021 Interactive launcher (`codebaton start`, or bare `codebaton`).** The user
wants to pick an agent and then use that CLI's full native power. `start` shows each
agent's live usage against its threshold, recommends the first one under cap, then hands the
terminal to the real interactive CLI (`claude "<prompt>"`, `codex -C <repo> [--search]
"<prompt>"`, `ollama run <model>`). The starting prompt only points the agent at AGENTS.md
and HANDOFF.md and asks it to update them before finishing; nothing else is forced. Choosing
an over-cap agent asks for confirmation. Afterwards the router offers a git checkpoint.
Interactive sessions don't use the permission profiles: the user is present and the CLI asks
for approval itself.

**D-022 Ollama is launcher-only in v0.** The brief puts the Ollama adapter out of scope for
v0 and notes that a bare Ollama model has no file or shell tools (it needs a harness such as
OpenCode). So Ollama appears in the `start` menu as a plain chat (`ollama run <model>`), but
headless `run` never routes to it. It is configured under `ollama:` in `router.yaml`, not in
`providers`.

**D-023 Real Claude percentages (supersedes D-005).** Claude Code's headless stream
(`-p --output-format stream-json --verbose`) includes a `rate_limit_event` whose
`rate_limit_info.unifiedWindows` has `five_hour` and `seven_day` `utilization` (0..1) and
`resetsAt`, the numbers `/usage` shows. Verified with a real call (18% / 17% at the time).
The router saves them after every Claude reply in `~/.codebaton/usage_cache.json`
(override with `CODEBATON_HOME`) and reads them back. The token-budget reader and
`token_budget` setting are removed; thresholds are always percentages.
`status --refresh` makes one tiny Haiku call to fetch fresh numbers. Usage windows are named
`short` (5 h) and `long` (weekly) for every provider; `max` (default) uses the higher.

**D-024 Chat mode is the default.** The user wants to talk to the router like a normal coding
CLI and have work continue across agents. `codebaton` (or `chat`) runs a conversation in
which each message goes to the current agent headlessly, continuing its session
(`claude -p --resume <id>`, `codex exec resume <thread_id>`, both verified). The trade-off,
accepted by the user: the agents' own UI extras (slash commands, live approvals) are not
available inside the chat; `codebaton start` still opens the native apps.

**D-025 Handoff timing.** Based on Anthropic's long-running-agent guidance (git commits plus
a progress file) and practitioner advice (update after each meaningful step, hand off
before the hard limit): the agent updates HANDOFF.md after each step that changes files;
the router commits a git checkpoint after every reply that changed files (free); at
`cap - warn_margin_percent` the router asks the agent once for a full handoff; the switch
itself happens between replies; on a hard limit mid-reply the router writes the handoff
from what it knows (no tokens). Plain questions trigger no HANDOFF.md update.

**D-026 Codex permissions via `-c`.** `codex exec resume` accepts no `-s`/`-C`, so sandbox
and approval settings are passed as `-c sandbox_mode=...` / `-c approval_policy=...`
(verified valid values with codex 0.173.0) and the working directory is the process cwd.

**D-027 `allow_all_commands` switch.** Building a website needs `npm`, `node` and so on, so
Claude may run any shell command when this is on (template: on; code default: off; strict:
ignored). `git push` still follows `allow_push`. Codex already runs commands freely inside
its workspace sandbox.

**D-028 `question` task type in the sonnet tier.** A real test sent "what is git?" to the
top tier because no task type covered plain questions. The classifier can now label
questions, which run on sonnet; force-opus rules still win.

**D-029 Ollama is the chat fallback.** When every coding agent is over its threshold, the
chat answers with `ollama run <model>` (prompt includes HANDOFF.md and recent conversation).
It cannot edit files; headless `run` still never routes to Ollama (D-022).

**D-030 Open the native CLI; routing via session hooks (supersedes D-024 and D-029).** In use,
the router-owned chat was too slow (a new headless process per message, an extra classifier
call, agent exploration) and hid the CLIs' own features. The user wants the real Claude Code
/ Codex interaction with routing added. Now `codebaton` shows usage, picks an agent
(menu, Enter = recommended) and runs its interactive CLI. Routing is attached for that
session only, without touching the user's settings files:
- Claude: `claude --settings <json>` adds a `statusLine` and a `Stop` hook; verified in a real
  session that hooks from `--settings` run, that a Stop hook returning
  `{"decision": "block", "reason": ...}` makes Claude continue (it updated HANDOFF.md), and
  that `stop_hook_active` prevents loops. The status line input carries
  `rate_limits.five_hour/seven_day.used_percentage` and `resets_at` (epoch seconds), which
  also keeps the usage cache fresh.
- Codex: `-c notify=[...]` runs our hook after every turn (verified with a real `codex exec`);
  it checkpoints and sends desktop notifications near/over the threshold.
- `--append-system-prompt` points Claude at AGENTS.md/HANDOFF.md (Codex reads AGENTS.md).
Hooks are fast (status line ~40 ms) and never raise. The chat engine and the Ollama chat
adapter were deleted; Ollama remains a menu option (`ollama run`).

**D-031 Threshold behaviour: warn, don't kill.** User's choice. Near the threshold the agent
is asked once for a full handoff; over it, the user is told to /exit. On exit over the
threshold the router offers to continue in the next agent (default yes), which starts with a
takeover prompt. The router never closes an agent mid-change.

**D-032 Session start model.** User's choice: the CLI's own default unless
`--model haiku|sonnet|opus` is given (mapped per provider via model_routing.yaml); `/model`
inside the session works natively. Automatic tiering applies to `run` only.

**D-033 Project moved out of iCloud.** `~/Desktop` is iCloud-synced on this machine, which
created `cli 2.py`-style duplicates in `.venv` (breaking imports) and the hidden `.pth`
flag (D-004). The repo now lives in `~/Projects/codebaton`; a normal editable `uv sync`
works there.

**D-034 Simpler everyday commands.** The user found `init` and `run` confusing. First use in
a folder now offers setup automatically (`init` stays for explicit use); `run` is labelled
"autopilot" in help. Added `codebaton use claude|codex|ollama` and `codebaton help` /
`-h`, with an examples-first help text.

**D-035 Token economy.** Routing itself costs no tokens (hooks read local files and git). Costs
that remain are kept small: sessions start with no prompt unless the user gives one; the
handoff request happens once per session; HANDOFF.md is kept under ~60 lines (it is read at
every handover) with history in decisions.log; `run` classifies with free rules before any
Haiku call.

**D-036 Plain editable install.** Outside iCloud the editable install works, so
`scripts/check.sh` uses a normal `uv sync` / `uv run` again (D-004's non-editable workaround
left a stale copy of the package after checks).

**D-037 Local model: gpt-oss-20b, driven by Codex's agent.** For the "both cloud agents are over
their thresholds" case the user wants a local model that writes code like they do. On this
machine (M3 Pro, 18 GB unified memory) the pick is `gpt-oss:20b`: a 21B mixture-of-experts
model with 3.6B active parameters (fast on 18 GB), about 14 GB on disk, and the model the
Codex CLI's local mode is built around. Choosing Ollama in the menu now runs
`codex --oss --local-provider ollama -m <model>` (flags verified with codex 0.173.0), so the
local model gets Codex's file and shell tools plus the router's checkpoint hook. Without Codex
installed it falls back to plain `ollama run` chat. Ollama installed via Homebrew and started
as a background service (`brew services start ollama`).

**D-038 Local model measurements (M3 Pro, 18 GB).** Ollama's default context is 4,096 tokens,
but Codex's own instructions are ~38K tokens, so a 64K-context variant is required
(`gpt-oss-20b-64k:latest`, created with a Modelfile `PARAMETER num_ctx 65536`; it shares the
13 GB download). It works: it wrote and edited `hello.py` correctly through Codex. But it is
slow on 18 GB: 6.4 min cold and 3.2 min warm for a one-function edit, about 14 GB resident
(13% on CPU), and the Mac becomes sluggish while it is loaded. A 48K context was slower.
Qwen3 8B cannot be used with Codex (its 40,960-token maximum context is smaller than Codex's
~47K-token prompt in its tokenizer). Conclusion: the local model is an emergency fallback
only. A lighter agent harness with a smaller prompt (e.g. OpenCode) is the way to make
small local models usable, and is planned for later.

**D-039 Memory safety for local models; qwen3:4b as the local fallback.** The Mac froze
(forced restart, macOS "button reset" record, no kernel panic) when gpt-oss-20b loaded: ~14 GB
resident on an 18 GB machine plus a llama.cpp prompt cache allowed up to 8 GB. Not malware:
Ollama came from Homebrew core as a checksum-verified bottle, and the model from the official
Ollama registry is a GGUF data file. Changes:
- gpt-oss models removed.
- `codebaton install-model [name]` (default `qwen3:4b`) estimates running memory before any
  download: it reads the model's GGUF header from the registry (first ~16 MB only) to get
  layers, KV heads and key/value sizes, computes the 64K-context KV cache (q8_0), adds weights
  and 1 GB overhead, and compares with total and currently free memory (`sysctl hw.memsize`,
  `vm_stat`). Verdicts: ok (at most half the machine and free now), tight, too_big (> 75%,
  where the prompt defaults to No). Models whose max context is below Codex's ~64K need are
  refused. After the download it creates a 64K-context variant (`<name>-agent`, same weights)
  and points router.yaml at it.
- Opening Ollama runs the same check first, from the saved estimate.
- Measured choices: qwen3:4b = Qwen3 4B Thinking 2507, 2.5 GB, 262,144-token max context, tool
  support, ~8.6 GB running at 64K. qwen3:8b (40,960) and qwen2.5-coder:7b (32,768) cannot hold
  Codex's prompt. gpt-oss-20b estimates 16.5 GB (too_big), consistent with the freeze.

**D-040 Lightest local model, chat mode, Ollama on demand.** qwen3:4b ran fully on the GPU
(8.0 GB, close to the 8.6 GB estimate) but "who are you" still took 5+ min: the log shows Codex
sends ~47K tokens of instructions and this GPU processes ~150 tokens/s, so the reply cannot
start until that is read. Changes:
- qwen3:4b removed; `llama3.2:1b` installed (1.3 GB, 131K max context, ~3.5 GB running; 3.0 GB
  measured). Through Codex it answered "who are you" in 78 s; as plain chat in ~1 s.
- `ollama.mode: agent | chat` in router.yaml and `--chat` on `use`/`start`: chat runs
  `ollama run` (instant, no file edits); agent runs through Codex (edits code, slow first reply,
  with a warning shown before opening).
- Ollama no longer runs as an always-on background service (`brew services stop ollama`). The
  router starts `ollama serve` when an Ollama session or install needs it and stops it
  afterwards (only if it started it). Installed models are read from Ollama's manifest folders,
  including the newer `manifests-v2` (symlinks; models made with `ollama create` live only
  there), so the menu works while the server is off.


**D-041 Open-source readiness.** Before publishing:
- Started outside a git repository, the router now warns and defaults to "no" before
  creating its files (an earlier run in `~/Projects` scattered setup files there). Without
  `--repo`, the project root is the top of the enclosing git repository, so starting in a
  subfolder works.
- New projects get `allow_web`, `allow_push` and `allow_all_commands` set to false; users
  opt in. Existing `router.yaml` files are untouched.
- The `codebaton-mcp` console script is not installed until the MCP server exists (it
  only printed "not implemented"). The module stays.
- `--version`; `__version__` comes from package metadata, so `pyproject.toml` is the only
  place a version is written.
- The original design PDF is a private brief for the assistant, not for publication: it is
  kept locally in `docs/design/` (gitignored) and removed from the tracked files. Local
  history was rewritten (`git filter-branch`, every commit on main) so it never appears;
  GitHub keeps the old history until the owner force-pushes, and old commit IDs can stay
  reachable on GitHub for a while, so the owner may prefer a fresh public repository.

**D-042 Versioning: SemVer + Conventional Commits + release-please + Trusted Publishing (supersedes D-017).**
Chosen because it needs no manual steps and no stored secrets: commit messages decide the
version, release-please keeps a Release PR (version bump in `pyproject.toml` and `uv.lock`
plus a CHANGELOG section), and merging it tags, releases and uploads to PyPI via OIDC.
Publishing runs inside the release workflow because events created with `GITHUB_TOKEN` do
not trigger other workflows. Alternatives considered: python-semantic-release (releases on
every qualifying push, less control), commitizen (manual bump command), hand-edited versions
(the drift this replaces). Checkpoint commits became `chore(codebaton): ...` so they never
trigger releases. Dependabot commits use `chore(deps)` / `ci` prefixes. Details:
`docs/releasing.md`.

**D-043 Architecture diagram as generated SVG.** The README shows a C4 level 3 component
diagram (`docs/assets/architecture.svg`) with dashed "coming soon" boxes for the next
milestones. SVG rather than Mermaid because PyPI does not render Mermaid; the SVG is
generated by `scripts/architecture_diagram.py` so it stays editable. `docs/architecture.md`
adds a Mermaid C4 level 1 context view for GitHub readers.

**D-044 Checkpoints commit only the agent's turn.** A Codex session open in this repo
committed another agent's unrelated, uncommitted work, because checkpoints ran
`git add -A`. Now, when a session opens, the router records every uncommitted file with a
content hash (`.codebaton/baseline.json`). Each checkpoint commits only the files that
are new or different since that baseline (`git add -A -- <paths>` then
`git commit -- <paths>`, so the user's other staged files stay staged), then moves the
baseline on. If a commit is refused (e.g. by a pre-commit hook), those files stay pending.
A session opened by an older version has no baseline: the first checkpoint only records one
and commits nothing. A file that was dirty before the session and then edited by the agent
is committed whole (git cannot split one file's changes by author). `run` still commits
everything, since it owns the repo for the task.

**D-045 Renamed to codebaton.** "agent-router" was generic and already used by another
GitHub project. Market research (December 2026) found many small "fail over from Claude to
Codex" tools with almost no stars, while tools about seeing usage limits (8.8k stars) and
"never hit limits" proxies (30k+) are very popular. The new name and pitch lead with live
limits, hand-over without losing the thread, and "no proxy, no API keys". Command, package
and repository are `codebaton`; state lives in `.codebaton/` and `~/.codebaton` (the old
`~/.agent_router` is moved once, automatically).

**D-046 `codebaton watch`.** A live monitor of every agent's windows (bars with the
threshold marked, reset countdowns, data age), from the same local sources as routing, so it
costs no tokens. `--json` serves scripts and menu-bar widgets. Works in any folder.

**D-047 Organisation policy.** The design's "org" profile became a machine-wide YAML file
(`/etc/codebaton/policy.yaml`, plus `$CODEBATON_POLICY`; see D-049) that only ever tightens a
project's settings: minimum profile, denied switches, allowed agents, required checkpoints
and a maximum threshold. Every change it makes is printed. Unknown keys are rejected.

**D-048 `codebaton report` and Claude PR reviews.** Reports summarise the local audit log
(JSON/CSV) so teams can aggregate without a server. Pull requests are reviewed by Claude via
anthropics/claude-code-action (pinned), using the maintainer's subscription token; fork PRs
are skipped by the action's default, only owner/members/collaborators can trigger
`@claude`, Claude gets read and comment tools only, and jobs skip until the secret exists.

**D-049 The machine policy can't be escaped.** `/etc/codebaton/policy.yaml` now always
applies when it exists. `$CODEBATON_POLICY` only adds a second policy, merged rule by rule
keeping the stricter value (stricter profile, union of denials, intersection of allowed
agents, lower cap). Before this, setting the variable replaced the machine file, so any user
could opt out. The README states plainly that the policy governs sessions started through
codebaton and is not a security boundary.

**D-050 Codebaton symbol.** Replace the generic tilted capsule with custom vector geometry:
two angular code brackets represent the agents, a diagonal baton connects them, and an
open diamond marks the saved checkpoint. Keep the mark as an editable, transparent SVG
in `docs/assets/codebaton-symbol.svg`, with matching geometry embedded in the README hero
so the hero renders as a self-contained image. Use shape as well as colour to communicate
the handoff.

**D-051 Octopus mascot (supersedes D-050).** Owner requested an octopus linking agents.
Use custom SVG geometry with eight arms: two reach Codex and Claude Code terminal badges;
six remain empty. Retain the checkpoint diamond as a small forehead detail. Expand the
README hero so the mascot and terminal badges remain legible. The badges are drawn terminal
representations with agent labels, not downloaded brand assets. Keep this iteration local
for review without committing or pushing.

**D-050 Files live in `.codebaton/`.** Settings, model tiers, handoff notes and the
decision log moved out of the project root, where they could collide with a project's own
`HANDOFF.md` or `decisions.log`. Only the handoff notes and decision log are committed (via
`!` lines in `.gitignore`). The project's `AGENTS.md`/`CLAUDE.md` are read, never created:
the hand-over conventions reach Claude through `--append-system-prompt` and Codex through
`-c developer_instructions=...` (verified with codex-cli 0.174). 0.1 projects keep working
from the root until codebaton's one-time offer moves them (`core/paths.py`).

**D-051 Normal sessions start Claude on `claude_model` (default `opusplan`).** Neither
Claude Code nor Codex has a per-request "auto" model, and codebaton cannot see the task in
an interactive session before the agent opens, so task-based tiers stay with autopilot
(`codebaton run`). `opusplan` is Claude Code's own alias (Opus in plan mode, Sonnet for
execution), which stretches subscription limits without any guessing. `default` leaves the
choice to Claude Code; `--model` still picks a tier.

**D-052 Threshold edits apply to an open session.** Hooks re-read the config when its
modification time changes (and only then), with the organisation policy applied; an invalid
or half-saved file keeps the last good threshold. Previously the threshold was frozen when
the session opened, so lowering it mid-session did nothing.

**D-053 Missing checkpoints are visible.** Outside a git repository every start prints a
warning and the status line ends with `· no checkpoints` (`git_checkpoint: false` hides
both). The over-threshold status line is shortened to `… / 50% · ⚠ /exit → Codex`, usage
first, so the action fits narrow terminals; the Stop hook adds a chat message naming the
next agent and the handoff file.

**D-054 Colour and a pip-style update notice.** The status line is coloured with ANSI codes
(Claude Code renders them): red for `⚠ /exit → <next>`, yellow near the threshold. On
`codebaton` and `codebaton status`, a daily, anonymous PyPI lookup (1.5 s timeout, cached in
`~/.codebaton`, silent on any failure) prints the new version, a link to its release notes
and the upgrade command for the detected install method (pipx, uv tool, or pip with the
running interpreter). It is skipped for editable installs, in CI and with
`CODEBATON_NO_UPDATE_CHECK`. Prompted by a project whose own venv held an old copy of
codebaton that silently shadowed the current one.
`codebaton update [VERSION]` runs that same command (or pins a version with
`pipx install --force` / `uv tool install --force` / `pip install codebaton==X`), so the
notice can say one thing everywhere; source checkouts are told to `git pull` instead.
The lookup runs in a background thread for any command in a terminal and the notice is
printed when the command ends (after the agent session, for `codebaton`), as gh does; it
waits at most 0.5 s more for a slow lookup. It is only shown after a successful finish, so
not after Ctrl+C or an error, nor when the agent itself exits non-zero (accepted: the next
command shows it). No lookup at all for `update`, `help`, `--help`, `--version`, or when
output is not a terminal. Cache writes are atomic and the attempt is recorded before the
lookup (fresh for one hour until PyPI answers), so a command that ends first doesn't make
every later command retry, and a slow network delays the notice by an hour, not a day.

**D-055 One state file per session.** Each launch gets an id (`<agent>-<pid>-<random>`) and
its own `.codebaton/sessions/<id>.json`. The id reaches the hooks through the
`CODEBATON_SESSION` environment variable, which Claude Code and Codex pass on to the
commands they run, so hook command lines stay unchanged (verified 2026-12-20 with a real
run of each: Claude Code 2.1.351's Stop hook and codex-cli 0.179.0's `notify` program both
received it). Before this, one shared
`session.json` per project meant a second session (a Codex one opened while a Claude one was
running) overwrote the first's state: Claude's status line said "Codex · next: Claude". The
file is removed when the session ends; files whose codebaton process is gone are cleaned up
at the next start. The shared `session.json` is still written as a fallback for hooks that
don't get the variable, and read by sessions opened with older versions. A separate
`session.owner` file records which session wrote it last (kept out of `session.json` so
older versions can still load it); it is removed when that session ends, never while a
session from an older version (no owner file) may still need it. Loading ignores unknown
keys, so later versions can add fields safely. Writes use a per-process temp file,
so two sessions starting at once can't collide. A crashed session is detected by its codebaton process id, so a
reused id can rarely show a false "another session is open" warning. Git can't tell which
agent changed a file, so while another session is open in the same project, checkpoints
pause (warning at start, `checkpoints paused (2 sessions)` in the status line), and the
edits made during that time are left uncommitted for the user instead of being filed under
one agent's name. Hooks without a session id (older sessions) checkpoint as before. Which limit crossed the threshold is read from the readers' own window
numbers (`UsageReading.windows`), not from display text.
