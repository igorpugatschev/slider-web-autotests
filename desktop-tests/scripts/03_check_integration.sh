#!/usr/bin/env bash
###############################################################################
# 3. Проверка интеграции Slider Diagrams с Р7 Офис
#    Запуск: bash 03_check_integration.sh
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
echo "  ТЕСТ 3: Интеграция с Р7 Офис"
echo "============================================================"

# 3.1 Проверка наличия Р7 Офис
log_info "Проверка установки Р7 Офис..."
if command -v r7-office &> /dev/null || command -v r7 &> /dev/null; then
    log_pass "Р7 Офис найден"
else
    # Проверка альтернативных путей
    R7_PATHS=(
        "/usr/bin/r7-office"
        "/usr/bin/r7"
        "/opt/r7-office/r7-office"
        "/opt/r7-desktop/r7"
        "/usr/share/r7-office"
    )
    FOUND_R7=false
    for path in "${R7_PATHS[@]}"; do
        if [[ -e "$path" ]]; then
            log_pass "Р7 Офис найден: $path"
            FOUND_R7=true
            break
        fi
    done
    if [[ "$FOUND_R7" = false ]]; then
        log_fail "Р7 Офис НЕ найден. Установите Р7 Офис перед тестированием."
        exit 1
    fi
fi

# 3.2 Проверка, что slider-charts установлен
log_info "Проверка пакета slider-charts..."
if dpkg -l 2>/dev/null | grep -q "slider-charts" || rpm -q slider-charts &>/dev/null; then
    log_pass "Пакет slider-charts установлен"
else
    log_fail "Пакет slider-charts НЕ установлен"
    exit 1
fi

# 3.3 Проверка наличия бинарников диаграмм
log_info "Проверка бинарных файлов диаграмм..."
DIAGRAM_BINS=("slider-charts" "slider-diagrams" "slider-server")
FOUND_BIN=false
for bin in "${DIAGRAM_BINS[@]}"; do
    if command -v "$bin" &> /dev/null; then
        log_pass "Бинарник найден: $bin → $(which $bin)"
        FOUND_BIN=true
    fi
done
if [[ "$FOUND_BIN" = false ]]; then
    log_fail "Бинарные файлы диаграмм НЕ найдены"
fi

# 3.4 Проверка наличия плагинов/расширений Р7
log_info "Проверка плагинов Р7 Офис..."
PLUGIN_PATHS=(
    "/usr/share/r7-office/plugins/slider-charts"
    "/opt/r7-office/plugins/slider-charts"
    "/usr/lib/r7-office/plugins/slider-charts"
    "/usr/share/r7-office/sdkjs/plugins/slider-charts"
)
PLUGIN_FOUND=false
for path in "${PLUGIN_PATHS[@]}"; do
    if [[ -d "$path" ]] || [[ -f "$path" ]]; then
        log_pass "Плагин найден: $path"
        PLUGIN_FOUND=true
    fi
done
if [[ "$PLUGIN_FOUND" = false ]]; then
    log_info "Плагины в стандартных путях НЕ найдены (возможен альтернативный путь установки)"
fi

# 3.5 Проверка конфигов Р7
log_info "Проверка конфигурационных файлов..."
CONFIG_PATHS=(
    "/etc/r7-office"
    "/etc/slider-charts"
    "/etc/slider-server"
)
for path in "${CONFIG_PATHS[@]}"; do
    if [[ -d "$path" ]] || [[ -f "$path" ]]; then
        log_pass "Конфиг найден: $path"
        ls -la "$path" 2>/dev/null || true
    fi
done

# 3.6 Проверка, что старая версия диаграмм удалена
log_info "Проверка отсутствия старой версии диаграмм..."
OLD_PACKAGES=("diagrams" "slider-diagrams-old" "r7-diagrams")
for pkg in "${OLD_PACKAGES[@]}"; do
    if dpkg -l 2>/dev/null | grep -q "$pkg" || rpm -q "$pkg" &>/dev/null; then
        log_fail "Старая версия пакета '$pkg' НЕ удалена"
    else
        log_pass "Старая версия '$pkg' не найдена (OK)"
    fi
done

# 3.7 Проверка сервиса
log_info "Проверка статуса сервиса slider-server..."
if systemctl is-active --quiet slider-server; then
    log_pass "Сервис slider-server активен"
    systemctl status slider-server --no-pager | head -10
else
    log_fail "Сервис slider-server НЕ активен"
    systemctl status slider-server --no-pager | head -20
    exit 1
fi

# 3.8 Проверка порта сервера
log_info "Проверка порта сервера..."
if ss -tlnp | grep -q "slider-server\|slider" 2>/dev/null || netstat -tlnp 2>/dev/null | grep -q "slider"; then
    log_pass "Порт сервера прослушивается"
    ss -tlnp | grep -i "slider" 2>/dev/null || netstat -tlnp | grep -i "slider" 2>/dev/null || true
else
    log_info "Порт сервера не найден через ss/netstat (проверка через curl...)"
    if curl -sk https://localhost:8080 &>/dev/null || curl -sk https://localhost:443 &>/dev/null; then
        log_pass "Сервер отвечает на порту"
    else
        log_fail "Сервер НЕ отвечает на стандартных портах"
    fi
fi

# 3.9 Проверка сертификатов
log_info "Проверка SSL-сертификатов..."
CERT_PATHS=(
    "/etc/ssl/certs/slider-server.pem"
    "/etc/slider-server/cert.pem"
    "/etc/slider-server/ssl"
    "/var/lib/slider-server/certs"
)
CERT_FOUND=false
for path in "${CERT_PATHS[@]}"; do
    if [[ -f "$path" ]] || [[ -d "$path" ]]; then
        log_pass "Сертификат найден: $path"
        CERT_FOUND=true
    fi
done
if [[ "$CERT_FOUND" = false ]]; then
    log_info "SSL-сертификаты в стандартных путях НЕ найдены"
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 3 ЗАВЕРШЁН: Интеграция с Р7 Офис"
echo "============================================================"
