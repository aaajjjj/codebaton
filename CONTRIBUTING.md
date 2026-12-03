# Contributing

## Setup

```bash
uv sync                    # creates .venv with pinned dependencies (uv.lock)
uvx pre-commit install     # ruff, mypy, gitleaks before every commit
scripts/check.sh           # ruff format, ruff lint, mypy, pytest
```

## Rules

- Tests first, small commits, one component at a time.
- Synthetic test data only. Never commit real logs, keys or config.
- New dependencies need a reason in the PR and an entry in `docs/decisions.md`.
- New capability? Add a plug-in behind an interface in `src/agent_router/plugins/base.py`
  rather than changing the core.
- Record non-obvious decisions in `docs/decisions.md`.
