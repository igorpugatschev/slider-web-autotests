# Тестирование пакетов Slider Diagrams (.deb / .rpm)

## Обзор

Набор скриптов для автоматизированного тестирования пакетов **slider-charts** для Linux-дистрибутивов.

### Поддерживаемые ОС

| Тип | Дистрибутивы | Пакетный менеджер |
|-----|-------------|-------------------|
| **.deb** | Debian, Ubuntu, Linux Mint, Astra Linux | `apt` |
| **.rpm** | RED ОС, Альт, Fedora, РОСА, МОС | `dnf` / `yum` |

## Структура

```
desktop-tests/
├── scripts/                        # Тестовые скрипты
│   ├── 01_install_deb.sh          # 1. Установка .deb пакета
│   ├── 02_install_rpm.sh          # 2. Установка .rpm пакета
│   ├── 03_check_integration.sh    # 3. Интеграция с Р7 Офис
│   ├── 04_test_data_bindings.sh   # 4. Привязки данных
│   ├── 05_uninstall.sh            # 5. Удаление пакета
│   ├── 06_check_server_status.sh  # 6. Статус сервера
│   ├── 07_check_certificates.sh   # 7. SSL-сертификаты
│   ├── 08_test_diagrams_functionality.sh  # 8. Функциональность диаграмм
│   ├── 09_test_binding_updates.sh # 9. Обновление привязок
│   ├── 10_test_error_handling.sh  # 10. Обработка ошибок
│   ├── 11_stress_test.sh          # 11. Стресс-тест
│   └── 12_generate_report.sh      # 12. Генерация отчёта
│
├── run_all_tests.sh               # Полный прогон всех тестов
├── quick_check.sh                 # Быстрая проверка
└── README.md                      # Этот файл
```

## Быстрый старт

### 1. Быстрая проверка (установка + сервер + API)

```bash
sudo bash quick_check.sh slider-charts.deb    # для .deb
sudo bash quick_check.sh slider-charts.rpm    # для .rpm
```

### 2. Полный прогон

```bash
sudo bash run_all_tests.sh slider-charts.deb  # для .deb
sudo bash run_all_tests.sh slider-charts.rpm  # для .rpm
```

Результаты сохраняются в `desktop-tests/results/YYYY-MM-DD_HH-MM-SS/`

### 3. Отдельные тесты

```bash
# Только установка
sudo bash scripts/01_install_deb.sh slider-charts.deb
sudo bash scripts/02_install_rpm.sh slider-charts.rpm

# Проверка интеграции
bash scripts/03_check_integration.sh

# Проверка сервера
bash scripts/06_check_server_status.sh

# Стресс-тест (50 запросов)
bash scripts/11_stress_test.sh 50

# Удаление пакета
sudo bash scripts/05_uninstall.sh
```

## Описание тестов

| # | Тест | Что проверяет | Требует sudo |
|---|------|--------------|--------------|
| 1 | Установка .deb | Установка, зависимости, сервис, версия | ✓ |
| 2 | Установка .rpm | Установка, зависимости, сервис, версия | ✓ |
| 3 | Интеграция с Р7 | Наличие Р7, плагины, конфиги, порты | ✗ |
| 4 | Привязки данных | API привязок, тестовые данные | ✗ |
| 5 | Удаление | Удаление пакета, очистка, Р7 работоспособен | ✓ |
| 6 | Статус сервера | systemd, процесс, порты, API, ресурсы | ✗ |
| 7 | SSL-сертификаты | Наличие, срок действия, соответствие ключу | ✗ |
| 8 | Функциональность | API диаграмм, типы, конвертация, экспорт | ✗ |
| 9 | Обновление привязок | Все способы обновления, ошибки | ✗ |
| 10 | Обработка ошибок | Ошибки сервера, SSL, привязок, лимиты | ✓ |
| 11 | Стресс-тест | Производительность, стабильность, ресурсы | ✗ |
| 12 | Генерация отчёта | Markdown-отчёт с информацией о системе | ✗ |

## Тестирование на разных ОС

### Минимальный набор (3 VM)

