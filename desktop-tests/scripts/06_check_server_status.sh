#!/usr/bin/env bash
###############################################################################
# 6. Проверка статуса сервера slider-server
#    Запуск: bash 06_check_server_status.sh
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }

echo "============================================================"
echo "  ТЕСТ 6: Проверка статуса сервера slider-server"
echo "============================================================"

# 6.1 Проверка наличия systemd-юнита
log_info "Проверка systemd-юнита..."
if systemctl list-unit-files | grep -q "slider-server"; then
    log_pass "Юнит slider-server найден"
else
    log_fail "Юнит slider-server НЕ найден"
    exit 1
fi

# 6.2 Текущий статус сервиса
log_info "Текущий статус сервиса:"
systemctl status slider-server --no-pager | head -15

if systemctl is-active --quiet slider-server; then
    log_pass "Сервис АКТИВЕН"
else
    log_fail "Сервис НЕ АКТИВЕН"
    log_info "Попытка запуска..."
    if sudo systemctl start slider-server 2>&1; then
        sleep 3
        if systemctl is-active --quiet slider-server; then
            log_pass "Сервис успешно запущен"
        else
            log_fail "Сервис НЕ запустился"
        fi
    else
        log_fail "Ошибка запуска сервиса"
    fi
fi

# 6.3 Информация о сервисе
log_info "Информация о юните:"
systemctl show slider-server --property=Description,ExecStart,WorkingDirectory,User,Group --no-pager

# 6.4 Проверка процесса
log_info "Проверка процесса..."
if pgrep -f "slider-server\|slider_server" &>/dev/null; then
    log_pass "Процесс запущен:"
    ps aux | grep -E "slider-server|slider_server" | grep -v grep || true
else
    log_fail "Процесс НЕ найден"
fi

# 6.5 Проверка портов
log_info "Проверка сетевых портов..."
if command -v ss &> /dev/null; then
    LISTENING=$(ss -tlnp | grep -i "slider" || true)
    if [[ -n "$LISTENING" ]]; then
        log_pass "Порты прослушиваются:"
        echo "$LISTENING"
    else
        log_fail "Порты НЕ прослушиваются"
    fi
elif command -v netstat &> /dev/null; then
    LISTENING=$(netstat -tlnp 2>/dev/null | grep -i "slider" || true)
    if [[ -n "$LISTENING" ]]; then
        log_pass "Порты прослушиваются:"
        echo "$LISTENING"
    else
        log_fail "Порты НЕ прослушиваются"
    fi
else
    log_warn "Ни ss, ни netstat не доступны"
fi

# 6.6 Проверка API эндпоинтов
log_info "Проверка API эндпоинтов..."
ENDPOINTS=(
    "/api/v1/health"
    "/api/v1/status"
    "/health"
    "/status"
    "/"
)

API_WORKING=false
for endpoint in "${ENDPOINTS[@]}"; do
    RESPONSE=$(curl -sk --connect-timeout 5 "https://localhost$endpoint" 2>&1 || echo "ERROR")
    if [[ "$RESPONSE" != *"ERROR"* ]] && [[ -n "$RESPONSE" ]]; then
        log_pass "Endpoint доступен: $endpoint"
        echo "  HTTP код: $(curl -sk -o /dev/null -w '%{http_code}' --connect-timeout 5 "https://localhost$endpoint" 2>/dev/null || echo 'N/A')"
        echo "  Ответ: ${RESPONSE:0:100}..."
        API_WORKING=true
        break
    fi
done

if [[ "$API_WORKING" = false ]]; then
    log_fail "Ни один API endpoint НЕ ответил"
fi

# 6.7 Проверка потребления ресурсов
log_info "Потребление ресурсов:"
if pgrep -f "slider-server" &>/dev/null; then
    PID=$(pgrep -f "slider-server" | head -1)
    log_info "PID: $PID"
    
    # CPU и память
    ps -p "$PID" -o %cpu,%mem,vsz,rss,etime,lstart 2>/dev/null || true
    
    # Открытые файлы
    if command -v lsof &> /dev/null; then
        log_info "Открытые файлы (первые 10):"
        lsof -p "$PID" 2>/dev/null | head -10 || true
    fi
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 6 ЗАВЕРШЁН: Проверка статуса сервера"
echo "============================================================"
