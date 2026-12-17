# AGENTS.md

Shared instructions for every coding agent working in this repo (Codex reads this
natively; Claude Code is pointed here by the router).

## Goal
codebaton: a CLI that routes coding work across agents (Claude Code, Codex, Ollama) by
usage threshold, so work never stops when one agent is near its limit. Personal use first;
later published as an open-source package and an MCP server. Design: see
`docs/architecture.md`; decisions: `docs/decisions.md`; original brief: a
private PDF kept locally in `docs/design/` (gitignored, never commit it).

## Conventions
- Python 3.11+, managed with uv. Source in `src/codebaton/`, tests in `tests/`.
- Run `scripts/check.sh` (ruff format, ruff lint, mypy strict, pytest) before finishing.
- Tests use synthetic data and fake executors only; never call real agents in tests.
- New capabilities are plug-ins behind the Protocols in `plugins/base.py`; keep the core small.
- Verify any agent CLI flag with its `--help` before using it; never guess.
- Record non-obvious decisions in `docs/decisions.md`.
- Never write secrets into files; read keys from env vars or the OS keychain.
- Commit messages and PR titles use Conventional Commits (`feat:`, `fix:`, `docs:`, ...);
  releases and CHANGELOG.md are generated from them (docs/releasing.md). Never bump
  versions or edit released CHANGELOG sections by hand.
- After work that changes files, update .codebaton/handoff.md and append one line to
  .codebaton/decisions.log.
  Plain questions need no update.