| ОС | Тип | Зачем |
|----|-----|-------|
| **Debian 12** | .deb | Базовая .deb-система |
| **Ubuntu 22.04/24.04** | .deb | Самая популярная |
| **RED ОС 8** | .rpm | Базовая rpm для Р7 |

### Расширенный набор (+2 VM)

| ОС | Тип | Зачем |
|----|-----|-------|
| **Альт 11** | .rpm (apt-rpm) | Специфичная система пакетов |
| **Astra Linux СЕ** | .deb | Сертификация ФСБ |

### Как запустить VM

```bash
# VirtualBox — скачать образы с osboxes.org
# Vagrant (автоматизация):
vagrant init debian/bookworm64
vagrant up && vagrant ssh

# Скопировать пакеты на VM:
scp slider-charts.deb user@vm-ip:/tmp/

# Запустить тесты на VM:
ssh user@vm-ip
cd /tmp
sudo bash /path/to/quick_check.sh slider-charts.deb
```

## Диагностика проблем

### Сервер не запускается

```bash
# Проверить статус
systemctl status slider-server

# Посмотреть логи
journalctl -u slider-server -n 50

# Перезапустить
sudo systemctl restart slider-server

# Логи в реальном времени
journalctl -u slider-server -f
```

### Ошибка подключения к серверу

```bash
# Проверить порт
ss -tlnp | grep slider
curl -sk https://localhost:8080

# Проверить сертификаты
ls -la /etc/ssl/certs/slider-server.*
ls -la /etc/slider-server/ssl/
```

### Проблемы с установкой

```bash
# .deb
apt-get install -y ./slider-charts.deb
dpkg -l | grep slider

# .rpm
dnf install -y ./slider-charts.rpm
rpm -qi slider-charts
```

## GUI-тесты (привязки данных)

Скрипты проверяют API-часть. Для полной проверки GUI нужны:

### xdotool (простая автоматизация)

```bash
sudo apt install xdotool   # Debian/Ubuntu
sudo dnf install xdotool   # RED ОС/Альт
```

### Playwright (полноценная автоматизация)

```bash
.venv/bin/python -m pip install playwright
playwright install chromium
```

## Кейсы для ручного тестирования

### 1. Обычный пользователь

```
1. Установить Р7 Офис
2. Установить slider-charts
3. Открыть Р7 → проверить наличие диаграмм
4. Убедиться что старая версия удалена
5. Удалить slider-charts → диаграммы должны исчезнуть
```

### 2. Привязки данных

```
1. Открыть Excel → выделить диапазон
2. Переключиться на Презентации → открыть диаграммы
3. Привязки → из открытого файла → должен появиться диапазон
4. Без выделения → ошибка "выделите диапазон"
5. Несохранённый файл → ошибка "сохраните файл"
6. Несколько файлов → последний выделенный диапазон
7. Обновить через редактор → должно обновиться
8. Обновить через тулбар → должно обновиться
9. Обновить через "ссылки на данные" → должно обновиться
```

## Отчётность

После полного прогона создаётся Markdown-отчёт:

```
results/YYYY-MM-DD_HH-MM-SS/test_report_YYYY-MM-DD_HH-MM-SS.md
```

Содержит:
- Информацию о системе
- Статус пакетов
- Статус сервиса
- Логи сервера
- Потребление ресурсов
- Сетевые порты
- Рекомендации

## Требования

| Зависимость | Для чего | Установка |
|------------|----------|-----------|
| `bash` | Все скрипты | Предустановлен |
| `curl` | Проверка API | `apt install curl` |
| `systemctl` | Управление сервисом | Предустановлен |
| `ss` / `netstat` | Проверка портов | `iproute2` / `net-tools` |
| `openssl` | Проверка SSL | `apt install openssl` |
| `xdotool` | GUI-автоматизация | `apt install xdotool` |
| `parallel` | Параллельные запросы | `apt install parallel` |

## Примечания

- Все скрипты совместимы с bash 4.4+
- Для `.deb` систем используется `apt-get`
- Для `.rpm` систем определяется автоматически (`dnf` → `yum` → `zypper`)
- SSL-проверка использует `-k` флаг (insecure) для тестирования
- GUI-тесты требуют запущенной графической среды (X11/Wayland)

## Контакты

При возникновении проблем обращайтесь к разработчику пакетов.
