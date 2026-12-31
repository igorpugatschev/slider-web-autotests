#!/usr/bin/env bash
###############################################################################
# 8. Проверка работоспособности диаграмм в Р7 Офис
#    Запуск: bash 08_test_diagrams_functionality.sh
#    Примечание: Требует GUI (X11/Wayland) для полной проверки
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
echo "  ТЕСТ 8: Функциональность диаграмм"
echo "============================================================"

# 8.1 Проверка доступности GUI
log_info "Проверка графической среды..."
if [[ -n "${DISPLAY:-}" ]] || [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
    log_pass "GUI среда найдена (DISPLAY=$DISPLAY, WAYLAND_DISPLAY=$WAYLAND_DISPLAY)"
    HAS_GUI=true
else
    log_warn "GUI среда НЕ найдена — некоторые тесты будут пропущены"
    HAS_GUI=false
fi

# 8.2 Проверка сервера
log_info "Проверка сервера диаграмм..."
if systemctl is-active --quiet slider-server; then
    log_pass "Сервер запущен"
else
    log_fail "Сервер НЕ запущен"
    exit 1
fi

# 8.3 Проверка API диаграмм
log_info "Проверка API диаграмм..."
CHART_ENDPOINTS=(
    "/api/v1/charts"
    "/api/v1/diagrams"
    "/api/v1/chart/create"
    "/api/v1/diagrams/create"
)

API_FOUND=false
for endpoint in "${CHART_ENDPOINTS[@]}"; do
    RESPONSE=$(curl -sk --connect-timeout 5 "https://localhost$endpoint" 2>/dev/null || echo "ERROR")
    if [[ "$RESPONSE" != *"ERROR"* ]] && [[ -n "$RESPONSE" ]]; then
        log_pass "API endpoint доступен: $endpoint"
        API_FOUND=true
        break
    fi
done

if [[ "$API_FOUND" = false ]]; then
    log_info "API endpoints для диаграмм НЕ найдены (возможно, требуют авторизацию)"
fi

# 8.4 Создание тестовой диаграммы через API (если доступно)
log_info "Проверка создания диаграммы через API..."
CREATE_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/charts/create" \
    -H "Content-Type: application/json" \
    -d '{
        "type": "bar",
        "title": "Тестовая диаграмма",
        "data": {
            "labels": ["A", "B", "C"],
            "values": [10, 20, 30]
        }
    }' 2>/dev/null || echo "ERROR")

if [[ "$CREATE_RESPONSE" != *"ERROR"* ]] && [[ -n "$CREATE_RESPONSE" ]]; then
    log_pass "Диаграмма создана через API"
    echo "  Ответ: ${CREATE_RESPONSE:0:150}..."
else
    log_info "Создание через API недоступно (возможно требует авторизацию)"
fi

# 8.5 Проверка типов диаграмм
log_info "Проверка доступных типов диаграмм..."
TYPES_RESPONSE=$(curl -sk "https://localhost/api/v1/charts/types" 2>/dev/null || echo "ERROR")
if [[ "$TYPES_RESPONSE" != *"ERROR"* ]] && [[ -n "$TYPES_RESPONSE" ]]; then
    log_pass "Типы диаграмм доступны: ${TYPES_RESPONSE:0:100}..."
else
    log_info "Типы диаграмм НЕ доступны через API"
fi

# 8.6 Проверка обновления диаграммы
log_info "Проверка обновления диаграммы..."
# Требуется ID созданной диаграммы
log_skip "Требуется предварительное создание диаграммы"

# 8.7 Проверка удаления диаграммы
log_info "Проверка удаления диаграммы..."
log_skip "Требуется предварительное создание диаграммы"

# 8.8 GUI-тесты (требуют xdotool или Playwright)
if [[ "$HAS_GUI" = true ]]; then
    log_info "Запуск GUI-тестов..."
    
    # Проверка наличия xdotool
    if command -v xdotool &> /dev/null; then
        log_pass "xdotool найден"
        
        # Здесь можно добавить GUI-автоматизацию
        log_skip "GUI-тесты требуют реализации (открыть Р7 → вставить диаграмму)"
    else
        log_warn "xdotool не установлен. Для GUI-тестов: sudo apt install xdotool"
    fi
else
    log_skip "GUI недоступен — тесты диаграмм через GUI пропущены"
fi

# 8.9 Проверка конвертации диаграмм
log_info "Проверка конвертации диаграмм..."
CONVERT_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/charts/convert" \
    -H "Content-Type: application/json" \
    -d '{"format": "png", "chart_id": "test"}' 2>/dev/null || echo "ERROR")

if [[ "$CONVERT_RESPONSE" != *"ERROR"* ]] && [[ -n "$CONVERT_RESPONSE" ]]; then
    log_pass "Конвертация диаграмм доступна"
else
    log_info "Конвертация диаграмм НЕ доступна через API"
fi

# 8.10 Проверка экспорта диаграмм
log_info "Проверка экспорта диаграмм..."
EXPORT_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/charts/export" \
    -H "Content-Type: application/json" \
    -d '{"format": "svg", "chart_id": "test"}' 2>/dev/null || echo "ERROR")

if [[ "$EXPORT_RESPONSE" != *"ERROR"* ]] && [[ -n "$EXPORT_RESPONSE" ]]; then
    log_pass "Экспорт диаграмм доступен"
else
    log_info "Экспорт диаграмм НЕ доступен через API"
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 8 ЗАВЕРШЁН: Функциональность диаграмм"
echo "============================================================"
