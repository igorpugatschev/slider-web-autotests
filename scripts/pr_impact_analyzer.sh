#!/bin/bash
# Wrapper for CI: analyse PR impact and post to GitLab MR
# Usage: ./scripts/pr_impact_analyzer.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON_BIN="$("$SCRIPT_DIR/resolve_venv_python.sh" "$REPO_ROOT")"
cd "$REPO_ROOT"

echo "=== QA Impact Analysis ==="

# Проверяем, что мы в CI
if [ -z "$CI_PROJECT_ID" ] || [ -z "$CI_MERGE_REQUEST_IID" ]; then
    echo "Не CI-окружение. Запуск без публикации в GitLab."
    "$PYTHON_BIN" scripts/pr_impact_report.py
    exit 0
fi

# Убеждаемся, что карта влияния актуальна
if [ ! -f impact_mapping.json ]; then
    echo "Строим карту влияния..."
    "$PYTHON_BIN" scripts/build_impact_mapping.py
fi

# Запускаем анализ и публикуем в GitLab
echo "Анализируем изменения..."
"$PYTHON_BIN" scripts/pr_impact_report.py \
    --diff-range "origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME...HEAD" \
    --post-to-gitlab \
    --project-id "$CI_PROJECT_ID" \
    --mr-iid "$CI_MERGE_REQUEST_IID" \
    --output "impact-report-${CI_MERGE_REQUEST_IID}.md"

echo "=== Impact Analysis complete ==="
