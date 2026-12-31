#!/usr/bin/env bash
###############################################################################
# 12. Генерация отчёта о тестировании
#    Запуск: bash 12_generate_report.sh [директория_с_результатами]
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

REPORT_DIR="${1:-.}"
TIMESTAMP=$(date '+%Y-%m-%d_%H-%M-%S')
REPORT_FILE="$REPORT_DIR/test_report_$TIMESTAMP.md"

echo "============================================================"
echo "  ТЕСТ 12: Генерация отчёта"
echo "============================================================"

# Заголов отчёта
cat > "$REPORT_FILE" << EOF
# Отчёт тестирования Slider Diagrams

**Дата:** $(date '+%Y-%m-%d %H:%M:%S')  
**ОС:** $(cat /etc/os-release 2>/dev/null | grep PRETTY_NAME | cut -d= -f2 | tr -d '"' || uname -s)  
**Архитектура:** $(uname -m)  
**Ядро:** $(uname -r)  

---

## Информация о системе

EOF

# Информация о системе
cat >> "$REPORT_FILE" << EOF
### ОС и версия
\`\`\`
$(cat /etc/os-release 2>/dev/null | grep -E "^(PRETTY_NAME|VERSION|NAME)=" | cut -d= -f2 | tr -d '"' || uname -a)
\`\`\`

### Ядро
\`\`\`
$(uname -a)
\`\`\`

### Архитектура
\`\`\`
$(uname -m)
\`\`\`

---

## Установленные пакеты

EOF

# Пакеты
if command -v dpkg &>/dev/null; then
    echo "### Пакеты (dpkg)" >> "$REPORT_FILE"
    echo '```' >> "$REPORT_FILE"
    dpkg -l | grep -E "slider|r7-office" || echo "Пакеты не найдены" >> "$REPORT_FILE"
    echo '```' >> "$REPORT_FILE"
elif command -v rpm &>/dev/null; then
    echo "### Пакеты (rpm)" >> "$REPORT_FILE"
    echo '```' >> "$REPORT_FILE"
    rpm -qa | grep -E "slider|r7-office" || echo "Пакеты не найдены" >> "$REPORT_FILE"
    echo '```' >> "$REPORT_FILE"
fi

# Статус сервиса
cat >> "$REPORT_FILE" << EOF

---

## Статус сервиса slider-server

\`\`\`
$(systemctl status slider-server --no-pager 2>&1 | head -20)
\`\`\`

EOF

# Результаты тестов
cat >> "$REPORT_FILE" << EOF
---

## Результаты тестов

| Тест | Статус | Примечание |
|------|--------|------------|
EOF

# Подсчёт результатов
PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0

# Проходим по всем тестовым скриптам
for script in scripts/0*.sh scripts/1*.sh; do
    if [[ -f "$script" ]]; then
        SCRIPT_NAME=$(basename "$script")
        echo "| $SCRIPT_NAME | ? | Требуется запуск |" >> "$REPORT_FILE"
    fi
done

cat >> "$REPORT_FILE" << EOF

---

## Логи сервера (последние 20 строк)

\`\`\`
$(journalctl -u slider-server -n 20 --no-pager 2>&1 || echo "Логи недоступны")
\`\`\`

---

## Потребление ресурсов

\`\`\`
$(ps aux | grep -E "slider-server|slider_charts" | grep -v grep || echo "Процессы не найдены")
\`\`\`

---

## Сетевые порты

\`\`\`
$(ss -tlnp | grep -i slider 2>/dev/null || netstat -tlnp 2>/dev/null | grep -i slider || echo "Порты не найдены")
\`\`\`

---

## Рекомендации

EOF

# Анализ и рекомендации
RECOMMENDATIONS=()

if ! systemctl is-active --quiet slider-server; then
    RECOMMENDATIONS+=("- Сервер slider-server НЕ запущен. Проверьте установку: sudo systemctl start slider-server")
fi

if ! journalctl -u slider-server -n 50 --no-pager | grep -q "active"; then
    RECOMMENDATIONS+=("- В логах найдены ошибки. Проверьте: journalctl -u slider-server -f")
fi

if [[ ${#RECOMMENDATIONS[@]} -eq 0 ]]; then
    RECOMMENDATIONS+=("- Критических проблем не обнаруено")
    RECOMMENDATIONS+=("- Рекомендуется провести полное тестирование на целевых ОС")
fi

for rec in "${RECOMMENDATIONS[@]}"; do
    echo "$rec" >> "$REPORT_FILE"
done

cat >> "$REPORT_FILE" << EOF

---

*Отчёт сгенерирован автоматически*
EOF

log_pass "Отчёт сохран: $REPORT_FILE"

echo ""
echo "============================================================"
echo "  ТЕСТ 12 ЗАВЕРШЁН: Отчёт сгенерирован"
echo "============================================================"
