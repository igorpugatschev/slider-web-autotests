#!/usr/bin/env bash
# Регенерация Postman-коллекций из openapi.
# Запуск: bash postman/regenerate.sh
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PYTHON_BIN="$("$REPO_ROOT/scripts/resolve_venv_python.sh" "$REPO_ROOT")"
cd "$SCRIPT_DIR"

echo "→ Главная коллекция (openapi.json)..."
npx --yes openapi-to-postmanv2@4 \
  -s openapi.json \
  -o collections/SliderAI_Integration_Tests.postman_collection.json \
  -p

echo "→ Web Search коллекция (openapi_websearch.json)..."
npx --yes openapi-to-postmanv2@4 \
  -s openapi_websearch.json \
  -o collections/SliderAI_WebSearch.postman_collection.json \
  -p

# Унификация переменной base_url (через python — sed капризничает)
"$PYTHON_BIN" - <<'PY'
import pathlib
for fp in [
    "collections/SliderAI_Integration_Tests.postman_collection.json",
    "collections/SliderAI_WebSearch.postman_collection.json",
]:
    p = pathlib.Path(fp)
    p.write_text(p.read_text().replace("{{baseUrl}}", "{{base_url}}"))
print("base_url унифицирован.")
PY

echo "Готово."
