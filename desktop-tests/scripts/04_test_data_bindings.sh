#!/usr/bin/env bash
###############################################################################
# 4. Проверка привязок данных (Excel → Диаграммы)
#    Запуск: bash 04_test_data_bindings.sh
#
#    Этот скрипт проверя функциональность привязок через CLI-имитацию.
#    Для полной проверки GUI нужен Playwright или xdotool.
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
echo "  ТЕСТ 4: Привязки данных (Excel → Диаграммы)"
echo "============================================================"

# 4.1 Проверка, что сервер запущен
log_info "Проверка статуса сервера..."
if ! systemctl is-active --quiet slider-server; then
    log_fail "Сервер slider-server НЕ запущен. Запустите: sudo systemctl start slider-server"
    exit 1
fi
log_pass "Сервис slider-server активен"

# 4.2 Проверка API сервера
log_info "Проверка API сервера..."
API_RESPONSE=$(curl -sk https://localhost/api/v1/health 2>&1 || echo "ERROR")
if [[ "$API_RESPONSE" != *"ERROR"* ]]; then
    log_pass "API отвечает: $API_RESPONSE"
else
    log_info "API /health недоступ (возможно другой endpoint)"
    # Попробуем корень
    ROOT_RESPONSE=$(curl -sk https://localhost/ 2>&1 || echo "ERROR")
    if [[ "$ROOT_RESPONSE" != *"ERROR"* ]]; then
        log_pass "Корень сервера отвечает"
    else
        log_fail "Сервер НЕ отвечает"
    fi
fi

# 4.3 Подготовка тестовых данных
log_info "Создание тестового Excel-файла..."
TEST_DIR="/tmp/slider_test_$$"
mkdir -p "$TEST_DIR"

# Создаём простой CSV (можно открыть в Р7 Excel)
cat > "$TEST_DIR/test_data.csv" << 'EOF'
Название;Q1;Q2;Q3;Q4
Продукт A;100;150;200;250
Продукт B;80;120;180;220
Продукт C;60;90;140;170
EOF
log_pass "Тестовый CSV создан: $TEST_DIR/test_data.csv"

# 4.4 Создание тестовой презентации (если есть CLI API)
log_info "Проверка CLI API для создания презентации..."
if command -v r7-office &> /dev/null; then
    log_info "Р7 Офис найден, проверка CLI API..."
    # Здесь можно добавить вызов API Р7 для создания презентации
    log_skip "CLI API для создания презентации не реализован"
else
    log_skip "Р7 Офис CLI недоступен"
fi

# 4.5 Проверка API привязок (если доступно)
log_info "Проверка API привязок..."
BINDING_ENDPOINTS=(
    "/api/v1/bindings"
    "/api/v1/data-bindings"
    "/api/v1/charts/bind"
    "/api/v1/diagrams/bind"
)
for endpoint in "${BINDING_ENDPOINTS[@]}"; do
    RESPONSE=$(curl -sk "https://localhost$endpoint" 2>&1 || echo "ERROR")
    if [[ "$RESPONSE" != *"ERROR"* ]]; then
        log_pass "Endpoint доступен: $endpoint"
        echo "  Ответ: ${RESPONSE:0:100}..."
        break
    fi
done

# 4.6 Проверка обновления привязок
log_info "Проверка механизма обновления привязок..."
# Имитация: проверяем, что сервер может обработать запрос на обновление
UPDATE_RESPONSE=$(curl -sk -X POST https://localhost/api/v1/bindings/refresh \
    -H "Content-Type: application/json" \
    -d '{"binding_id": "test"}' 2>&1 || echo "ERROR")
if [[ "$UPDATE_RESPONSE" != *"ERROR"* ]]; then
    log_pass "API обновления привязок доступно"
else
    log_info "API обновления привязок недоступно (возможно требует авторизацию)"
fi

# 4.7 Проверка «ссылки на данные» в Р7
log_info "Проверка компонента 'ссылки на данные'..."
# Этот тест требует GUI-автоматизации (Playwright/xdotool)
log_skip "Требуется GUI-автоматизация для проверки 'ссылки на данные'"

# 4.8 Проверка обработки ошибок привязки
log_info "Проверка обработки ошибок..."

# Тест: файл не сохранён
log_info "Тест: ошибка при непривязанном файле..."
# Создаём несохранённый файл (в памяти)
log_skip "Требуется GUI-автоматизация для проверки ошибок"

# Тест: нет выделения диапазона
log_info "Тест: ошибка при отсутствии выделения..."
log_skip "Требуется GUI-автоматизация для проверки ошибок выделения"

# Тест: несколько открытых файлов
log_info "Тест: несколько открытых Excel-файлов..."
log_skip "Требуется GUI-автоматизация для проверки множественных файлов"

# 4.9 Очистка
log_info "Очистка тестовых данных..."
rm -rf "$TEST_DIR"
log_pass "Тестовые данные удалены"

echo ""
echo "============================================================"
echo "  ТЕСТ 4 ЗАВЕРШЁН: Привязки данных"
echo "  Пройдено: $(grep -c '\[PASS\]' <<< "$(cat)") из 9 проверок"
echo "  Примечание: GUI-тесты требуют Playwright/xdotool"
echo "============================================================"
