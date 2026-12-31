#!/usr/bin/env bash
# ===========================================================================
# run_tests.sh — Утилита для запуска автотестов Slider API
#
# Использование:
#   ./scripts/run_tests.sh                    # stage, все тесты
#   ./scripts/run_tests.sh -e dev             # dev, все тесты
#   ./scripts/run_tests.sh -e prod -f "not security"  # prod, без security
#   ./scripts/run_tests.sh -e stage -k auth   # stage, только auth
#   ./scripts/run_tests.sh --help             # справка
#
# Варианты с кастомными credentials:
#   VALID_EMAIL="admin@test.com" VALID_PASSWORD="xxx" ./scripts/run_tests.sh -e dev
# ===========================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# ------------------------------------------------------------------
# Парсинг аргументов
# ------------------------------------------------------------------
ENV="stage"
FILTER=""
ALLURE_DIR=""
HELP=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    -e|--env)
      ENV="$2"
      shift 2
      ;;
    -f|--filter)
      FILTER="$2"
      shift 2
      ;;
    -k)
      FILTER="$2"
      shift 2
      ;;
    -a|--allure)
      ALLURE_DIR="$2"
      shift 2
      ;;
    -h|--help)
      HELP=true
      shift
      ;;
    *)
      echo "Неизвестный аргумент: $1"
      echo "Запустите с --help для справки."
      exit 1
      ;;
  esac
done

if $HELP; then
  cat <<EOF
Использование: ./scripts/run_tests.sh [опции]

Опции:
  -e, --env ENV     Целевое окружение: stage, dev, prod (по умолч.: stage)
  -f, --filter EXPR Фильтр тестов (передаётся в pytest -k)
  -k EXPR           То же, что --filter
  -a, --allure DIR  Сохранить Allure-отчёт в указанную директорию
  -h, --help        Показать справку

Примеры:
  ./scripts/run_tests.sh -e dev -f "not security"
  ./scripts/run_tests.sh -e prod -a ./my-allure-report

Переменные окружения (переопределяют .env):
  VALID_EMAIL VALID_PASSWORD SECOND_EMAIL SECOND_PASSWORD
  ADMIN_EMAIL ADMIN_PASSWORD DB_HOST DB_PORT DB_USER DB_PASSWORD DB_NAME
EOF
  exit 0
fi

# ------------------------------------------------------------------
# Валидация
# ------------------------------------------------------------------
if [[ ! "$ENV" =~ ^(stage|dev|prod)$ ]]; then
  echo "ОШИБКА: окружение '$ENV' недопустимо. Используйте: stage, dev, prod."
  exit 1
fi

# ------------------------------------------------------------------
# Сборка pytest-аргументов
# ------------------------------------------------------------------
PYTEST_ARGS=()

# Allure
if [ -n "$ALLURE_DIR" ]; then
  PYTEST_ARGS+=("--alluredir=$ALLURE_DIR")
fi

# Фильтр
if [ -n "$FILTER" ]; then
  PYTEST_ARGS+=("-k" "$FILTER")
fi

# Verbose
PYTEST_ARGS+=("-v")

# Путь к тестам
PYTEST_ARGS+=("tests/")

# ------------------------------------------------------------------
# Запуск
# ------------------------------------------------------------------
cd "$PROJECT_DIR"

echo "==========================================="
echo " Slider API Tests"
echo "==========================================="
echo " Окружение:  $ENV"
echo " Фильтр:     ${FILTER:-—}"
echo " Allure:     ${ALLURE_DIR:-не создаётся}"
echo " Дата:       $(date '+%Y-%m-%d %H:%M:%S')"
echo "==========================================="
echo ""

# Выбор через -e авторитетен. Иначе унаследованный BASE_URL или значение из
# локального .env может незаметно направить прогон в другое окружение.
unset BASE_URL
export TEST_ENV="$ENV"
PYTHON_BIN="$("$SCRIPT_DIR/resolve_venv_python.sh" "$PROJECT_DIR")"

exec "$PYTHON_BIN" -m pytest "${PYTEST_ARGS[@]}"
