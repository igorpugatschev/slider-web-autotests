#!/usr/bin/env bash
###############################################################################
# Быстрая проверка: установка + сервер + базовая интеграция
#    Запуск: sudo bash quick_check.sh [путь_к_пакету]
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; EXIT_CODE=1; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

EXIT_CODE=0
PACKAGE="${1:-}"

echo "╔═══════════════════════════════════════════════════════╗"
echo "║   БЫСТРАЯ ПРОВЕРКА SLIDER DIAGRAMS                    ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""

# 1. Установка
if [[ -n "$PACKAGE" ]]; then
    log_info "Установка пакета: $PACKAGE"
    if [[ "$PACKAGE" == *.deb ]]; then
        if apt-get install -y "./$PACKAGE" 2>&1 | tail -5; then
            log_pass "Пакет установлен"
        else
            log_fail "Ошибка установки"
        fi
    elif [[ "$PACKAGE" == *.rpm ]]; then
        if dnf install -y "./$PACKAGE" 2>&1 | tail -5 || yum install -y "./$PACKAGE" 2>&1 | tail -5; then
            log_pass "Пакет установлен"
        else
            log_fail "Ошибка установки"
        fi
    fi
else
    log_info "Пакет не указан — проверка без установки"
fi

# 2. Проверка пакета
if dpkg -l 2>/dev/null | grep -q "slider-charts" || rpm -q slider-charts &>/dev/null; then
    log_pass "Пакет slider-charts установлен"
else
    log_fail "Пакет slider-charts НЕ найден"
fi

# 3. Проверка сервера
log_info "Статус сервера..."
if systemctl is-active --quiet slider-server; then
    log_pass "Сервер запущен"
else
    log_info "Запуск сервера..."
    if systemctl start slider-server 2>&1; then
        sleep 3
        if systemctl is-active --quiet slider-server; then
            log_pass "Сервер запущен"
        else
            log_fail "Сервер НЕ запустился"
        fi
    else
        log_fail "Ошибка запуска"
    fi
fi

# 4. Проверка API
log_info "Проверка API..."
if curl -sk --connect-timeout 5 "https://localhost/api/v1/health" &>/dev/null; then
    log_pass "API отвечает"
else
    log_fail "API НЕ отвечает"
fi

# 5. Проверка Р7
log_info "Проверка Р7 Офис..."
if command -v r7-office &>/dev/null || [[ -f "/usr/bin/r7-office" ]]; then
    log_pass "Р7 Офис найден"
else
    log_info "Р7 Офис НЕ найден (возможно не установлен)"
fi

echo ""
if [[ $EXIT_CODE -eq 0 ]]; then
    echo -e "${GREEN}✓ БЫСТРАЯ ПРОВЕРКА ПРОЙДЕНА${NC}"
else
    echo -e "${RED}✗ БЫСТРАЯ ПРОВЕРКА НЕ ПРОЙДЕНА${NC}"
fi

exit $EXIT_CODE
