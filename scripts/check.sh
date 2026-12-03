#!/usr/bin/env bash
# Local quality gate: the same checks CI runs. Usage: scripts/check.sh
#
# The project is installed non-editable and rebuilt on every run, so tests always exercise
# the installed package (src layout). This also avoids a macOS problem where the editable
# install's .pth file gets the "hidden" flag and Python 3.13+ silently ignores it.
set -euo pipefail
cd "$(dirname "$0")/.."
UV="${UV:-uv}"
command -v "$UV" >/dev/null 2>&1 || UV=".venv/bin/uv"
run() { "$UV" run --no-editable --reinstall-package agent-router "$@"; }
run ruff format --check .
run ruff check .
run mypy
run pytest -q
