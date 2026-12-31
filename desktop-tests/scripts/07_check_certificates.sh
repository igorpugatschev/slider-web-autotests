#!/usr/bin/env bash
###############################################################################
# 7. Проверка SSL-сертификатов сервера
#    Запуск: bash 07_check_certificates.sh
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
echo "  ТЕСТ 7: Проверка SSL-сертификатов"
echo "============================================================"

# 7.1 Поиск сертификатов
log_info "Поиск SSL-сертификатов..."
CERT_PATHS=(
    "/etc/ssl/certs/slider-server.pem"
    "/etc/ssl/certs/slider-server.crt"
    "/etc/slider-server/cert.pem"
    "/etc/slider-server/ssl/cert.pem"
    "/etc/slider-server/ssl/slider.crt"
    "/var/lib/slider-server/certs/cert.pem"
    "/etc/pki/tls/certs/slider-server.pem"
)

CERT_FOUND=false
CERT_FILE=""
for path in "${CERT_PATHS[@]}"; do
    if [[ -f "$path" ]]; then
        log_pass "Сертификат найден: $path"
        CERT_FOUND=true
        CERT_FILE="$path"
        break
    fi
done

if [[ "$CERT_FOUND" = false ]]; then
    log_warn "Сертификаты в стандартных путях НЕ найдены"
    log_info "Поиск по всей системе..."
    FOUND_CERTS=$(find /etc /var/lib -name "*slider*.pem" -o -name "*slider*.crt" 2>/dev/null | head -5 || true)
    if [[ -n "$FOUND_CERTS" ]]; then
        log_pass "Сертификаты найдены:"
        echo "$FOUND_CERTS"
        CERT_FILE=$(echo "$FOUND_CERTS" | head -1)
    else
        log_fail "Сертификаты НЕ найдены"
    fi
fi

# 7.2 Проверка срока действия сертификата
if [[ -n "$CERT_FILE" ]] && [[ -f "$CERT_FILE" ]]; then
    log_info "Проверка срока действия сертификата: $CERT_FILE"
    
    # Проверка формата
    if openssl x509 -in "$CERT_FILE" -noout &>/dev/null; then
        log_pass "Сертификат валидного формата (PEM)"
        
        # Дата выдачи и окончания
        log_info "Дата выдачи:"
        openssl x509 -in "$CERT_FILE" -noout -startdate 2>/dev/null || true
        
        log_info "Дата окончания:"
        openssl x509 -in "$CERT_FILE" -noout -enddate 2>/dev/null || true
        
        # Проверка просрочки
        if openssl x509 -in "$CERT_FILE" -noout -checkend 0 &>/dev/null; then
            log_pass "Сертификат НЕ просрочен"
        else
            log_fail "Сертификат ПРОСРОЧЕН!"
        fi
        
        # Проверка оставшегося времени (30 дней)
        if openssl x509 -in "$CERT_FILE" -noout -checkend 2592000 &>/dev/null; then
            log_pass "Сертификат действителен ещё >30 дней"
        else
            log_warn "Сертификат истекает в течение 30 дней!"
        fi
        
        # Информация о сертификате
        log_info "Информация о сертификате:"
        openssl x509 -in "$CERT_FILE" -noout -subject -issuer -serial 2>/dev/null || true
        
    else
        # Возможно DER формат
        if openssl x509 -in "$CERT_FILE" -inform DER -noout &>/dev/null; then
            log_pass "Сертификат валидного формата (DER)"
            openssl x509 -in "$CERT_FILE" -inform DER -noout -startdate -enddate 2>/dev/null || true
        else
            log_fail "Сертификат НЕ валидного формата"
        fi
    fi
fi

# 7.3 Проверка ключа
log_info "Поиск приватного ключа..."
KEY_PATHS=(
    "/etc/ssl/private/slider-server.key"
    "/etc/slider-server/ssl/key.pem"
    "/etc/slider-server/ssl/slider.key"
    "/etc/slider-server/private.key"
    "/var/lib/slider-server/certs/key.pem"
    "/etc/pki/tls/private/slider-server.key"
)

KEY_FOUND=false
for path in "${KEY_PATHS[@]}"; do
    if [[ -f "$path" ]]; then
        log_pass "Приватный ключ найден: $path"
        KEY_FOUND=true
        
        # Проверка прав доступа
        PERMS=$(stat -c %a "$path" 2>/dev/null || stat -f %A "$path" 2>/dev/null || echo "unknown")
        if [[ "$PERMS" == "600" ]] || [[ "$PERMS" == "400" ]]; then
            log_pass "Права доступа корректные: $PERMS"
        else
            log_warn "Права доступа могут быть некорректными: $PERMS (рекомендуется 600 или 400)"
        fi
        break
    fi
done

if [[ "$KEY_FOUND" = false ]]; then
    log_warn "Приватный ключ НЕ найден"
fi

# 7.4 Проверка через сервер (удалённо)
log_info "Проверка SSL через сервер..."
if systemctl is-active --quiet slider-server; then
    # Получение сертификата с сервера
    SERVER_CERT=$(echo | openssl s_client -connect localhost:443 -servername localhost 2>/dev/null | openssl x509 -noout -subject -dates 2>/dev/null || echo "ERROR")
    
    if [[ "$SERVER_CERT" != *"ERROR"* ]] && [[ -n "$SERVER_CERT" ]]; then
        log_pass "Сервер отдаёт SSL-сертификат:"
        echo "$SERVER_CERT"
    else
        log_warn "Не удалось получить сертификат с сервера (возможно другой порт)"
        
        # Проверка других портов
        for port in 8080 8443 9090; do
            PORT_CERT=$(echo | openssl s_client -connect localhost:$port 2>/dev/null | openssl x509 -noout -subject -dates 2>/dev/null || echo "ERROR")
            if [[ "$PORT_CERT" != *"ERROR"* ]] && [[ -n "$PORT_CERT" ]]; then
                log_pass "Сертификат найден на порту $port:"
                echo "$PORT_CERT"
                break
            fi
        done
    fi
else
    log_warn "Сервер не запущен — проверка SSL через сервер невозможна"
fi

# 7.5 Проверка доверенных CA
log_info "Проверка доверенных CA..."
if [[ -d "/etc/ssl/certs" ]]; then
    CA_COUNT=$(ls /etc/ssl/certs/*.pem 2>/dev/null | wc -l || echo "0")
    log_info "Доверенных CA в системе: $CA_COUNT"
fi

# 7.6 Проверка соответствия сертификата и ключа
if [[ -n "$CERT_FILE" ]] && [[ -f "$CERT_FILE" ]] && [[ "$KEY_FOUND" = true ]]; then
    log_info "Проверка соответствия сертификата и ключа..."
    CERT_MD5=$(openssl x509 -noout -modulus -in "$CERT_FILE" 2>/dev/null | openssl md5 || echo "error")
    KEY_MD5=$(openssl rsa -noout -modulus -in "$KEY_FILE" 2>/dev/null | openssl md5 || echo "error")
    
    if [[ "$CERT_MD5" == "$KEY_MD5" ]] && [[ "$CERT_MD5" != "error" ]]; then
        log_pass "Сертификат и ключ соответствуют друг другу"
    else
        log_fail "Сертификат и ключ НЕ соответствуют!"
    fi
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 7 ЗАВЕРШЁН: Проверка SSL-сертификатов"
echo "============================================================"
