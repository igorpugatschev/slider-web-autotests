# Репортинг: Allure

## Обзор

Проект использует Allure Framework для генерации отчётов. Плагин
`allure-pytest` установлен, но общий `pyproject.toml` не навязывает каталог
результатов каждому pytest-процессу:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-p utils.pytest_test_layers --strict-markers --ignore=tests/test_db_debug_endpoints.py"
```

Обычный `.venv/bin/python -m pytest` не создаёт Allure-артефакты. Для отчёта
используйте один из явных способов:

```bash
./scripts/run_tests.sh -a ./allure-results
.venv/bin/python -m pytest tests/ --alluredir=./allure-results
```

В sandbox или agent-run передавайте доступный ignored-каталог, например
`--alluredir=/private/tmp/slider-autotests-allure`. Явный путь не переопределяется
автоматически: ошибка доступа должна быть видна оператору.

`scripts/run_tests.sh` сначала использует `.venv` текущей рабочей копии. Для
linked worktree, где ignored-каталог `.venv` обычно отсутствует, wrapper
находит `.venv` основной рабочей копии того же Git-репозитория через
`git common-dir`. Системные `python` и `python3` не используются.

## Структура отчёта

### Feature / Story / Step

Allure-отчёт организован в трёхуровневую иерархию:

```
Feature (модуль)
  └── Story (сценарий)
        └── Step (шаг внутри теста)
```

#### Feature — группировка верхнего уровня

Декоратор `@allure.feature()` задаёт модуль, к которому относится тест:

```python
@allure.feature("Authentication")
def test_auth_login_success(api_client):
    ...
```

#### Story — конкретный сценарий

Декоратор `@allure.story()` описывает тестируемый сценарий:

```python
@allure.feature("Authentication")
@allure.story("Positive: Valid credentials return JWT tokens")
def test_auth_login_success(api_client):
    ...

@allure.feature("Authentication")
@allure.story("Negative: Invalid credentials → 401 Unauthorized")
def test_auth_login_invalid(api_client, payload):
    ...
```

Конвенция именования story:
- Позитивные: `"Positive: <что проверяем>"`
- Негативные: `"Negative: <что проверяем>"`
- Security: `"XSS: <вектор атаки>"`, `"SQLi: <вектор атаки>"`

#### Step — шаг внутри теста

Контекстный менеджер `with allure.step()` разбивает тест на логические шаги:

```python
def test_pptx_convert_valid(api_client, auth_token, filename):
    with allure.step(f"Загрузка валидного файла {filename}"):
        response = api_client.post("/pptx_to_web/api/convert", ...)

    with allure.step("Ожидание завершения конвертации"):
        content = wait_for_conversion_complete(...)

    with allure.step("Проверка минимальной структуры data.content"):
        payload = json.loads(content.content) if isinstance(content.content, str) else content.content
        assert payload["slides"]

    with allure.step("Подтверждение успешного чтения"):
        confirm_resp = api_client.post(
            "/pptx_to_web/api/confirm-read",
            headers={"x-upload-uid": upload_uid, ...},
        )
```

В отчёте каждый шаг отображается с временем выполнения и статусом (passed/failed/skipped).

### Вложения (Attachments)

Для добавления контекста к шагам используются вложения:

```python
allure.attach(uid, name="Полученный UID", attachment_type=allure.attachment_type.TEXT)
allure.attach(response.text, name="Ответ сервера", attachment_type=allure.attachment_type.TEXT)
allure.attach("Token obtained successfully", name="JWT статус",
              attachment_type=allure.attachment_type.TEXT)
```

Типы вложений:
- `allure.attachment_type.TEXT` — текст, JSON, логи
- `allure.attachment_type.HTML` — HTML-фрагменты
- `allure.attachment_type.PNG` — изображения

**Важно:** JWT-токены не логируются в Allure. Вместо значения токена прикрепляется только статус получения.

## DevTools proof attachments

UI-тесты, которые используют фикстуры `devtools_diagnostics` или
`authed_devtools_diagnostics`, могут прикладывать DevTools proof package к
Allure без обязательной зависимости от Allure API. Вложения добавляются при
падении call-фазы теста или при явном включении proof-on-pass:

```bash
DEVTOOLS_PROOF_ON_PASS=1 .venv/bin/python -m pytest tests/ui/test_public_smoke.py --browser chromium -q
```

Proof package хранится в `reports/devtools/<test-nodeid>/` и может включать
`console.json`, `exceptions.json`, `network.json`, `metrics.json`, `page.mhtml`,
`screenshot.png` и опциональный `diagnostics_errors.json`. Эти attachments
помогают разбирать симптомы, но не заменяют Playwright assertions, traces,
screenshots и явные проверки ожидаемого поведения.

### Runtime intelligence attachments

Фикстуры `runtime_intelligence`, `authed_runtime_intelligence` и
`content_runtime_intelligence` не прикладывают данные автоматически: тест
явно выбирает bounded evidence. `source_map_index()` содержит только
`scriptId`, безопасный URL и `sourceMapURL`; precise coverage — только URL и
агрегаты ranges. Source/sourcemap content, request headers/body и произвольный
JavaScript в attachment не допускаются.

```python
from dataclasses import asdict
import json

