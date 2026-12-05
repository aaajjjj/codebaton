# HANDOFF

## Goal
codebaton v0: open the real Claude Code / Codex CLI with usage routing attached, and keep
work going when an agent nears its threshold. Personal use first; open source / MCP later.

## Done
- Native sessions with session-only hooks (status line, turn-only checkpoints, handoff
  request, threshold warning, hand-over on exit); `use`, `help`, auto-setup.
- Real usage %: Claude from its replies/status line, Codex from its logs.
- Local models: memory check, `install-model` picker, Ollama on demand, `--chat` mode.
- Open-source prep (D-041..D-044): git-repo warning, safe defaults, `--version`, README with
  C4 L3 diagram, release-please + PyPI Trusted Publishing, turn-only checkpoints.
- Renamed to codebaton (D-045); `watch`, `report`, organisation policy, Claude PR reviews
  (D-046..D-048).

## Next
- Owner: commit, rename the GitHub repo to `codebaton`, force-push the rewritten history
  (design PDF removed). Backup: ~/Projects/agent-router-backup-20261205.bundle.
- Owner: make the repo public, then the one-time setup in docs/releasing.md, then merge the
  0.1.0 Release PR. Launch kit: ~/Projects/codebaton-launch-kit.md (not in the repo).
- Milestone 2 (quality gates, style contract) per the local design brief (docs/design/).
- Later: Gemini CLI provider, menu-bar widget, lighter local harness.

## Open questions
- (none)
