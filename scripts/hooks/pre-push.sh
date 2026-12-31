#!/bin/bash
# Тяжёлый pre-push: единая collection всего pytest inventory
set -e

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_PYTHON="$("$HOOK_DIR/resolve_venv_python.sh" "$REPO_ROOT")"

cd "$REPO_ROOT"

echo "=== Pre-push: full pytest collection ==="
"$VENV_PYTHON" -m pytest tests/ --collect-only -q

echo "=== Pre-push OK ==="
