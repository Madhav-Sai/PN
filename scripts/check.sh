#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
export NEXT_TELEMETRY_DISABLED=1
python3 design/verify_blueprint.py
python3 planning/generate_todo.py --check
python3 planning/check_order.py
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
