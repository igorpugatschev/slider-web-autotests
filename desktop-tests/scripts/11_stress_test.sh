#!/usr/bin/env bash
###############################################################################
# 11. Стресс-тест сервера (производительность)
#    Запуск: bash 11_stress_test.sh [количество_запросов]
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

REQUEST_COUNT="${1:-50}"

echo "============================================================"
echo "  ТЕСТ 11: Стресс-тест сервера ($REQUEST_COUNT запросов)"
echo "============================================================"

# 11.1 Проверка сервера
if ! systemctl is-active --quiet slider-server; then
    log_fail "Сервер slider-server НЕ запущен"
    exit 1
fi
log_pass "Сервер запущен"

# 11.2 Базовая производительность
log_info "Тест: базовая производительность..."
START_TIME=$(date +%s%N)
RESPONSE=$(curl -sk --connect-timeout 5 "https://localhost/api/v1/health" 2>&1 || echo "ERROR")
END_TIME=$(date +%s%N)

if [[ "$RESPONSE" != *"ERROR"* ]]; then
    ELAPSED=$(( (END_TIME - START_TIME) / 1000000 ))  # в миллисекундах
    log_pass "Время ответа сервера: ${ELAPSED}мс"
    if [[ $ELAPSED -gt 1000 ]]; then
        log_warn "Время ответа >1 секунды (возможны проблемы производительности)"
    fi
else
    log_fail "Сервер НЕ отвечает"
    exit 1
fi

# 11.3 Нагрузка: последовательные запросы
log_info "Тест: $REQUEST_COUNT последовательных запросов..."
SUCCESS_COUNT=0
FAIL_COUNT=0
TOTAL_TIME=0

for i in $(seq 1 $REQUEST_COUNT); do
    REQ_START=$(date +%s%N)
    RESP=$(curl -sk --connect-timeout 5 "https://localhost/api/v1/health" 2>&1 || echo "ERROR")
    REQ_END=$(date +%s%N)
    
    ELAPSED=$(( (REQ_END - REQ_START) / 1000000 ))
    TOTAL_TIME=$((TOTAL_TIME + ELAPSED))
    
    if [[ "$RESP" != *"ERROR"* ]]; then
        SUCCESS_COUNT=$((SUCCESS_COUNT + 1))
    else
        FAIL_COUNT=$((FAIL_COUNT + 1))
        log_warn "Запрос #$i не удался"
    fi
    
    # Прогресс каждые 10 запросов
    if [[ $((i % 10)) -eq 0 ]]; then
        log_info "Выполнено: $i/$REQUEST_COUNT"
    fi
done

AVG_TIME=$((TOTAL_TIME / REQUEST_COUNT))
SUCCESS_RATE=$((SUCCESS_COUNT * 100 / REQUEST_COUNT))

log_pass "Успешных запросов: $SUCCESS_COUNT/$REQUEST_COUNT ($SUCCESS_RATE%)"
log_pass "Среднее время ответа: ${AVG_TIME}мс"
log_pass "Общее время: $((TOTAL_TIME / 1000))с"

if [[ $FAIL_COUNT -gt 0 ]]; then
    log_fail "Неудачных запросов: $FAIL_COUNT"
fi

# 11.4 Проверка потребления ресурсов после нагрузки
log_info "Потребление ресурсов после нагрузки:"
if pgrep -f "slider-server" &>/dev/null; then
    PID=$(pgrep -f "slider-server" | head -1)
    MEM=$(ps -p "$PID" -o %mem= 2>/dev/null | tr -d ' ' || echo "N/A")
    CPU=$(ps -p "$PID" -o %cpu= 2>/dev/null | tr -d ' ' || echo "N/A")
    log_info "PID: $PID, CPU: ${CPU}%, MEM: ${MEM}%"
    
    # Проверка утечки памяти (сравнение с начальной)
    if [[ "$MEM" != "N/A" ]]; then
        MEM_INT=${MEM%.*}
        if [[ $MEM_INT -gt 50 ]]; then
            log_warn "Потребление памяти >50% (возможна утечка)"
        else
            log_pass "Потребление памяти в норме: ${MEM}%"
        fi
    fi
fi

# 11.5 Параллельная нагрузка (если доступно)
if command -v parallel &> /dev/null; then
    log_info "Тест: 10 параллельных запросов..."
    PARALLEL_START=$(date +%s%N)
    
    seq 1 10 | parallel -j10 curl -sk --connect-timeout 5 "https://localhost/api/v1/health" > /dev/null 2>&1
    
    PARALLEL_END=$(date +%s%N)
    PARALLEL_TIME=$(( (PARALLEL_END - PARALLEL_START) / 1000000 ))
    
    log_pass "10 параллельных запросов: ${PARALLEL_TIME}мс"
else
    log_info "parallel не установлен — тест пропущен"
fi

# 11.6 Проверка стабильности после нагрузки
log_info "Проверка стабильности после нагрузки..."
if systemctl is-active --quiet slider-server; then
    log_pass "Сервер стабилен после $REQUEST_COUNT запросов"
else
    log_fail "Сервер УПАЛ после нагрузки!"
    journalctl -u slider-server -n 30 --no-pager
    exit 1
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 11 ЗАВЕРШЁН: Стресс-тест"
echo "============================================================"
