# Master RE-отчёт: SDET source evidence -> docs -> tests

## 0. Метаданные

- Проект: Slider AI
- Репозиторий: `slider-autotests` (автотесты + QA-документация)
- Источники анализа: Socraticode KB, документация в `docs/`, reverse-engineering
  модели, runtime evidence olddev
- Окружения: `dev`, `stage`, `prod (read-only)`
- Дата актуализации: 2026-05-25
- Автор: QA/SDET workflow
- Границы scope:
  - in: анализ текущего состояния 5 stage-репозиториев Slider AI, обновление
    `docs/`, подготовка test surface для тест-кейсов и автотестов
  - out: изменение backend/frontend/product source; исправления остаются задачей
    разработчиков

---

## 1. Общая evidence-база

### 1.0 Срез stage от 2026-05-21

| Репозиторий | Ветка | Коммит | QA-состояние |
|-------------|-------|--------|--------------|
| `flask-slider-webeditor` | stage | `bdaf62e8` | clean; Socraticode green; 11142 chunks |
| `slider-web-editor` | stage | `fade01a2` | dirty: `M yarn.lock`; Socraticode green |
| `slider-ai-dashboard-frontend` | stage | `a617adf` | clean; Socraticode green |
| `slider-ai-frontend-landing` | stage | `097863c` | clean; Socraticode green |
| `web_search_yandex` | stage | `0a332fd` | dirty local `.env`/`.idea`; not a build gate for deployed olddev |

Runtime/evidence gate:

- `https://staging.example.internal` отвечает `HTTP/2 200`.
- Chrome CDP `127.0.0.1:9222` доступен.
- `pytest --collect-only -q`: 1336 тестов.
- `tests/ui_mcp`: 6 тестов пройдено.
- `scripts/check_secrets.py --strict`: секреты в `slider-autotests` не найдены.

### 1.1 Источники

- Архитектурные модели: `docs/architecture/models/Slider_AI_Behavior_Models.md`
- C4 контейнеры: `docs/architecture/diagrams/Slider_AI_C4_Containers.puml`
- Компоненты backend: `docs/architecture/diagrams/Slider_AI_Backend_Components.puml`
- ADR: `docs/architecture/adr/ADR-001.md`
- QA тест-кейсы: `slider-qa-docs/docs/test-cases/test-cases-and-data.md`
- QA functional checklist: `slider-qa-docs/docs/checklists/functional-checklist.md`
- QA regression checklist: `slider-qa-docs/docs/checklists/regression-checklist.md`
- Traceability (табличный формат): `slider-qa-docs/docs/traceability/coverage-matrix.md`

### 1.2 Методы анализа (фактически применённые)

- Socraticode-first поиск по 5 stage-репозиториям.
- Точечный fallback к git/status/file inventory только для branch-specific
  evidence и docs inventory.
- Статический анализ исходников и маршрутов (зафиксировано в `docs/architecture/models/Slider_AI_Behavior_Models.md`)
- Трассировка ключевых сценариев (sequence/activity/state)
- Инвентаризация тестового покрытия через QA-списки и ссылки на автотесты

### 1.3 Ссылки на доказательства

- Диаграммы: `docs/architecture/diagrams/*.puml`
- QA-артефакты: `slider-qa-docs/docs/`
- Reverse-engineering evidence: `.reports/source-audit/2026-05-21/current-state-socraticode-audit.md`
- Доп. анализ: `docs/analysis/*.md`

### 1.4 Текущий test surface из Socraticode KB

| Проект | Поверхность тестирования |
|--------|--------------------------|
| Backend Flask | auth/login/refresh/logout, dashboard presentations, presentation links/sharing, export/PPTX/PDF, admin upload, team send, deprecated/internal endpoints |
| Editor React/MobX | save/load, copy/paste/group, recently used fonts, slide stores, API calls, editor unit/UI baseline |
| Dashboard Next.js | presentation routes, auth refresh/logout, API constants, token refresh interceptor, analytics |
| Landing Astro | login/register/provider flows, token refresh, captcha, public/privacy routes |
| Web Search FastAPI | `/health`, `/`, `/ask`, `/redis/status`, `/v2/responses_api`, Redis/IAM/Yandex integrations |

