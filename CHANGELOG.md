# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- v0: `agent-router init`, `run`, `status`.
- Provider adapters for Claude Code (`claude -p`) and Codex (`codex exec`).
- Usage readers for Claude Code and Codex local session logs, with a manual fallback.
- Failover on rate limits with a handoff written before every switch.
- Approval profiles (overnight, per_session, strict) compiled to native CLI flags.
- Model tier routing (haiku / sonnet / opus) via `model_routing.yaml`.
- JSONL audit log; git checkpoint after every task.
- CI: ruff, mypy, pytest, pip-audit, gitleaks, CodeQL, OpenSSF Scorecard; Dependabot.
