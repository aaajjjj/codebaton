# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- `agent-router` now opens the real Claude Code / Codex CLI with usage routing attached via
  session-only hooks (status bar, checkpoints, handoff request, threshold warning, handover
  on exit). The slower router-owned chat mode was removed.

### Added
- Chat mode (default command): conversation that switches agents automatically at thresholds,
  with `/use`, `/model`, `/status`, `/handoff`, `/new`.
- Real usage percentages for Claude (reported with each reply) and `status --refresh`.
- Pre-threshold handoff request; Ollama chat fallback; live progress lines.
- `allow_web`, `allow_push`, `allow_all_commands` switches; interactive `start` menu.
- Codex tiers mapped to gpt-6-luna / gpt-6.2-sol / gpt-6.2-astra.
- v0: `agent-router init`, `run`, `status`.
- Provider adapters for Claude Code (`claude -p`) and Codex (`codex exec`).
- Usage readers for Claude Code and Codex local session logs, with a manual fallback.
- Failover on rate limits with a handoff written before every switch.
- Approval profiles (overnight, per_session, strict) compiled to native CLI flags.
- Model tier routing (haiku / sonnet / opus) via `model_routing.yaml`.
- JSONL audit log; git checkpoint after every task.
- CI: ruff, mypy, pytest, pip-audit, gitleaks, CodeQL, OpenSSF Scorecard; Dependabot.
