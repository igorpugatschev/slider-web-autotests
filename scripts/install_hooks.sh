#!/bin/bash
# Install git hooks for the project
# Usage: bash scripts/install_hooks.sh

set -e

HOOKS_SRC="scripts/hooks"
HOOKS_DST="$(git rev-parse --path-format=absolute --git-path hooks)"

echo "=== Installing git hooks ==="

cp "scripts/resolve_venv_python.sh" "$HOOKS_DST/resolve_venv_python.sh"
chmod +x "$HOOKS_DST/resolve_venv_python.sh"
echo "  Installed: resolve_venv_python.sh"

for hook in pre-commit pre-push post-merge; do
    if [ -f "$HOOKS_SRC/$hook.sh" ]; then
        cp "$HOOKS_SRC/$hook.sh" "$HOOKS_DST/$hook"
        chmod +x "$HOOKS_DST/$hook"
        echo "  Installed: $hook"
    fi
done

echo "=== Done ==="
