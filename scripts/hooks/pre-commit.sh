#!/bin/bash
# Быстрый pre-commit: staged secrets + collection затронутых тестов
set -e

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_PYTHON="$("$HOOK_DIR/resolve_venv_python.sh" "$REPO_ROOT")"

cd "$REPO_ROOT"

echo "=== Pre-commit: secrets check ==="
"$VENV_PYTHON" scripts/check_secrets.py --strict --staged

STAGED_PATHS=()
while IFS= read -r path; do
    [ -n "$path" ] && STAGED_PATHS+=("$path")
done < <(git diff --cached --name-only --diff-filter=ACMR)

FULL_COLLECTION_REQUIRED=false
TARGETED_TESTS=()
for path in "${STAGED_PATHS[@]}"; do
    case "$path" in
        conftest.py|pyproject.toml|utils/pytest_*.py|utils/test_layer_contracts.py)
            FULL_COLLECTION_REQUIRED=true
            ;;
        tests/test_*.py|tests/**/test_*.py)
            TARGETED_TESTS+=("$path")
            ;;
    esac
done

if [ "$FULL_COLLECTION_REQUIRED" = true ]; then
    echo "=== Pre-commit: full pytest collection (framework contract changed) ==="
    "$VENV_PYTHON" -m pytest tests/ --collect-only -q
elif [ "${#TARGETED_TESTS[@]}" -gt 0 ]; then
    echo "=== Pre-commit: staged pytest collection ==="
    "$VENV_PYTHON" -m pytest --collect-only -q "${TARGETED_TESTS[@]}"
else
    echo "=== Pre-commit: pytest collection skipped (no staged tests) ==="
fi

echo "=== Pre-commit OK ==="
