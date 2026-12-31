#!/usr/bin/env bash
###############################################################################
# ГЛАВНЫЙ ТЕСТ: Полный прогон всех проверок Slider Diagrams
#    Запуск: sudo bash run_all_tests.sh [путь_к_пакету.deb/.rpm]
###############################################################################
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }
log_header() { echo -e "\n${BLUE}═══════════════════════════════════════════════════════${NC}"; echo -e "${BLUE}  $1${NC}"; echo -e "${BLUE}═══════════════════════════════════════════════════════${NC}"; }

PACKAGE_FILE="${1:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESULTS_DIR="$SCRIPT_DIR/results/$(date '+%Y-%m-%d_%H-%M-%S')"
mkdir -p "$RESULTS_DIR"

TOTAL_TESTS=0
PASSED_TESTS=0
FAILED_TESTS=0
SKIPPED_TESTS=0

echo "╔═══════════════════════════════════════════════════════╗"
echo "║   ПОЛНЫЙ ПРОГОН ТЕСТОВ SLIDER DIAGRAMS                ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""
echo "Дата: $(date '+%Y-%m-%d %H:%M:%S')"
echo "ОС: $(cat /etc/os-release 2>/dev/null | grep PRETTY_NAME | cut -d= -f2 | tr -d '"' || uname -s)"
echo "Архитектура: $(uname -m)"
echo "Результаты: $RESULTS_DIR"
echo ""

# Проверка пакета
if [[ -n "$PACKAGE_FILE" ]]; then
    if [[ ! -f "$PACKAGE_FILE" ]]; then
        log_fail "Файл пакета '$PACKAGE_FILE' не найден"
        exit 1
    fi
    
    if [[ "$PACKAGE_FILE" == *.deb ]]; then
        log_info "Тип пакета: DEB (Debian, Ubuntu, Astra, Mint)"
        PKG_TYPE="deb"
    elif [[ "$PACKAGE_FILE" == *.rpm ]]; then
        log_info "Тип пакета: RPM (RED ОС, Альт, Fedora, РОСА)"
        PKG_TYPE="rpm"
    else
        log_fail "Неподдерживаемый тип пакета. Используйте .deb или .rpm"
        exit 1
    fi
else
    log_info "Пакет не указан — будут запущены только проверки без установки"
    PKG_TYPE="none"
fi

# Функция запуска теста
run_test() {
    local test_num="$1"
    local test_name="$2"
    local test_script="$3"
    local test_args="${4:-}"
    
    TOTAL_TESTS=$((TOTAL_TESTS + 1))
    echo ""
    log_header "ТЕСТ $test_num: $test_name"
    
    if [[ -f "$SCRIPT_DIR/scripts/$test_script" ]]; then
        if bash "$SCRIPT_DIR/scripts/$test_script" $test_args > "$RESULTS_DIR/test_${test_num}.log" 2>&1; then
            log_pass "✓ $test_name"
            PASSED_TESTS=$((PASSED_TESTS + 1))
            echo "  [log] $RESULTS_DIR/test_${test_num}.log"
        else
            log_fail "✗ $test_name"
            FAILED_TESTS=$((FAILED_TESTS + 1))
            echo "  [log] $RESULTS_DIR/test_${test_num}.log"
            echo "  [tail] $(tail -5 "$RESULTS_DIR/test_${test_num}.log" 2>/dev/null || echo 'нет данных')"
        fi
    else
        log_fail "✗ $test_name (скрипт не найден: $test_script)"
        FAILED_TESTS=$((FAILED_TESTS + 1))
    fi
}

# Запуск тестов в зависимости от типа пакета
if [[ "$PKG_TYPE" == "deb" ]]; then
    run_test 1 "Установка .deb пакета" "01_install_deb.sh" "$PACKAGE_FILE"
elif [[ "$PKG_TYPE" == "rpm" ]]; then
    run_test 2 "Установка .rpm пакета" "02_install_rpm.sh" "$PACKAGE_FILE"
fi

# Интеграция
run_test 3 "Интеграция с Р7 Офис" "03_check_integration.sh"

# Привязки данных
run_test 4 "Привязки данных" "04_test_data_bindings.sh"

# Сервер
run_test 5 "Статус сервера" "06_check_server_status.sh"

# SSL
run_test 6 "SSL-сертификаты" "07_check_certificates.sh"

# Функциональность диаграмм
run_test 7 "Функциональность диаграмм" "08_test_diagrams_functionality.sh"

# Обновление привязок
run_test 8 "Обновление привязок" "09_test_binding_updates.sh"

# Обработка ошибок
run_test 9 "Обработка ошибок" "10_test_error_handling.sh"

# Стресс-тест
run_test 10 "Стресс-тест" "11_stress_test.sh" "20"

# Удаление пакета (опционально — раскомментируйте если нужно)
# run_test 11 "Удаление пакета" "05_uninstall.sh"

# Генерация отчёта
log_header "ГЕНЕРАЦИЯ ОТЧЁТА"
bash "$SCRIPT_DIR/scripts/12_generate_report.sh" "$RESULTS_DIR" > "$RESULTS_DIR/report.log" 2>&1
log_pass "Отчёт сгенерирован"

# Итог
echo ""
echo "╔═══════════════════════════════════════════════════════╗"
echo "║                    ИТОГО                               ║"
echo "╚═══════════════════════════════════════════════════════╝"
echo ""
echo "  Всего тестов:  $TOTAL_TESTS"
echo -e "  Пройдено:      ${GREEN}$PASSED_TESTS${NC}"
echo -e "  Провалено:     ${RED}$FAILED_TESTS${NC}"
echo -e "  Пропущено:     ${YELLOW}$SKIPPED_TESTS${NC}"
echo ""
echo "  Результаты: $RESULTS_DIR/"
echo ""

if [[ $FAILED_TESTS -gt 0 ]]; then
    echo -e "${RED}⚠ ЕСТЬ ПРОВАЛЕННЫЕ ТЕСТЫ!${NC}"
    echo ""
    echo "Проваленные тесты:"
    for i in $(seq 1 $TOTAL_TESTS); do
        if [[ -f "$RESULTS_DIR/test_${i}.log" ]]; then
            if grep -q "\[FAIL\]" "$RESULTS_DIR/test_${i}.log" 2>/dev/null; then
                echo "  - Тест #$i: $(head -1 "$RESULTS_DIR/test_${i}.log" | cut -d: -f2-)"
            fi
        fi
    done
    echo ""
    exit 1
else
    echo -e "${GREEN}✓ ВСЕ ТЕСТЫ ПРОЙДЕНЫ!${NC}"
    exit 0
fi
