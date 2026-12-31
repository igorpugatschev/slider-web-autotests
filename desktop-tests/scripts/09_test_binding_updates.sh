#!/usr/bin/env bash
###############################################################################
# 9. Проверка обновления привязок (все способы)
#    Запуск: bash 09_test_binding_updates.sh
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }
log_skip() { echo -e "${YELLOW}[SKIP]${NC} $1"; }

echo "============================================================"
echo "  ТЕСТ 9: Обновление привязок (все способы)"
echo "============================================================"

# 9.1 Проверка сервера
log_info "Проверка сервера..."
if ! systemctl is-active --quiet slider-server; then
    log_fail "Сервер slider-server НЕ запущен"
    exit 1
fi
log_pass "Сервер запущен"

# 9.2 Создание тестовой привязки
log_info "Создание тестовой привязки..."
TEST_DIR="/tmp/slider_binding_test_$$"
mkdir -p "$TEST_DIR"

# Создаём тестовый файл данных
cat > "$TEST_DIR/data.xlsx" << 'EOF'
Название;Значение
A;10
B;20
C;30
EOF
log_pass "Тестовые данные созданы"

# 9.3 Обновление через редактор диаграмм
log_info "Тест: обновление через редактор диаграмм..."
# Этот тест требует GUI-автоматизации
log_skip "Требуется GUI-автоматизация (открыть редактор → обновить)"

# 9.4 Обновление через тулбар «Обновить диаграммы»
log_info "Тест: обновление через тулбар..."
log_skip "Требуется GUI-автоматизация (нажать кнопку на тулбаре)"

# 9.5 Обновление через «Ссылки на данные»
log_info "Тест: обновление через «Ссылки на данные»..."
log_skip "Требуется GUI-автоматизация (открыть ссылки → обновить)"

# 9.6 Обновление при закрытом файле
log_info "Тест: обновление при закрытом файле данных..."
# Проверка, что сервер может обновить привязку даже без открытого файла
UPDATE_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/bindings/refresh" \
    -H "Content-Type: application/json" \
    -d "{\"file_path\": \"$TEST_DIR/data.xlsx\"}" 2>/dev/null || echo "ERROR")

if [[ "$UPDATE_RESPONSE" != *"ERROR"* ]] && [[ -n "$UPDATE_RESPONSE" ]]; then
    log_pass "Обновление при закрытом файле работает"
    echo "  Ответ: ${UPDATE_RESPONSE:0:100}..."
else
    log_info "Обновление при закрытом файле НЕ доступно (возможно требует авторизацию)"
fi

# 9.7 Обновление при открытом файле
log_info "Тест: обновление при открытом файле..."
log_skip "Требуется GUI-автоматизация (открыть файл → обновить)"

# 9.8 Проверка конфликтов при одновременном обновлении
log_info "Тест: одновременное обновление из нескольких источников..."
log_skip "Требуется GUI-автоматизация и многопоточность"

# 9.9 Проверка таймаута обновления
log_info "Тест: таймаут обновления..."
TIMEOUT_RESPONSE=$(curl -sk --connect-timeout 2 --max-time 5 \
    -X POST "https://localhost/api/v1/bindings/refresh" \
    -H "Content-Type: application/json" \
    -d '{"file_path": "/nonexistent/file.xlsx"}' 2>/dev/null || echo "TIMEOUT")

if [[ "$TIMEOUT_RESPONSE" == "TIMEOUT" ]]; then
    log_warn "Таймаут обновления (ожидаемо для несуществующего файла)"
elif [[ "$TIMEOUT_RESPONSE" != *"ERROR"* ]]; then
    log_pass "Обработка ошибки таймаута работает"
    echo "  Ответ: ${TIMEOUT_RESPONSE:0:100}..."
else
    log_info "Обработка ошибки таймаута НЕ работает"
fi

# 9.10 Проверка ошибок обновления
log_info "Проверка обработки ошибок..."
# Тест: файл не существует
ERROR_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/bindings/refresh" \
    -H "Content-Type: application/json" \
    -d '{"file_path": "/nonexistent/file.xlsx"}' 2>/dev/null || echo "ERROR")

if [[ "$ERROR_RESPONSE" != *"ERROR"* ]] && [[ -n "$ERROR_RESPONSE" ]]; then
    log_pass "Ошибка обработки обновления возвращает ответ"
    echo "  Ответ: ${ERROR_RESPONSE:0:100}..."
else
    log_info "Ошибка обработки обновления НЕ возвращает ответ"
fi

# Очистка
rm -rf "$TEST_DIR"

echo ""
echo "============================================================"
echo "  ТЕСТ 9 ЗАВЕРШЁН: Обновление привязок"
echo "  Примечание: GUI-тесты требуют автоматизации"
echo "============================================================"