---

## 2. Архитектурный пакет as-is

### 2.1 Контекст

- Система состоит из 5 ключевых кодовых контуров: backend API, web-search, editor, dashboard, landing.
- Ключевые внешние акторы/сервисы: Tinkoff, OAuth-провайдеры, Yandex Cloud, GigaChat, Bitrix24, Telegram.

### 2.2 Контейнеры

- Browser-слой: Landing (Astro), Dashboard (Next.js), Editor (React/MobX).
- Backend: Flask API (модульная структура: auth/presentation/template/team/payment/ai и др.).
- Data: PostgreSQL, Redis, S3.
- Отдельный сервис: `web_search_yandex` (FastAPI + Yandex Assistant API).

См. `docs/Slider_AI_C4_Containers.puml`.

### 2.3 Компоненты

- Есть детальная декомпозиция backend-модулей и связей, включая уровень тестового покрытия по узлам.

См. `docs/Slider_AI_Backend_Components.puml`.

### 2.4 Runtime-сценарии

- Создание презентации из шаблона
- Экспорт WEB->PPTX/PDF
- Обработка платежа (Tinkoff)
- PPTX->WEB конвертация
- Web search через Yandex GPT

См. `docs/Slider_AI_Behavior_Models.md`.

### 2.5 Deployment view

- Есть представление окружений и проксирования на уровне C4.
- Требует выделения в отдельный артефакт deployment с деталями сетевых границ и операционных параметров.

### 2.6 Архитектурные решения (ADR)

- Зафиксирован минимум 1 ADR: стек API-тестового фреймворка.

См. `docs/adr/ADR-001.md`.

### 2.7 Риски и техдолг

- Точечно присутствуют в QA/analysis документах, но нет единого централизованного risk register.

---

## 3. Контрактно-аналитический пакет

### 3.1 Карта бизнес-возможностей

- Частично покрыта через функциональные разделы QA и behavioral-модели.
- Нет единого capability map в формате SA-документа.

### 3.2 API-контракты

- Контракты представлены не в OpenAPI-артефакте, а в виде тест-кейсов/чек-листов и фактических ожиданий тестов.
- OpenAPI-спека в `docs/` отсутствует.

### 3.3 Интеграционные контракты

- Интеграции описаны на уровне сценариев и архитектуры.
- CDC/Pact-матрица consumer/provider как отдельный артефакт отсутствует.

### 3.4 Бизнес-правила и ограничения

- Частично зафиксированы в `docs/Slider_AI_Behavior_Models.md` и QA-артефактах.

### 3.5 Traceability

- Имеется артефакт `docs/Traceabilit_ Matrix_Slider_WEB.xlsx`.
- Нет единой markdown-версии traceability внутри `docs/`.

### 3.6 Глоссарий

- Отдельного формального глоссария нет.

---

## 4. SDET/QA пакет

### 4.1 Критические сценарии

- Подробно покрыты в функциональном и регрессионном чек-листах.

### 4.2 Матрица покрытия

- Высокая детализация в `slider-qa-docs/docs/test-cases/test-cases-and-data.md` и `slider-qa-docs/docs/checklists/functional-checklist.md`.
- Есть привязка к автотестам и приоритетам.
- Текущий collection gate: 1336 тестов. Генерируемый отчёт покрытия показывает
  72 отслеживаемых тестовых файла / 160 endpoint’ов; P0 payment и P2 PPTX mapping исправлены
  2026-05-25 и защищены `framework_tests/test_build_impact_mapping.py`.

### 4.3 Выравнивание по test pyramid

- Фактически присутствуют API/UI/E2E проверки.
- Рекомендуется явный агрегированный срез по уровням pyramid в одном блоке.

### 4.4 Регрессионный scope

- Полноценно зафиксирован в `slider-qa-docs/docs/checklists/regression-checklist.md`.

### 4.5 Дефекты и сигналы качества

- Есть отметки xfail/багов в чек-листах.
- Нет единого consolidated flaky/quality trends блока.

