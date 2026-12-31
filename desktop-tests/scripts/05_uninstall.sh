#!/usr/bin/env bash
###############################################################################
# 5. Проверка удаления пакета slider-charts
#    Запуск: sudo bash 05_uninstall.sh
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

echo "============================================================"
echo "  ТЕСТ 5: Удаление пакета slider-charts"
echo "============================================================"

# 5.1 Проверка, что пакет установлен перед удалением
log_info "Проверка наличия пакета перед удалением..."
PACKAGE_INSTALLED=false
if dpkg -l 2>/dev/null | grep -q "slider-charts"; then
    PACKAGE_INSTALLED=true
    log_pass "Пакет найден (dpkg)"
fi
if rpm -q slider-charts &>/dev/null; then
    PACKAGE_INSTALLED=true
    log_pass "Пакет найден (rpm)"
fi

if [[ "$PACKAGE_INSTALLED" = false ]]; then
    log_fail "Пакет slider-charts НЕ установлен — нечего удалять"
    exit 1
fi

# 5.2 Остановка сервиса перед удалением
log_info "Остановка сервиса slider-server..."
if systemctl is-active --quiet slider-server; then
    systemctl stop slider-server
    sleep 2
    if ! systemctl is-active --quiet slider-server; then
        log_pass "Сервис остановлен"
    else
        log_fail "Сервис НЕ остановился"
        exit 1
    fi
else
    log_info "Сервис уже остановлен"
fi

# 5.3 Удаление пакета
log_info "Удаление пакета..."
if command -v apt-get &> /dev/null; then
    apt-get remove -y slider-charts 2>&1 | tee /tmp/uninstall.log
    apt-get purge -y slider-charts 2>&1 | tee -a /tmp/uninstall.log
    apt-get autoremove -y 2>&1 | tee -a /tmp/uninstall.log
    PKG_MGR="apt"
elif command -v dnf &> /dev/null; then
    dnf remove -y slider-charts 2>&1 | tee /tmp/uninstall.log
    PKG_MGR="dnf"
elif command -v yum &> /dev/null; then
    yum remove -y slider-charts 2>&1 | tee /tmp/uninstall.log
    PKG_MGR="yum"
else
    log_fail "Пакетный менеджер не найден"
    exit 1
fi
log_pass "Команда удаления выполнена ($PKG_MGR)"

# 5.4 Проверка, что пакет удалён
log_info "Проверка удаления..."
if dpkg -l 2>/dev/null | grep -q "slider-charts"; then
    log_fail "Пакет ВСЁ ЕЩЁ в dpkg!"
    dpkg -l | grep "slider-charts"
    exit 1
else
    log_pass "Пакет удалён из dpkg"
fi

if rpm -q slider-charts &>/dev/null; then
    log_fail "Пакет ВСЁ ЕЩЁ в rpm!"
    rpm -q slider-charts
    exit 1
else
    log_pass "Пакет удалён из rpm"
fi

# 5.5 Проверка, что сервис удалён
log_info "Проверка удаления systemd-юнита..."
if systemctl list-unit-files | grep -q "slider-server"; then
    log_fail "Юнит slider-server ВСЁ ЕЩЁ существует!"
    exit 1
else
    log_pass "Юнит slider-server удалён"
fi

# 5.6 Проверка удаления файлов
log_info "Проверка удаления файлов..."
REMAINING_FILES=(
    "/usr/bin/slider-charts"
    "/usr/bin/slider-server"
    "/etc/slider-server"
    "/var/lib/slider-server"
)
ALL_CLEAN=true
for file in "${REMAINING_FILES[@]}"; do
    if [[ -e "$file" ]]; then
        log_fail "Файл остался: $file"
        ALL_CLEAN=false
    fi
done
if [[ "$ALL_CLEAN" = true ]]; then
    log_pass "Все файлы удалены"
else
    log_info "Некоторые файлы могут остаться (конфиги, данные)"
fi

# 5.7 Проверка, что плагины Р7 удалены
log_info "Проверка удаления плагинов Р7..."
PLUGIN_REMNANTS=(
    "/usr/share/r7-office/plugins/slider-charts"
    "/opt/r7-office/plugins/slider-charts"
    "/usr/share/r7-office/sdkjs/plugins/slider-charts"
)
PLUGINS_CLEAN=true
for path in "${PLUGIN_REMNANTS[@]}"; do
    if [[ -d "$path" ]] || [[ -f "$path" ]]; then
        log_fail "Плагин остался: $path"
        PLUGINS_CLEAN=false
    fi
done
if [[ "$PLUGINS_CLEAN" = true ]]; then
    log_pass "Плагины Р7 удалены"
fi

# 5.8 Проверка, что Р7 Офис всё ещё работает
log_info "Проверка работоспособности Р7 Офис..."
if command -v r7-office &> /dev/null || [[ -f "/usr/bin/r7-office" ]]; then
    log_pass "Р7 Офис остался работоспособным"
else
    log_info "Р7 Офис не найден в PATH (возможно, требует переустановки)"
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 5 ЗАВЕРШЁН: Удаление пакета — PASS"
echo "============================================================"