runtime_intelligence.start_precise_coverage()
summary = runtime_intelligence.take_precise_coverage_summary()
allure.attach(
    json.dumps(asdict(summary), ensure_ascii=False),
    name="CDP precise coverage summary",
    attachment_type=allure.attachment_type.JSON,
)
```

JSON response разрешён только для same-origin path из
`CDP_RUNTIME_JSON_PATHS`, после `responseReceived/loadingFinished` и с лимитом
не более 65 536 bytes. Auth/login/token path и не-JSON MIME отклоняются;
секретные ключи рекурсивно редактируются до возврата payload. Такие вложения
остаются диагностикой и не закрывают продуктовый сценарий без Playwright
action и независимого persistence/reload/API/DB oracle.

## Где хранятся результаты

```
slider-autotests/
├── allure-results/          # Сырые результаты (JSON + вложения)
│   ├── *-result.json        # Результаты тестов
│   ├── *-container.json     # Контейнеры (фикстуры)
│   └── *-attachment.*       # Вложения
└── allure-report/           # Статический HTML-отчёт (если генерировался)
```

Директория `allure-results/` пополняется только при запуске с
`--alluredir=./allure-results`. Для чистого отчёта:

```bash
rm -rf ./allure-results
.venv/bin/python -m pytest tests/ -v --alluredir=./allure-results
```

## Как смотреть отчёт

### Интерактивный просмотр (рекомендуется)

```bash
allure serve ./allure-results
```

Запускает временный веб-сервер и открывает отчёт в браузере. Отчёт удаляется при остановке сервера.

### Генерация статического отчёта

```bash
allure generate ./allure-results -o ./allure-report --clean
```

Создаёт HTML-отчёт в `./allure-report/`, который можно:
- Открыть локально: `allure open ./allure-report`
- Выложить на веб-сервер
- Прикрепить как артефакт CI/CD

### Установка Allure CLI

```bash
# macOS
brew install allure

# Linux (через sdkman)
sdk install allure

# Через npm
npm install -g allure-commandline
```

## Навигация по отчёту

### Вкладка Behaviors

Основная вкладка для просмотра. Тесты сгруппированы по Feature и Story:

```
Authentication
  ├── Positive: Valid credentials return JWT tokens
  │     └── test_auth_login_success ✅
  ├── Negative: Invalid credentials → 401 Unauthorized
  │     ├── test_auth_login_invalid[payload0] ✅
  │     └── test_auth_login_invalid[payload1] ✅
  └── Negative: Invalid request format → 422
        ├── test_auth_login_validation_error[payload0] ✅
        └── ...

Security
  ├── XSS: Authorization (email field)
  │     ├── test_xss_in_auth_email[<script>alert(1)</sc] ✅
  │     └── ...
  └── XSS: Rename via dashboard
        └── ...
```

### Вкладка Graphs

Показывает статистику: количество passed/failed/skipped/broken, распределение по severity, длительность.

### Вкладка Timeline

Хронология выполнения тестов. Полезна для выявления медленных тестов.

### Вкладка Packages

Группировка по Python-пакетам (`tests.test_auth`, `tests.test_dashboard`).

## Интерпретация статусов

| Статус | Значение |
|--------|---------|
| **Passed** | Тест прошёл |
| **Failed** | Assertion не выполнен |
| **Broken** | Ошибка в коде теста или фикстуре (exception) |
| **Skipped** | Доказанно неприменимый к olddev сценарий с источником и условием применимости |

`404`, `429`, `500` и timeout сами по себе не дают статус Skipped. Применимый
контракт остаётся `Failed`; доказанный инфраструктурный blocker фиксируется в
итоговом отчёте как `BLOCKED BY ENV`.
