# HANDOFF

## Goal
agent-router v0: open the real Claude Code / Codex CLI with usage routing attached, and keep
work going when an agent nears its threshold. Personal use first; open source / MCP later.

## Done
- Native sessions with session-only hooks (status bar, checkpoints, handoff request,
  threshold warning, handover on exit); `use`, `help`, auto-setup.
- Real usage %: Claude from its replies/status line, Codex from its logs.
- Local models: memory safety check, `install-model` picker, Ollama started on demand,
  `--chat` mode. Installed: llama3.2:1b (+ llama3.2-1b-agent, 64K context).
- Measured: local agent mode via Codex is slow on 18 GB (Codex sends ~47K tokens; 78 s first
  reply with llama3.2:1b); chat mode answers in ~1 s. See docs/decisions.md D-038..D-040.

## Next
- User tests `agent-router use ollama --chat` and `agent-router use ollama`.
- Milestone 2 (quality gates, style contract) per the architecture PDF.
- Later: lighter local agent harness (e.g. OpenCode) so small models can edit code quickly.

## Open questions
- End-of-session checkpoints commit everything uncommitted in the repo (by design); revisit
  if that surprises users.
