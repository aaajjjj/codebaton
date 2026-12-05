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

- Open-source prep (D-041..D-043): git-repo warning, safe permission defaults, `--version`,
  README for strangers with C4 L3 diagram, release-please + PyPI Trusted Publishing.

## Next
- User reviews the open-source prep diff, commits and pushes (assistant must not push).
- Owner one-time setup in docs/releasing.md (Actions PR permission, `pypi` environment,
  PyPI pending publisher), then make the repo public.
- PDF removed from local history (2026-12-05); owner force-pushes when ready
  (`git push --force-with-lease origin main`). Backup: ~/Projects/agent-router-backup-20261205.bundle
- Milestone 2 (quality gates, style contract) per the local design brief (docs/design/).
- Later: lighter local agent harness (e.g. OpenCode) so small models can edit code quickly.

## Open questions
- (none)
