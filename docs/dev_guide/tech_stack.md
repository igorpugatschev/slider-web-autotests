# Стек технологий

## Основные зависимости

Все зависимости указаны в `pyproject.toml` в секции `[project] dependencies`.

### Python 3.12+

Язык проекта. `requires-python = ">=3.12"` в `pyproject.toml`. Используются возможности 3.12+: улучшенные сообщения об ошибках, производительность, typing. Виртуальное окружение создаётся стандартным `python -m venv .venv`.

### Политика запуска Python

Локальные команды, agent-run, Git hooks и scripts используют только `.venv`
этого репозитория. Единый resolver `scripts/resolve_venv_python.sh` сначала
проверяет `.venv` текущей рабочей копии, затем `.venv` основной копии того же
Git-репозитория для linked worktree. При отсутствии обоих вариантов команда
завершается статусом `VENV BLOCKED`; переход на системный Python запрещён.
Installer копирует resolver в общий `.git/hooks`, поэтому hooks старых linked
worktree не зависят от наличия нового script в их ветке.

Контрактный scan охватывает `README.md`, активные `docs/dev_guide/`, `docs/ui/`,
технический `postman/` и `desktop-tests/`, `tests/**/README.md` и
исполняемые `scripts/**/*.py|sh`. Явные исключения:

- bootstrap-команда `python -m venv .venv`, потому что окружение ещё не создано;
- `.gitlab-ci.yml` и `Dockerfile.ci`, где Python принадлежит изолированному
  CI image, а не локальному окружению разработчика.

Исключения не разрешают запуск project utilities, pytest или pip через
системный Python на рабочем компьютере.

### pytest >= 7.4.0

Фреймворк запуска тестов. Выбран как стандарт индустрии для Python-тестирования.

Используемые возможности:
- **Фикстуры** с разными scope (`session`, `module`, `function`) для управления жизненным циклом ресурсов.
- **Параметризация** через `@pytest.mark.parametrize` для запуска одного теста с разными наборами данных.
- **`pytest.skip()`** только для документированно неприменимого к olddev
  сценария; `404`, `429`, `500` и timeout сами по себе не являются основанием
  для пропуска.
- **`pytest.mark.xfail(strict=True)`** только в lifecycle-слое `known_issues`
  для принятого выпущенного дефекта с обязательными metadata.
- Конфигурация через `pyproject.toml` в секции `[tool.pytest.ini_options]`.

Применимый контракт с неожиданным runtime-результатом остаётся `FAILED`.
Доказанная недоступность инфраструктуры, сети, credentials или provider
фиксируется в отчёте как `BLOCKED BY ENV`, а не превращается в runtime skip.

### HTTPX >= 0.27.0

HTTP-клиент для взаимодействия с API. Выбран вместо `requests` по следующим причинам:
- Гранулярные таймауты: отдельные значения для `connect`, `read`, `write`, `pool`.
- Встроенная поддержка `base_url` — не нужно дублировать адрес сервера в каждом вызове.
- Контекстный менеджер для управления соединениями.
- Совместимость с `httpcore` для низкоуровневого контроля.

Пример настройки таймаутов (`clients/api_client.py`):

```python
DEFAULT_TIMEOUT = httpx.Timeout(
    connect=10.0,   # установка TCP-соединения
    read=60.0,      # чтение ответа (важно для больших PPTX)
    write=60.0,     # отправка тела запроса
    pool=10.0       # ожидание соединения из пула
)
```

### Pydantic >= 2.0.0

Валидация и десериализация JSON-ответов API. Pydantic v2 (на базе Rust-ядра) обеспечивает:
- Строгую типизацию ответов — если сервер изменит контракт, тест упадёт с понятным сообщением.
- Автоматическое приведение типов (`str` → `int`, если поле объявлено как `int`).
- Поддержку `Optional`, `Union`, `List` для сложных вложенных структур.

Пример модели:

```python
class AuthSuccessResponse(BaseModel):
    success: bool
    error: None = None
    meta: dict
    data: TokenData  # вложенная модель с access_token, token_type, expires_in
```

### allure-pytest >= 2.13.0

Генерация отчётов о тестировании. Интеграция с pytest через плагин.

Используемые возможности:
- `@allure.feature("Authentication")` — группировка тестов по функциональности.
- `@allure.story("Positive: Valid credentials")` — подкатегории внутри feature.
- `with allure.step("Описание шага")` — разбиение теста на шаги.
- `allure.attach(data, name, attachment_type)` — прикрепление артефактов.

Обычный запуск pytest не создаёт Allure-артефакты. Результаты записываются в
`./allure-results` через `./scripts/run_tests.sh -a ./allure-results` или при явном
`--alluredir=./allure-results`. Просмотр: `allure serve ./allure-results`.
Подробнее — `docs/dev_guide/allure_reporting.md`.

### python-dotenv >= 1.0.0

Загрузка переменных окружения из файла `.env`. Вызывается в `config/settings.py` при импорте модуля:

```python
from dotenv import load_dotenv
load_dotenv(override=True)  # .env приоритетнее системных переменных
BASE_URL = os.getenv("BASE_URL", ENVIRONMENTS[TEST_ENV])
```

Позволяет хранить credentials и настройки окружения отдельно от кода, не коммитить их в git.

### pyyaml >= 6.0

Транзитивная/общая зависимость. Может использоваться для чтения YAML-конфигов; в текущем коде явных импортов нет.

## Инструменты разработки

### Allure CLI

Не является Python-зависимостью. Устанавливается отдельно для просмотра отчётов:

```bash
# macOS
brew install allure

# Linux (через sdkman)
sdk install allure

# Просмотр отчёта
allure serve ./allure-results
```

### pip + setuptools

Проект устанавливается в editable-режиме через
`.venv/bin/python -m pip install -e .`. Это позволяет импортировать модули
`clients`, `models`, `utils`, `config`, `performance` напрямую из тестов без
манипуляций с `sys.path`.

Конфигурация сборки в `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"

[tool.setuptools]
packages = ["clients", "models", "config", "utils", "performance"]
```

### k6 CLI

k6 используется для `performance/` load profiles и не является Python-зависимостью:

```bash
brew install k6
k6 version
.venv/bin/python -m performance.run_k6 --profile smoke
```

## Сводная таблица

| Библиотека | Версия | Назначение |
|---|---|---|
| Python | >= 3.12 | Язык проекта |
| pytest | >= 7.4.0 | Фреймворк запуска тестов |
| httpx | >= 0.27.0 | HTTP-клиент для API |
| pydantic | >= 2.0.0 | Валидация JSON-ответов |
| allure-pytest | >= 2.13.0 | Генерация отчётов |
| python-dotenv | >= 1.0.0 | Загрузка .env |
| pyyaml | >= 6.0 | Парсинг YAML (общая зависимость) |
| k6 CLI | external | Performance/load профили в `performance/` |
