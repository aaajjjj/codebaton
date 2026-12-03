# Architecture (v0)

The full design (5 layers, milestone 2, extensibility) lives in
`Coding Agent — Architecture.pdf` next to this repo. This page describes what v0
actually implements and the real-world facts it depends on.

## Flow of `agent-router run "<task>"`

```
task ─▶ model tier decision ─▶ approval (profile) ─▶ budget: % used per provider
                                                         │
             ┌───────────────────────────────────────────┘
             ▼
   first provider under cap ──▶ adapter runs CLI headlessly in the repo
             │                        │
             │          ┌─────────────┼────────────────┐
             │          ▼             ▼                ▼
             │        ok         rate limited        error
             │          │             │                │
             │   enforce handoff  mark exhausted,   write handoff,
             │   run gates        write handoff,    checkpoint, stop
             │   checkpoint       checkpoint,
             │                    next provider ──▶ (loop)
             ▼
   audit log: every tier decision, route, approval, provider call, checkpoint
```

## Modules

| Module | Role |
|---|---|
| `cli.py` | Typer CLI: `init`, `run`, `status` |
| `config.py` | Pydantic models for `router.yaml` / `model_routing.yaml`; rejects secrets |
| `discovery.py` | Reads the Codex model list for `init` |
| `core/router.py` | `select_provider` + `Orchestrator` (the run loop and failover) |
| `core/budget.py` | Percent used per provider; manual fallback; exhaustion marks |
| `core/handoff.py` | AGENTS.md / HANDOFF.md / decisions.log, prompt building, git checkpoints |
| `core/policy.py` | Profiles → native CLI permission flags; approval points |
| `core/model_routing.py` | Tier decision (rules, force-opus, classifier), tier → native model |
| `core/audit.py` | JSONL audit log with credential redaction |
| `plugins/base.py` | Protocols: `ProviderAdapter`, `UsageReader`, `Executor`, `Notifier` |
| `plugins/registry.py` | Resolves built-in names or `module:Class` from config |
| `plugins/providers/` | `claude_code.py`, `codex.py` |
| `plugins/usage/` | `claude_logs.py`, `codex_logs.py`, `manual.py` |
| `plugins/executors/local.py` | Local subprocess executor |
| `mcp/server.py` | Stub for the future MCP server |

State lives in `<repo>/.agent_router/` (gitignored): `audit.jsonl`, `exhausted.json`,
`manual_budget.json`.

## Verified CLI interfaces

**Claude Code 2.1.334** (`claude --help`): prompt on stdin to `claude -p --output-format
json [--model haiku|sonnet|opus] --permission-mode <mode> --allowedTools ...
--disallowedTools ...`. JSON result: `{"is_error": bool, "result": str, ...}`.

**Codex CLI 0.173.0** (`codex exec --help`): `codex exec --json -C <repo> [-m <model>]
[-c model_reasoning_effort="<effort>"] -s workspace-write -c approval_policy="never" -`
(`-` = prompt from stdin). Output is JSONL events.

Rate limits are detected from the result payload, JSONL events
(`rate_limit_reached_type` non-null) or stdout/stderr text ("usage limit", "rate limit",
"429", ...). A false positive only causes a safe failover.

## Usage log formats (discovered on a real machine)

**Claude Code**: `~/.claude/projects/<escaped-cwd>/<session-id>.jsonl`. Assistant lines:

```json
{"type": "assistant", "timestamp": "2026-12-01T14:33:53.460Z", "requestId": "...",
 "message": {"id": "...", "model": "...", "usage": {"input_tokens": 2,
   "output_tokens": 675, "cache_creation_input_tokens": 689,
   "cache_read_input_tokens": 179062}}}
```

No percent-of-plan anywhere → token budget or manual fallback (decision D-005).

**Codex**: `~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<id>.jsonl`. Token-count events:

```json
{"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
  "primary":   {"used_percent": 83.0, "window_minutes": 300,   "resets_at": 1793572667},
  "secondary": {"used_percent": 16.0, "window_minutes": 10080, "resets_at": 1794077118},
  "rate_limit_reached_type": null}}}
```

Exact server-side percentages (decision D-006).

## Extending

Implement a Protocol from `plugins/base.py` and name it in config as `module:Class`:

```yaml
providers:
  - name: my_agent
    cap_percent: 80
    adapter: my_package.adapters:MyAdapter   # takes the executor in __init__
    usage:
      reader: my_package.usage:MyReader      # no-arg constructor
```

Policy flags for a new adapter go in `core/policy.py`; the core loop does not change.
