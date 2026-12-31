#!/usr/bin/env bash
###############################################################################
# 1. Проверка установки .deb пакета (Debian, Ubuntu, Astra Linux, Mint)
#    Запуск: sudo bash 01_install_deb.sh [путь_к_файлу.deb]
###############################################################################
set -euo pipefail

# Цвета для вывода
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

DEB_FILE="${1:-}"
if [[ -z "$DEB_FILE" ]]; then
    log_fail "Не указан .deb файл. Использование: sudo bash 01_install_deb.sh slider-charts.deb"
    exit 1
fi

if [[ ! -f "$DEB_FILE" ]]; then
    log_fail "Файл '$DEB_FILE' не найден"
    exit 1
fi

echo "============================================================"
echo "  ТЕСТ 1: Установка .deb пакета"
echo "============================================================"

# 1.1 Проверка архитектуры
log_info "Проверка архитектуры..."
ARCH=$(dpkg --print-architecture)
log_info "Архитектура: $ARCH"

# 1.2 Проверка зависимостей перед установкой
log_info "Проверка зависимостей..."
apt-get update -qq
MISSING_DEPS=$(dpkg-deb -I "$DEB_FILE" | grep -A 100 "Depends:" | head -1 | sed 's/Depends: //' | tr ',' '\n' || true)
if [[ -n "$MISSING_DEPS" ]]; then
    log_info "Зависимости пакета: $MISSING_DEPS"
fi

# 1.3 Установка пакета
log_info "Установка $DEB_FILE..."
if apt-get install -y "./$DEB_FILE" 2>&1 | tee /tmp/install_deb.log; then
    log_pass "Пакет успешно установлен"
else
    log_fail "Ошибка установки пакета. См. /tmp/install_deb.log"
    exit 1
fi

# 1.4 Проверка, что пакет установлен
log_info "Проверка статуса пакета..."
if dpkg -l | grep -q "slider-charts"; then
    log_pass "Пакет slider-charts найден в dpkg"
    dpkg -l | grep "slider-charts"
else
    log_fail "Пакет slider-charts НЕ найден в dpkg"
    exit 1
fi

# 1.5 Проверка версии
log_info "Версия установленного пакета:"
dpkg -s slider-charts | grep -E "^(Package|Version|Status|Architecture):" || true

# 1.6 Проверка файлов пакета
log_info "Проверка установленных файлов..."
dpkg -L slider-charts | head -20

# 1.7 Проверка, что сервис создан
log_info "Проверка systemd-юнита..."
if systemctl list-unit-files | grep -q "slider-server"; then
    log_pass "Юнит slider-server создан"
else
    log_fail "Юнит slider-server НЕ найден"
    exit 1
fi

# 1.8 Проверка запуска сервиса
log_info "Запуск сервиса slider-server..."
if systemctl start slider-server 2>&1; then
    sleep 3
    if systemctl is-active --quiet slider-server; then
        log_pass "Сервис slider-server запущен"
    else
        log_fail "Сервис slider-server НЕ активен после запуска"
        journalctl -u slider-server -n 20 --no-pager
        exit 1
    fi
else
    log_fail "Ошибка запуска сервиса slider-server"
    journalctl -u slider-server -n 20 --no-pager
    exit 1
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 1 ЗАВЕРШЁН: Установка .deb пакета — PASS"
echo "============================================================"
