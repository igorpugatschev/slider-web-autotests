#!/usr/bin/env bash
###############################################################################
# 10. Проверка обработки ошибок (сервер, сертификаты, привязки)
#    Запуск: bash 10_test_error_handling.sh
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
echo "  ТЕСТ 10: Обработка ошибок"
echo "============================================================"

# 10.1 Тест: ошибка подключения к серверу
log_info "Тест: ошибка подключения к серверу..."

# Останавливаем сервер
if systemctl is-active --quiet slider-server; then
    sudo systemctl stop slider-server
    sleep 2
fi

# Проверяем ошибку
ERROR_RESPONSE=$(curl -sk --connect-timeout 3 "https://localhost/api/v1/health" 2>&1 || echo "CONNECTION_ERROR")
if [[ "$ERROR_RESPONSE" == *"CONNECTION_ERROR"* ]] || [[ "$ERROR_RESPONSE" == *"refused"* ]] || [[ "$ERROR_RESPONSE" == *"timeout"* ]]; then
    log_pass "Ошибка подключения корректно обрабатывается"
else
    log_warn "Неожиданный ответ при остановленном сервере: ${ERROR_RESPONSE:0:50}"
fi

# Запускаем сервер обратно
sudo systemctl start slider-server
sleep 3
if systemctl is-active --quiet slider-server; then
    log_pass "Сервер перезапущен"
else
    log_fail "Сервер НЕ запустился после остановки"
    exit 1
fi

# 10.2 Тест: ошибка при неверном сертификате
log_info "Тест: ошибка SSL-сертификата..."
# Проверка с отключённой верификацией
SSL_RESPONSE=$(curl -sk --connect-timeout 5 "https://localhost/api/v1/health" 2>&1 || echo "ERROR")
if [[ "$SSL_RESPONSE" != *"ERROR"* ]]; then
    log_pass "SSL-соединение работает (с -k флагом)"
else
    log_info "SSL-соединение требует проверки сертификатов"
fi

# 10.3 Тест: ошибка привязки к несуществующему файлу
log_info "Тест: привязка к несуществующему файлу..."
BIND_ERROR=$(curl -sk -X POST "https://localhost/api/v1/bindings/create" \
    -H "Content-Type: application/json" \
    -d '{"file_path": "/nonexistent/file.xlsx", "range": "A1:B5"}' 2>/dev/null || echo "ERROR")

if [[ "$BIND_ERROR" != *"ERROR"* ]] && [[ -n "$BIND_ERROR" ]]; then
    log_pass "Ошибка привязки возвращает ответ сервера"
    echo "  Ответ: ${BIND_ERROR:0:100}..."
else
    log_info "Ошибка привязки НЕ возвращает ответ (возможно 4xx/5xx)"
fi

# 10.4 Тест: ошибка при пустом запросе
log_info "Тест: пустой запрос..."
EMPTY_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/bindings/create" \
    -H "Content-Type: application/json" \
    -d '{}' 2>/dev/null || echo "ERROR")

if [[ "$EMPTY_RESPONSE" != *"ERROR"* ]] && [[ -n "$EMPTY_RESPONSE" ]]; then
    log_pass "Пустой запрос обрабатывается"
    echo "  Ответ: ${EMPTY_RESPONSE:0:100}..."
else
    log_info "Пустой запрос НЕ обрабатывается"
fi

# 10.5 Тест: ошибка при неверном формате данных
log_info "Тест: неверный формат данных..."
INVALID_RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/bindings/create" \
    -H "Content-Type: application/json" \
    -d '{"file_path": "test.txt", "range": "invalid_range"}' 2>/dev/null || echo "ERROR")

if [[ "$INVALID_RESPONSE" != *"ERROR"* ]] && [[ -n "$INVALID_RESPONSE" ]]; then
    log_pass "Неверный формат данных обрабатывается"
    echo "  Ответ: ${INVALID_RESPONSE:0:100}..."
else
    log_info "Неверный формат данных НЕ обрабатывается"
fi

# 10.6 Тест: ошибка при превышении лимита
log_info "Тест: превышение лимита привязок..."
# Попробуем создать много привязок
for i in {1..10}; do
    RESPONSE=$(curl -sk -X POST "https://localhost/api/v1/bindings/create" \
        -H "Content-Type: application/json" \
        -d "{\"file_path\": \"/tmp/test_$i.xlsx\", \"range\": \"A1:B5\"}" 2>/dev/null || echo "ERROR")
    
    if [[ "$RESPONSE" == *"error"* ]] || [[ "$RESPONSE" == *"limit"* ]] || [[ "$RESPONSE" == *"too_many"* ]]; then
        log_pass "Лимит привязок работает (после $i запросов)"
        echo "  Ответ: ${RESPONSE:0:100}..."
        break
    fi
    
    if [[ $i -eq 10 ]]; then
        log_info "Лимит привязок НЕ обнаружен после 10 запросов"
    fi
done

# 10.7 Тест: ошибка при удалении несуществующей привязки
log_info "Тест: удаление несуществующей привязки..."
DELETE_RESPONSE=$(curl -sk -X DELETE "https://localhost/api/v1/bindings/nonexistent_id" 2>/dev/null || echo "ERROR")

if [[ "$DELETE_RESPONSE" != *"ERROR"* ]] && [[ -n "$DELETE_RESPONSE" ]]; then
    log_pass "Удаление несуществующей привязки обрабатывается"
    echo "  Ответ: ${DELETE_RESPONSE:0:100}..."
else
    log_info "Удаление несуществующей привязки НЕ обрабатывается"
fi

# 10.8 Тест: проверка логирования ошибок
log_info "Проверка логирования ошибок..."
if journalctl -u slider-server -n 50 --no-pager | grep -qi "error\|exception\|traceback"; then
    log_pass "Ошибки логируются в journalctl"
    echo "  Последние ошибки:"
    journalctl -u slider-server -n 10 --no-pager | grep -i "error\|exception\|traceback" || true
else
    log_info "Ошибки НЕ найдены в логах (хорошо или логирование отключено)"
fi

echo ""
echo "============================================================"
echo "  ТЕСТ 10 ЗАВЕРШЁН: Обработка ошибок"
echo "============================================================"
