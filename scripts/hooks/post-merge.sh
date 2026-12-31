#!/bin/bash
# Post-merge hook: update local dependencies
set -e

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_PYTHON="$("$HOOK_DIR/resolve_venv_python.sh" "$REPO_ROOT")"

echo "=== Post-merge: update dependencies ==="
"$VENV_PYTHON" -m pip install -e "$REPO_ROOT" -q

echo "=== Post-merge: done ==="
