# slider-autotests

> **Публичная портфолио-версия.** Внутренние адреса, учётные данные, имена заказчиков и персональные данные обезличены или удалены. История Git не содержит рабочих коммитов.


Фреймворк автоматизированных проверок [Slider AI](https://slider-ai.ru):
UI/E2E-сценарии Редактора и дашборда, backend API-контракты, read-only
верификация БД и отдельные performance/load-профили.

Стек: Python 3.12+ · pytest · pytest-playwright / Playwright · HTTPX ·
Pydantic v2 · Allure · PostgreSQL/MySQL · k6.

Установка и ручной запуск не требуют Codex, OpenCode, Claude, MCP,
SocratiCode или соседних product checkout. Управляющие правила агентов живут
в `slider-web-control-plane`, принятая командная QA-база — в `slider-qa-docs`.

<!-- test-inventory:summary:start -->
**Статистика:** test-файлов: 320; pytest nodes: 4572; самопроверки: 1722; продуктовые проверки: 2850; test-функций до параметризации: 2384; продуктовые API/helper functions: 520; Playwright UI nodes: 1438; k6 scenarios: 7; UI MCP nodes: 0; prod_regression nodes: 1352; stage_delta nodes: 1493; known_issues nodes: 5; quarantine nodes: 0; unclassified nodes: 0; последний пересчёт: 2026-12-24.
<!-- test-inventory:summary:end -->

Блок статистики обновляется `scripts/test_inventory.py`, не вручную. Число
собранных nodes не означает число выполненных или успешно пройденных сценариев.

## Два независимых набора

| Набор | Что проверяет | Что нужно для запуска |
| --- | --- | --- |
| `framework_tests/` | Клиенты, fixtures, локаторы, runner, классификация, отчётность и защитные контракты самого фреймворка | Локальная `.venv`, Chromium и Node.js для самопроверок генератора карты; продуктовые credentials не нужны |
| `tests/` | Поведение Slider AI на выбранном стенде: API, UI и E2E | Настроенный `.env`, подходящие тестовые аккаунты и данные; браузер/БД — по сценарию |

Обычный `pytest` без пути запускает только `framework_tests/` — это задано в
`pyproject.toml`. Совместное исполнение `framework_tests/ tests/` запрещено;
общий `--collect-only` допустим для инвентаризации. Самопроверки блокируют рабочий
`.env` и внешнюю Python-сеть, используют синтетические данные и локальные
страницы. Это не системный firewall для произвольных subprocess.

PASS самопроверок не означает PASS продукта. Подробности:
[наборы тестов](docs/dev_guide/test_suites.md).

## 1. Подготовка

Нужны Git, Python 3.12+ и для полного набора самопроверок Node.js.
Allure CLI и k6 устанавливаются отдельно только для соответствующих режимов.
Основная проверяемая версия Python в CI и portability-профиле — 3.12.

```bash
git clone https://gitlab.example.internal/pugachevigor/slider-autotests.git
cd slider-autotests
```

Для самопроверок `.env` не нужен. Для продуктовых сценариев создайте его из
шаблона, запросите тестовые credentials у владельца окружения и настройте
только необходимые вашему набору роли и fixtures:

```bash
# macOS / Linux
cp .env.example .env
chmod 600 .env

# Windows PowerShell
Copy-Item .env.example .env
```

На Windows ограничьте доступ к `.env` средствами файловых ACL. Не используйте
личные аккаунты, не коммитьте секреты и не прикладывайте токены, cookies или
storage-state к публичным отчётам.

## 2. Установка

`pyproject.toml` задаёт диапазоны зависимостей, `constraints.txt` — закреплённый
dependency snapshot для локальной и CI-установки, включая `pytest-asyncio`.
Полная clean-clone готовность требует отдельных проверок установки и запуска
на Windows, macOS и Linux, а не только наличия snapshot.
Bootstrap-команда создания
`.venv` использует установленный Python; все последующие Python/pip-команды
выполняйте через это окружение.

```bash
# macOS
python3.12 -m venv .venv
.venv/bin/python -m pip install -c constraints.txt -e .
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pip check

# Linux: Chromium вместе с системными библиотеками
python3.12 -m venv .venv
.venv/bin/python -m pip install -c constraints.txt -e .
.venv/bin/python -m playwright install --with-deps chromium
.venv/bin/python -m pip check

# Windows PowerShell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -c constraints.txt -e .
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m pip check
```

Firefox и WebKit нужны только выбранным cross-browser сценариям:

```bash
.venv/bin/python -m playwright install firefox webkit
# На Linux при необходимости: install --with-deps firefox webkit
```

В командах ниже для Windows замените `.venv/bin/python` на
`.venv\Scripts\python.exe`; Python-аргументы одинаковы. Синтаксис переменных
окружения shell и PowerShell различается — для постоянной настройки используйте
локальный `.env`.

## 3. Запуск из терминала

Канонический интерфейс — Python из `.venv` и `-m pytest` из корня репозитория.

```bash
# Полная самопроверка: без стенда и продуктовых аккаунтов
.venv/bin/python -m pytest framework_tests/ -q

# Проверка сбора продукта без исполнения сценариев
.venv/bin/python -m pytest tests/ --collect-only -q

# Один продуктовый файл
.venv/bin/python -m pytest tests/test_auth.py -v

# Одна функция по pytest node ID
.venv/bin/python -m pytest tests/test_auth.py::test_auth_login_success -v

# Все обычные продуктовые сценарии — только после проверки данных и cleanup scope
.venv/bin/python -m pytest tests/ -v

# Windows PowerShell: пример ручного запуска
.venv\Scripts\python.exe -m pytest tests/test_auth.py::test_auth_login_success -v
```

Продуктовые сценарии могут создавать, изменять и удалять данные. Не запускайте
весь `tests/` как проверку установки. Предварительно выберите scope, проверьте
окружение, владение данными и восстановление fixtures. Risky/adversarial и
rate-limit проверки требуют отдельного opt-in через lifecycle runner.

### Выбор по слою, функционалу и жизненному циклу

```bash
# Слой пирамиды: unit | component | api | ui | e2e
.venv/bin/python -m pytest tests/ --pyramid-layer api -v
.venv/bin/python -m pytest tests/ --pyramid-layer ui -v

# Функциональная область
.venv/bin/python -m pytest tests/ --component editor-shapes -v
.venv/bin/python -m pytest tests/ --component editor-text -v

# Пересечение слоя и функционала
.venv/bin/python -m pytest tests/ --pyramid-layer ui --component editor-shapes -v

# Lifecycle runner: всегда olddev, не production
.venv/bin/python scripts/run_test_layer.py --layer prod_regression --collect-only
.venv/bin/python scripts/run_test_layer.py --layer prod_regression
.venv/bin/python scripts/run_test_layer.py --layer stage_delta
```

Слой пирамиды, функциональный компонент и lifecycle — независимые измерения.
`prod_regression` — принятый контракт, `stage_delta` — новый/изменённый,
`known_issues` — известные дефекты со strict xfail, `quarantine` — доказанный
flaky-набор. Название слоя не выбирает стенд. `-m "not ui"` не равнозначно
API-слою: для API используйте `--pyramid-layer api`.

Registry: `config/test_pyramid.yaml`, `config/functional_components.yaml`,
`config/functional_nodes.yaml`, `config/test_layers.yaml`.
Ограничения runner, evidence-режим и adversarial gate описаны в
[lifecycle-инструкции](docs/dev_guide/test_layers.md).

### Параллельность

`pytest-xdist` установлен, но это не разрешение добавлять `-n auto` ко всему
набору. Конкурентный запуск допустим при доказанной изоляции аккаунтов,
ресурсов и cleanup; маркер `concurrent_safe` описывает проверенный режим.
Lifecycle runner намеренно запрещает xdist.

Для булевых операций есть отдельный runner с изолированными worker-аккаунтами:

```bash
.venv/bin/python scripts/run_boolean_operations.py run --mode targeted --workers 4
.venv/bin/python scripts/run_boolean_operations.py run --mode full --workers 4
```

Режимы `start`, `status`, `stop` этого скрипта управляют фоновым запуском;
они не являются CI или автоматической приёмкой продукта.

## Окружение и данные

`config/settings.py` читает локальный `.env` без перезаписи уже переданных
процессу значений. `TEST_ENV=stage` по умолчанию выбирает olddev; `BASE_URL`
и `UI_BASE_URL` позволяют явно задать цель API/UI. Проверьте их согласованность
до запуска. Lifecycle runner принудительно фиксирует обе цели на olddev.

| `TEST_ENV` | Адрес по умолчанию | Назначение |
| --- | --- | --- |
| `stage` | `https://staging.example.internal` | Тестовый стенд; фактическая ветка и SHA подтверждаются отдельно |
| `dev` | `https://dev.example.internal` | Отдельное окружение релизного тестирования |
| `prod` | `https://slider-ai.ru` | Не цель продуктовых тестов; наличие в settings не разрешает запуск |

Основные группы настроек, полный список и комментарии — в [.env.example](.env.example):

- `VALID_EMAIL` / `VALID_PASSWORD` — основной API/UI-аккаунт.
- `SECOND_*`, `THIRD_*`, `ADMIN_*` — дополнительные роли только применимых сценариев.
- `QA_CONTENT_*` — отдельный Editor-content аккаунт и готовые презентация/шаблон;
  эти fixtures не подходят для role/permission проверок.
- `UI_PRESENTATION_ID`, `config/qa_fixture_registry.yaml` — выбранные UI-данные
  и реестр постоянных fixtures; не полагайтесь на случайный ID из чужого `.env`.
- `DB_*` — read-only верификация PostgreSQL/MySQL, если она нужна сценарию.
- `API_TIMEOUT_*`, `PPTX_POLL_*` — сетевые и polling-бюджеты.

Отсутствие обязательного аккаунта, БД или fixture — `BLOCKED BY ENV`, а не PASS.
HTTP 404/429/500 и timeout не дают права автоматически пропускать применимую
проверку; legacy `SKIP_ON_*` не являются разрешением skip.

Готовые content-fixtures сохраняют исходное состояние и восстанавливают его
в `finally` с read-back проверкой. Постоянные объекты не удаляются;
созданные сценарием рабочие ресурсы требуют cleanup. Для пользовательского
PPTX-импорта исходник создаётся в PowerPoint, для экспорта — в Редакторе;
программно созданный PPTX не заменяет такой пользовательский путь.

## UI/E2E и диагностика

UI-покрытие не ограничивается smoke: `tests/ui/` содержит проверки текста,
фигур и булевых операций, таблиц, библиотеки, шаблонов, истории, сохранения,
PPTX/PDF, шрифтов, AI-потоков и прав доступа дашборда.
Наличие теста не означает, что его контракт уже принят или пройден на стенде:
смотрите lifecycle и evidence конкретного запуска.

Дефолт — Chromium headless. Для Редактора предпочтительны UI/E2E-сценарии с
проверкой видимого результата и persistence/reload; API/БД — supporting oracle
либо самостоятельный тест независимого backend-контракта. Editor и dashboard
проверяются в desktop viewport; responsive-набор относится к публичным страницам.

```bash
.venv/bin/python -m pytest tests/ui/test_public_smoke.py --browser chromium -v

# Отладка выбранного сценария с видимым окном
.venv/bin/python -m pytest tests/ui/test_editor_smoke.py --headed -v

# Trace при падении
.venv/bin/python -m pytest tests/ui/test_public_smoke.py --tracing=retain-on-failure -v

# Cross-browser только для совместимых сценариев публичной части
.venv/bin/python -m pytest tests/ui/test_public_smoke.py tests/ui/test_responsive_public.py \
  --browser chromium --browser firefox --browser webkit -v
```

Поддержка движка Playwright не означает совместимость любого Editor-теста:
clipboard и CDP-сценарии имеют Chromium-only ограничения. Реальный Chrome/Edge
выбирается `--browser-channel` и требует установленного браузера.

[Матрица Chrome, Яндекса, Edge и Firefox](docs/concurrent-browser-runs.md) проверяет
точные pytest ID и изоляцию перед запуском. Для Firefox нужен отдельный
сбор и бинарный файл Playwright. Отказ сбора
возвращает `BLOCKED_COLLECTION` с кодом причины. В `summary.json` поля
`first_issue` и `retry_nodeids` показывают первый зафиксированный сбой и
сценарии для повтора по браузерам. Полная диагностика прогона остаётся
в каталоге Allure каждого браузера. На olddev используется штатный
`run-slider-qa-task-tests.mjs --browser-plan` из управляющего репозитория.


Playwright выполняет действия и assertions; пассивный CDP даёт дополнительное
console/network/runtime evidence, но не заменяет UI и сохранённый результат.
Диагностический proof при падении или `DEVTOOLS_PROOF_ON_PASS=1` сохраняется
в ignored `reports/devtools/`; доступность и ограничения fixtures описаны в
[UI Automation Guide](docs/ui/UI_Automation_Guide.md).

## Отчёты и дополнительные режимы

Allure создаётся только при явном запросе:

```bash
.venv/bin/python -m pytest tests/test_auth.py -v --alluredir=./allure-results
allure serve ./allure-results
```

[Установка Allure CLI](https://allurereport.org/docs/install/) — отдельно от
Python-пакета. JWT, credentials и raw auth/network payloads в отчёты не входят.
Подробнее: [Allure](docs/dev_guide/allure_reporting.md).

- `performance/` — k6-профили после contract preflight; зависимости, разрешённый
  scope и запуск — [performance/load](docs/dev_guide/performance_load_testing.md).
- AI-функции проверяются тем же pytest-фреймворком; `ai`, `ai_transport`,
  `ai_quality` выбирают разные контракты. Маркер не доказывает готовность
  semantic quality-оценки и не отменяет требования к окружению.
- `postman/` — вспомогательный ручной API/OpenAPI tooling; спецификация
  частичная, со статусом `needs-refresh`, не источник полного покрытия.
- `desktop-tests/` — отдельные скрипты проверки Linux-пакетов Slider Diagrams,
  не основной pytest-набор Slider AI.

## Структура и изменение фреймворка

| Путь | Назначение |
| --- | --- |
| `clients/`, `models/` | API/DB-клиенты и модели ответов |
| `utils/` | Общие шаги, runtime-защиты, классификация, диагностика и cleanup |
| `config/` | Settings, registries слоёв/компонентов/fixtures и quality gate |
| `conftest.py` | Общие pytest-плагины без продуктовой авторизации |
| `tests/conftest.py`, `tests/ui/conftest.py` | Продуктовые API, auth, DB и браузерные fixtures |
| `tests/ui/drivers/`, `tests/ui/helpers/`, `tests/ui/catalogs/` | Переиспользуемые UI-действия, oracle helpers и каталоги сценариев |
| `framework_tests/`, `tests/` | Самопроверки и продуктовые сценарии соответственно |
| `data/` | Тестовые файлы и payloads с известным происхождением |
| `scripts/` | Проверки, inventory/mapping, runners и maintenance |
| `impact_mapping.json` | Раздельные связи продуктового и framework-покрытия |
| `docs/` | Технические инструкции запуска и сопровождения |

Тесты и файлы именуются по поведению, не по номеру карточки. Общие fixtures
живут в `conftest.py` своего набора, общие действия — в helpers, а не копируются
между тестами. Изменение теста требует проверки oracle; зелёный collect не
доказывает корректность runtime. Исходники продукта здесь не изменяются.

После изменений обновите производные mapping/inventory и проверьте карту:

```bash
.venv/bin/python scripts/build_impact_mapping.py
.venv/bin/python scripts/test_inventory.py --write-report --update-docs
.venv/bin/python scripts/check_secrets.py --strict
.venv/bin/python -m pytest framework_tests/ -q

# Гейт framework-кода: запускать только обёрткой, не crapper/dryer напрямую
.venv/bin/python scripts/run_code_quality_gate.py --scope changed

# Все три файла карты генерируются вместе перед commit
node scripts/codemap-generate.mjs --root .
node scripts/codemap-generate.mjs --root . --check
git diff --check
```

Настройка quality tools — `scripts/setup_quality_tooling.py --apply`; источники,
пороги и baseline задаёт `config/code_quality_gate.yaml`.
Карта: [HTML](docs/codemap/codemap.html), [JSON](docs/codemap/codemap.json),
[lock](docs/codemap/codemap.lock). Test Grader и mutation pilot — дополнительные
локальные инструменты, не доказательство полного продуктового покрытия и не
подмена самопроверок.

## CI/CD

Точный контракт — [.gitlab-ci.yml](.gitlab-ci.yml). Pipeline создаётся только
при push в `main`, в том числе после merge. Другие ветки, MR, теги, расписания
и web/API-запуски текущими workflow rules отключены.

Два обязательных job:

1. `framework-selfcheck` — полный `framework_tests/` в Playwright Python image,
   без продуктового `.env`, аккаунтов, БД и olddev. Устанавливает Node.js,
   создаёт свежую `.venv`, устанавливает зависимости с `constraints.txt`,
   проверяет `pip check`, формирует JUnit и LCOV. Лимит — 10 минут.
2. `code-quality-gate` — следующая стадия, `--scope full`, закреплённые quality
   tools и baseline. Запускается с `when: always`, даже при падении selfcheck;
   LCOV предыдущей стадии используется для CRAP. Лимит — 15 минут.

Оба job блокирующие (`allow_failure: false`). Образ
`mcr.microsoft.com/playwright/python:v1.58.0-noble` согласован с версией
Playwright в `constraints.txt`. История Git загружается полностью, кешируются
только pip-загрузки; установка образа и зависимостей требует сети. Артефакты
JUnit/LCOV и JSON quality gate хранятся 14 дней, если успели сформироваться.

CI — проверка фреймворка **после обновления main**, не продуктовый прогон и не
блокировка уже выполненного merge. UI/API olddev, k6, mutation pilot и
supply-chain jobs в активный pipeline не входят.

## Где искать подробности

- [Написание тестов](docs/dev_guide/writing_tests.md) и
  [общие паттерны](docs/dev_guide/test_framework_patterns.md).
- [Разделение наборов](docs/dev_guide/test_suites.md) и
  [lifecycle, безопасный runner и evidence](docs/dev_guide/test_layers.md).
- [Подбор принятого регресса](docs/dev_guide/accepted-coverage-regression-selection.md).
- [Переносимость clean clone](docs/dev_guide/framework_portability.md): offline
  static/collect профили не запускают продукт; проверка одной ОС не подтверждает
  готовность Windows/macOS/Linux в целом.
- [Read-only БД](docs/dev_guide/database_verification.md).
- [Сохранение текста и восстановление](docs/ui/editor-text-persistence-testing.md),
  [PDF-экспорт](docs/ui/pdf-export-testing.md),
  [PPTX text fidelity](docs/dev_guide/pptx-text-fidelity.md).
- [Диагностика проблем](docs/dev_guide/troubleshooting.md) и
  [актуальный framework-долг](docs/dev_guide/known_debt.md).

Исторические оценки качества, результаты конкретных прогонов и временные
bug packages не являются текущим состоянием фреймворка и в README не хранятся.
