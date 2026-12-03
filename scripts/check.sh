#!/usr/bin/env bash
# Local quality gate: the same checks CI runs. Usage: scripts/check.sh
# Keep the project out of iCloud-synced folders (Desktop/Documents): iCloud duplicates files
# inside .venv ("cli 2.py") and hides .pth files, which breaks the editable install.
set -euo pipefail
cd "$(dirname "$0")/.."
UV="${UV:-uv}"
command -v "$UV" >/dev/null 2>&1 || UV=".venv/bin/uv"
"$UV" sync --quiet
"$UV" run ruff format --check .
"$UV" run ruff check .
"$UV" run mypy
"$UV" run pytest -q
