#!/usr/bin/env bash
###############################################################################
# 2. Проверка установки .rpm пакета (RED ОС, Альт, Fedora, РОСА, МОС)
#    Запуск: sudo bash 02_install_rpm.sh [путь_к_файлу.rpm]
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

RPM_FILE="${1:-}"
if [[ -z "$RPM_FILE" ]]; then
    log_fail "Не указан .rpm файл. Использование: sudo bash 02_install_rpm.sh slider-charts.rpm"
    exit 1
fi

if [[ ! -f "$RPM_FILE" ]]; then
    log_fail "Файл '$RPM_FILE' не найден"
    exit 1
fi

echo "============================================================"
echo "  ТЕСТ 2: Установка .rpm пакета"
echo "============================================================"

# 2.1 Определение пакетного менеджера
if command -v dnf &> /dev/null; then
    PKG_MGR="dnf"
elif command -v yum &> /dev/null; then
    PKG_MGR="yum"
elif command -v zypper &> /dev/null; then
    PKG_MGR="zypper"
else
    log_fail "Пакетный менеджер (dnf/yum/zypper) не найден"
    exit 1
fi
log_info "Пакетный менеджер: $PKG_MGR"

# 2.2 Проверка архитектуры
ARCH=$(uname -m)
log_info "Архитектура: $ARCH"

# 2.3 Установка пакета
log_info "Установка $RPM_FILE..."
if $PKG_MGR install -y "./$RPM_FILE" 2>&1 | tee /tmp/install_rpm.log; then
    log_pass "Пакет успешно установлен"
else
    log_fail "Ошибка установки пакета. См. /tmp/install_rpm.log"
    exit 1
fi

# 2.4 Проверка, что пакет установлен
log_info "Проверка статуса пакета..."
if rpm -q slider-charts &> /dev/null; then
    log_pass "Пакет slider-charts найден в rpm"
    rpm -qi slider-charts
else
    log_fail "Пакет slider-charts НЕ найден в rpm"
    exit 1
fi

# 2.5 Проверка версии
log_info "Версия установленного пакета:"
rpm -q --queryformat "%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n" slider-charts

# 2.6 Проверка файлов пакета
log_info "Список установленных файлов:"
rpm -ql slider-charts | head -30

# 2.7 Проверка systemd-юнита
log_info "Проверка systemd-юнита..."
if systemctl list-unit-files | grep -q "slider-server"; then
    log_pass "Юнит slider-server создан"
else
    log_fail "Юнит slider-server НЕ найден"
    exit 1
fi

# 2.8 Проверка запуска сервиса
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
echo "  ТЕСТ 2 ЗАВЕРШЁН: Установка .rpm пакета — PASS"
echo "============================================================"