#### 4.5.1 Stage Blockers (2026-05-14)

Полный прогон `python -m pytest tests/ -v`: `9 failed, 1188 passed, 114 skipped, 14 xfailed`.

Источник: `.reports/bug-reports/STAGE-2026-05-14-blockers/`

| ID | Описание | Приоритет | Статус |
|----|---------|-----------|--------|
| BLK-01 | `/api/slider_ai` -> 500 на XSS payload | P0 | OPEN |
| BLK-02 | `/api/gigachat` deprecated -> 500 (ожидался 403) | P1 | OPEN |
| BLK-03 | `/api/gigachat_get_token` stub -> 500 | P1 | OPEN |
| BLK-04 | `/debug/api_rest` с невалидным JWT -> 502 (auth gate сломан) | P0 | OPEN |
| BLK-05 | `/debug/menu/create` ACL bypass: non-admin получает 200 | P0 | OPEN |
| BLK-06 | `/api/v1/presentation/versions` list -> 500 (`closed connection pool`) | P0 | OPEN |
| BLK-07 | `/api/v1/presentation/versions` pagination -> 500 (`closed connection pool`) | P0 | OPEN |
| BLK-08 | `/api/v1/presentation/version/detail` -> 500 (`closed connection pool`) | P0 | OPEN |
| BLK-09 | `/api/v1/presentation/version/restore` -> 500 (`closed connection pool`) | P0 | OPEN |

Три кластера:
1. **Presentation Versions DB pool** (BLK-06..BLK-09): все эндпоинты версий падают с `closed connection pool` — единый backend-баг.
2. **Debug endpoints ACL** (BLK-04, BLK-05): критичный security issue.
3. **XSS + legacy endpoint stability** (BLK-01..BLK-03): input validation + deprecated endpoints degraded.

### 4.6 Evidence и отчётность

- Evidence через ссылки на тесты и сценарии присутствует.
- Рекомендуется добавить единый шаблон confidence statement на релиз.

---

## 5. Консолидированные выводы

### 5.1 Что соответствует summary/template

- Архитектурная часть: сильная (C4 + компоненты + runtime).
- QA часть: сильная (подробные тест-кейсы и регрессия).

### 5.2 Основные пробелы

1. Нет единого SA-контрактного слоя (OpenAPI, CDC-карта, формальный глоссарий).
2. Нет единого risk register для архитектуры.
3. Нет master-traceability в markdown-формате.
4. Нет отдельной markdown-версии текущей release traceability matrix.
5. Требуется регулярная синхронизация PUML/coverage-метрик после роста коллекции до 1336 тестов.

---

## 6. Приоритезированный план доведения до полного соответствия

### P0

1. Синхронизировать `slider-qa-docs/docs/test-cases/test-cases-and-data.md` с текущим stage test surface.
2. Синхронизировать `slider-qa-docs/docs/checklists/functional-checklist.md` и `slider-qa-docs/docs/checklists/regression-checklist.md`.
3. Пересчитать PUML/coverage notes для 1336 collected tests.

### P1

4. Создать `docs/SA_API_Contracts.md` (или `openapi.yaml` + обзорный md) с каталогом endpoint/model/error/auth.
5. Создать `docs/Integration_Contracts_CDC.md` (consumer/provider + статус покрытия).
6. Создать `docs/Architecture_Risk_Register.md`.
7. Создать `docs/QA_Coverage_Matrix.md` (агрегированный risk-based срез P0-P4).

### P2

8. Добавить `docs/Glossary.md`.
9. Добавить `docs/Documentation_Update_Protocol.md` с единым checklist.

---

## 7. Приложение

### 7.1 Степень соответствия (оценка)

- Архитектурный пакет: ~85%
- Контрактно-аналитический пакет: ~50%
- SDET/QA пакет: ~85%
- Итоговое соответствие SDET source-to-tests процессу: ~75%

### 7.2 Принятые допущения

- Оценка выполнена только по артефактам в `docs/` текущего репозитория.
- Внешние артефакты (например, спецификации в других репозиториях/системах) не учитывались.
