# План автоматизации UI-тестирования Slider AI

> **Дата создания:** 2026-04-06
> **Автор:** автоматизированный аудит
> **Статус:** УТВЕРЖДЁН
> **Технология:** Chrome DevTools MCP (29 инструментов, Puppeteer + CDP)
> **Репозиторий:** `slider-autotests`
> **MCP policy:** `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md` в отдельном репозитории `CodexCLI`

> **Runtime-обновление stage 2026-05-25:** Chrome CDP поднят на
> `127.0.0.1:9222`; landing `/` на olddev отрендерен через снимок DevTools;
> сканирование консоли показало одну браузерную проблему: некорректное
> использование `autocomplete`. `tests/ui_mcp` = 6 тестов пройдено.
>
> **Targeted LAND runtime 2026-06-04:** `pytest
> tests/ui/test_public_smoke.py tests/ui/test_responsive_public.py -q -rsxX`
> → 21 passed. Усилены homepage CTA redirect, login OAuth/forgot-link, явный
> HTTP 200 и responsive no-horizontal-overflow gate.
>
> **Targeted DASHUI runtime 2026-06-04:** `pytest
> tests/ui/test_editor_smoke.py -q -rsxX` → 3 passed. Dashboard list smoke
> усилен явным HTTP 200, проверкой `presentation_id` на первой карточке,
> отсутствием 5xx и critical console errors; infinite scroll и действия
> дашборда остаются manual.
>
> **Targeted EDIT audit 2026-06-04:** на дату аудита editor UI coverage включал
> baseline: `tests/ui/test_editor_smoke.py`, `test_bug004_crosstab.py`,
> `test_editor_singletab.py`, `test_html_table_paste.py`,
> а также четыре `skip`-placeholder. Покрытие `EDIT-001..061`: 0 strict /
> 6 partial / 55 not automated; canvas-операции требуют стабильных editor
> locators. Runtime targeted set: 9 passed, 5 skipped.
>
> **Lifecycle update 2026-07-14:** четыре placeholder удалены из executable
> inventory: отсутствие автоматизации больше не считается собранным тестом.
> Web Vitals, drag-and-drop и ErrorModal ведутся как backlog/manual gaps;
> загрузка локального изображения покрыта
> `tests/ui/test_editor_content_creation.py::test_editor_uploads_local_image`.
>
> **Figma-derived AI UI update 2026-06-11:** карта состояний
> `Slider Editor Dev Copy / Editor design` (`node 27:21`) использована для
> executable gaps в `tests/ui/test_ai_contracts.py`: one-file attachment,
> filled prompt, translation language search и scope switch. Runtime:
> `pytest tests/ui/test_ai_contracts.py -q -rsxX` → 14 passed.

---

## 1. Текущее состояние проекта

### 1.1 API-тесты (реализовано)

> Сверено 2026-04-25 через `pytest --collect-only`.

| Метрика | Значение |
|---------|----------|
| Тест-файлов | 61 (`tests/test_*.py`) |
| Тест-функций | **1242** (включая параметризованные XSS/SQLi) |
| Pydantic-моделей | 9 модулей API |
| Покрытие API | ~64% чек-листа |

### 1.2 UI-тесты (текущее состояние)

> Phase 0, Phase 1 и Phase 3 реализованы на pytest-playwright; Phase 2
> реализована частично. Сверено 2026-07-14 через
> `scripts/test_inventory.py` и `pytest tests/ui --collect-only -q`.

| Метрика | Значение |
|---------|----------|
| Стек | pytest-playwright (Python), `tests/ui/` |
| Тест-файлов | 24 (`tests/ui/test_*.py`) |
| Тест-функций | **119** до параметризации |
| Собранных UI nodes | **169** |
| Поддерживаемые браузеры | Chromium, Firefox, WebKit, Edge (`--browser-channel msedge`) |
| Chrome DevTools MCP | ✅ Используется для smoke-диагностики и runtime-проверок |

### 1.3 Документация

| Документ | Статус | Последнее обновление |
|----------|--------|---------------------|
| `docs/ui/UI_Automation_Guide.md` | ✅ АКТУАЛЕН | 2026-04-06 |
| `docs/ui/Figma_Editor_Test_Cases.md` | ✅ АКТУАЛЕН — Figma-derived matrix, слои автоматизации, базовые TC | 2026-06-11 |
| `docs/ui/AI_Test_Cases.md` | ✅ АКТУАЛЕН — AI Dashboard/Editor cases | 2026-06-11 |
| `docs/ui/frontend-testability-plan.md` | ✅ АКТУАЛЕН — testability hooks для UI | 2026-06-11 |
| `docs/analysis/Frontend_Locators_Audit_2026-04-25.md` | ✅ СВЕЖИЙ — аудит локаторов фронта, root-cause BUG-004 | 2026-04-25 |
| `slider-qa-docs/docs/checklists/functional-checklist.md` | ✅ АКТУАЛЕН | 2026-06-04 |
| `slider-qa-docs/docs/checklists/regression-checklist.md` | ✅ АКТУАЛЕН | 2026-04-25 |
| `slider-qa-docs/docs/test-cases/test-cases-and-data.md` | ✅ АКТУАЛЕН | 2026-06-04 |
| `docs/Traceabilit_ Matrix_Slider_WEB.xlsx` | ⚠️ ТРЕБУЕТ ОБНОВЛЕНИЯ после Phase 3 UI | 2026-04-23 |

### 1.4 Открытые баги

| ID | Суть | Серьёзность | Статус | UI-тест? |
|----|------|------------|--------|----------|
| **BUG-001** | Нет валидации длины title >50 | Medium, P1 | ОТКРЫТ | ✅ API (xfail) |
| **BUG-004** | Краш при copy-paste между вкладками | **Critical, P0** | ОТКРЫТ | ❌ **НЕТ UI** |
| **BUG-006** | POST /team/add → 500 на email с пробелами | Medium, P2 | ОТКРЫТ | ✅ API (xfail) |

### 1.5 Закрытые баги (архив)

| ID | Суть | Статус | Когда закрыт |
|----|------|--------|-------------|
| BUG-002 | Non-string title → 502 вместо 422 | ✅ FIXED | 2026-04-03 |
| BUG-003 | PUT /user принимает пустое имя | ✅ NOT A BUG | 2026-04-03 |
| BUG-005 | GET /pay_link_creditcard → 500 без авторизации | ✅ FIXED | 2026-04-03 |

### 1.6 Окружения

| Окружение | URL | Назначение | TEST_ENV |
|-----------|-----|-----------|----------|
| **stage** | `https://staging.example.internal` | Проверка stage ветки | `stage` |
| **dev** | `https://dev.example.internal` | Релизное тестирование | `dev` |
| **prod** | `https://slider-ai.ru` | Production | `prod` |

### 1.7 Инфраструктура

| Компонент | Статус | Примечание |
|-----------|--------|-----------|
| Node.js | ✅ Требуется >= 20.19.0 | Для UI MCP runner |
| Chrome | ✅ Stable | Headless или с `--autoConnect` |
| `.mcp.json` | ✅ Настроен | Headless, viewport 1920×1080 |
| MCP инструментов | ✅ 29 штук | Навигация, взаимодействие, отладка, сеть, performance, эмуляция |
| Python | ✅ 3.12+ | API-тесты (pytest) |
| load_dotenv(override=True) | ✅ ИСПРАВЛЕНО | `.env` имеет приоритет над системными переменными |

---

## 2. Цели UI-автоматизации

### 2.1 Стратегические цели

| Цель | Метрика | Срок |
|------|---------|------|
| Покрытие критичных E2E-сценариев | 100% (8 сценариев) | Фаза 1 |
| Покрытие UI-регрессии | 80% всех UI-проверок | Фаза 2 |
| Автоматизация BUG-004 | Cross-tab copy/paste | Фаза 1 |
| Интеграция с API-тестами | Единый чек-лист | Фаза 1 |
| Performance-мониторинг | LCP, CLS, INP после каждого пуша | Фаза 2 |

### 2.2 Что НЕ автоматизируем через UI

| Тип | Почему | Чем покрываем |
|-----|--------|--------------|
| API-контракты | UI не проверяет JSON-структуру | Pydantic-модели + pytest |
| SQL-инъекции | UI не показывает бэкенд-уязвимости | `test_security_sql_injection.py` |
| XSS-пейлоады (150+) | UI-проверка каждого — избыточна | `test_security_xss.py` (pytest) |
| Rate limiting | UI не видит HTTP 429 | API-тесты |
| Таймауты сервера | UI ждёт бесконечно | API-тесты с таймаутами |
| PPTX-конвертация | polling и файловая валидация | `test_pptx_convert*.py` |

---

## 3. Архитектура UI-автотестов

### 3.1 Единая структура сценария (6 этапов)

```
┌─────────────────────────────────────────────────────────────────┐
│  ЭТАП 1: [SETUP]                                                │
│  ├── navigate_page → URL                                        │
│  └── take_screenshot → фиксация начального состояния            │
│                                                                 │
│  ЭТАП 2: [ACTION]                                               │
│  ├── fill / click / hover / drag / type / press_key             │
│  └── fill_form для форм                                         │
│                                                                 │
│  ЭТАП 3: [WAIT]                                                 │
│  ├── wait_for(navigate) — редирект                              │
│  ├── wait_for(selector) — появление элемента                    │
│  └── wait_for(load) — полная загрузка                          │
│                                                                 │
│  ЭТАП 4: [VERIFY]                                               │
│  ├── list_console_messages → нет "error"                        │
│  ├── list_network_requests → нет 5xx                            │
│  └── take_snapshot → DOM-структура                             │
│                                                                 │
│  ЭТАП 5: [SCREENSHOT]                                           │
│  └── take_screenshot → доказательство результата               │
│                                                                 │
│  ЭТАП 6: [REPORT]                                               │
│  ├── PASS / FAIL                                                │
│  ├── Детали: console errors, network errors                    │
│  └── Пути к скриншотам                                          │
└─────────────────────────────────────────────────────────────────┘
```

### 3.2 Обязательные правила (6 MUST)

| # | Правило | Описание |
|---|---------|----------|
| 1 | **Фиксация старта** | Всегда `navigate_page` + `take_screenshot` |
| 2 | **Проверка консоли** | После КАЖДОГО действия — `list_console_messages`. "error" = FAIL |
| 3 | **Проверка сети** | После форм — `list_network_requests`. 5xx = FAIL |
| 4 | **Трейсинг** | `performance_start_trace` → действие → `performance_stop_trace` → `analyze_insight` |
| 5 | **Восстановление** | После эмуляции — `emulate_cpu(off)` + `emulate_network(off)` + `resize_page(1440,900)` |
| 6 | **Финальный скриншот** | Всегда `take_screenshot` в конце |

### 3.3 Запрещённые практики (5 MUST NOT)

| ❌ Запрещено | ✅ Правильно |
|-------------|-------------|
| `evaluate_script` для кликов/ввода | MCP `click` / `fill` |
| `setTimeout` / polling | MCP `wait_for` |
| Игнорировать console errors | Любой "error" = FAIL |
| Оставлять эмуляцию | Восстановить в конце |
| PASS без проверки сети | Консоль ✅ + сеть ✅ + скриншот ✅ |

---

## 4. 13 шаблонов UI-тестов

Полные описания — в `docs/ui/UI_Automation_Guide.md` (раздел 6).

> Исторический срез 2026-04-25: 8 файлов, 37 тестов суммарно
> (32 passed-кандидата + 5 skip с reason). После lifecycle review 2026-07-14
> четыре пустых placeholder удалены; текущие строки ниже не считают gaps
> исполняемыми тестами.

| # | Шаблон | Приоритет | Статус | Тестов | BUG-связь | Файл |
|---|--------|-----------|--------|:------:|-----------|------|
| 1 | **Smoke-тест после деплоя** (публичные страницы) | 🔴 P0 | ✅ РЕАЛИЗОВАН | 8 | — | `tests/ui/test_public_smoke.py` |
| 2 | **Тест формы логина (позитивный)** | 🔴 P0 | ✅ РЕАЛИЗОВАН | 1 | — | `tests/ui/test_auth_flow.py` |
| 3 | **Тест формы логина (негативный)** | 🟡 P1 | ✅ РЕАЛИЗОВАН | 1 | — | `tests/ui/test_auth_flow.py` |
| 4 | **Тест редактора (открытие презентации)** | 🔴 P0 | ✅ РЕАЛИЗОВАН | 3 | — | `tests/ui/test_editor_smoke.py` |
| 5 | **BUG-004 — Cross-tab copy/paste** | 🔴 P0 | ⚠️ ЧАСТИЧНО (2 passed + 1 skip) | 3 | BUG-004 | `tests/ui/test_bug004_crosstab.py` |
| 6 | **Responsive-тест** (публичная часть × 3 viewport) | 🟡 P1 | ✅ РЕАЛИЗОВАН | 13 | — | `tests/ui/test_responsive_public.py` |
| 7 | **Тест производительности (Web Vitals)** | 🟡 P1 | ❌ GAP (нужен Lighthouse-job в CI) | 0 | — | canonical `AUTO-071` |
| 8 | **Тест drag-and-drop** | 🟡 P1 | ❌ GAP (нужны стабильный locator и координатный read-back) | 0 | — | canonical `AUTO-081` |
| 9 | **Тест загрузки изображений** | 🟢 P2 | ✅ РЕАЛИЗОВАН (локальный файл) | 1 | — | `tests/ui/test_editor_content_creation.py` |
| 10 | **Тест ErrorModal** | 🟡 P1 | ❌ GAP (нужен подтверждённый oracle) | 0 | — | canonical `AUTO-100` |
| 11 | **Тест copy/paste элемента (single-tab)** | 🟡 P1 | ✅ РЕАЛИЗОВАН (baseline) | 1 | BUG-004 | `tests/ui/test_editor_singletab.py` |
| 12 | **Тест группировки элементов (single-tab)** + комбо group→copy→paste | 🟢 P2 | ✅ РЕАЛИЗОВАН (baseline) | 2 | — | `tests/ui/test_editor_singletab.py` |
| 13 | **Тест вставки HTML-таблиц** | 🟢 P2 | ✅ РЕАЛИЗОВАН (baseline) | 1 | — | `tests/ui/test_html_table_paste.py` |
|   | **ИТОГО ПО ЭТИМ ШАБЛОНАМ** |   |   | **34** |   | 8 файлов |

### 4.1 Блокер: фронт не делает `data-testid`

Frontend-команда явно отказалась от глобального рефакторинга под `data-testid`
(подтверждено 2026-04-25). Детальный аудит локаторов 3 фронт-проектов (landing /
dashboard / editor), root-cause BUG-004 в `ItemStore.pasteItem` и минимальные
требования к фронту см. **`docs/analysis/Frontend_Locators_Audit_2026-04-25.md`**
(разделы 3-7).

Это означает, что для всех тестов в редакторе доступны только косвенные
селекторы (`[class*='editor']`, role/text). Из-за этого набор assert'ов сужен
до baseline:

- ✅ Можно проверить: «редактор не белеет», «нет 5xx», «нет неотфильтрованных
  console.error», «URL смонтирован», «реакт-корень видим».
- ❌ Нельзя стабильно проверить: «вставился элемент с координатами X,Y»,
  «таблица 3×3 отрисована из 9 ячеек», «модалка с конкретным title открыта»,
  «drag поменял позицию элемента на N px».

UI-007/008/010 остаются backlog/manual gaps, а не `pytest.mark.skip`; UI-009
покрыт загрузкой локального файла. Для автоматизации оставшихся gaps нужен
один из:
- `data-testid` на ключевых элементах редактора;
- debug-флаг для force-render ErrorModal в test-окружении;
- отдельный CI-job на Lighthouse / Web Vitals (не часть pytest-набора).

---

## 5. Фазы реализации

### Фаза 1: Критичные сценарии (P0) — НЕДЕЛЯ 1

**Цель:** Покрыть 5 критичных UI-сценариев, включая BUG-004.

| # | Сценарий | Шаги | Ожидаемый результат | Критерий PASS |
|---|----------|------|---------------------|---------------|
| **UI-001** | **Smoke-тест после деплоя** | | | |
| | 1. `navigate_page` → staging.example.internal | | 200 OK | |
| | 2. `take_screenshot` → "smoke_homepage" | | Скриншот сохранён | |
| | 3. `list_console_messages` | | 0 ошибок "error" | |
| | 4. `list_network_requests` | | 0 запросов 5xx | |
| | 5. `evaluate_script` → document.title | | Содержит "Slider" | |
| **UI-002** | **Тест формы логина (позитивный)** | | | |
| | 1. `navigate_page` → /auth/login | | Страница загрузилась | |
| | 2. `take_screenshot` → "login_initial" | | Форма видна | |
| | 3. `fill_form` → {email, password} | | Поля заполнены | |
| | 4. `click` → "Войти" | | Клик выполнен | |
| | 5. `wait_for` → navigate | | Редирект на /dashboard | |
| | 6. `take_screenshot` → "login_success" | | Дашборд загружен | |
| | 7. `list_console_messages` | | 0 ошибок "error" | |
| | 8. `list_network_requests` → POST /auth/login | | 200, JWT в ответе | |
| **UI-003** | **Тест формы логина (негативный)** | | | |
| | 1. `navigate_page` → /auth/login | | Страница загрузилась | |
| | 2. `fill_form` → {invalid email, wrong pass} | | Поля заполнены | |
| | 3. `click` → "Войти" | | Клик выполнен | |
| | 4. `wait_for` → selector "[role='alert']" | | Ошибка показана | |
| | 5. `take_screenshot` → "login_error" | | Сообщение об ошибере | |
| | 6. `list_console_messages` | | 0 ошибок "error" | |
| | 7. `list_network_requests` → POST /auth/login | | 401 | |
| **UI-004** | **Тест редактора (открытие презентации)** | | | |
| | 1. `navigate_page` → /dashboard (--autoConnect) | | Дашборд загружен | |
| | 2. `take_screenshot` → "dashboard_loaded" | | Список презентаций | |
| | 3. `list_console_messages` | | 0 ошибок "error" | |
| | 4. `click` → первая презентация | | Клик выполнен | |
| | 5. `wait_for` → selector "editor-canvas" | | Canvas появился | |
| | 6. `take_screenshot` → "editor_opened" | | Редактор виден | |
| | 7. `list_console_messages` | | 0 ошибок "error" | |
| | 8. `list_network_requests` → GET /presentation | | 200 | |
| **UI-005** | **BUG-004 — Cross-tab copy/paste** | | | |
| | 1. `navigate_page` → презентация 1 | | Редактор загружен | |
| | 2. `wait_for` → "editor-canvas" | | Canvas появился | |
| | 3. `take_screenshot` → "tab1_editor" | | Элементы видны | |
| | 4. `new_page` → презентация 2 | | Вторая вкладка | |
| | 5. `wait_for` → "editor-canvas" | | Canvas появился | |
| | 6. `take_screenshot` → "tab2_editor" | | Элементы видны | |
| | 7. `select_page` → 0 (вкладка 1) | | Переключено | |
| | 8. `click` → элемент | | Элемент выделен | |
| | 9. `press_key` → Control+a | | Всё выделено | |
| | 10. `press_key` → Control+c | | Скопировано | |
| | 11. `select_page` → 1 (вкладка 2) | | Переключено | |
| | 12. `press_key` → Control+v | | Вставлено | |
| | 13. `wait_for` → load (2 сек) | | Загрузка завершена | |
| | 14. `take_screenshot` → "tab2_after_paste" | | Элемент вставлен | |
| | 15. `select_page` → 0 | | Вкладка 1 | |
| | 16. `list_console_messages` → вкладка 1 | | **0 ошибок "error"** | |
| | 17. `select_page` → 1 | | Вкладка 2 | |
| | 18. `list_console_messages` → вкладка 2 | | **0 ошибок "error"** | |
| | 19. `list_network_requests` → ОБЕ вкладки | | **0 запросов 5xx** | |

**Результат Фазы 1:**
- ✅ 5 UI-тестов реализованы и прошли
- ✅ BUG-004 покрыт UI-тестом
- ✅ Smoke-тест для каждого деплоя
- ✅ Скриншоты в `.reports/screenshots/`

---

### Фаза 2: Расширенное покрытие (P1) — НЕДЕЛЯ 2-3

**Цель:** Покрыть 5 сценариев P1 (responsive, performance, drag, copy/paste, ErrorModal).

| # | Сценарий | Шаги | Ожидаемый результат | Критерий PASS |
|---|----------|------|---------------------|---------------|
| **UI-006** | **Responsive-тест** | | | |
| | 1. `navigate_page` → /dashboard | | Дашборд загружен | |
| | 2. `resize_page` → 375, 812 (mobile) | | Viewport изменён | |
| | 3. `take_screenshot` → "dashboard_mobile" | | Мобильная версия | |
| | 4. `list_console_messages` | | 0 ошибок "error" | |
| | 5. `resize_page` → 768, 1024 (tablet) | | Viewport изменён | |
| | 6. `take_screenshot` → "dashboard_tablet" | | Планшетная версия | |
| | 7. `list_console_messages` | | 0 ошибок "error" | |
| | 8. `resize_page` → 1440, 900 (desktop) | | Viewport восстановлен | |
| | 9. `take_screenshot` → "dashboard_desktop" | | Десктопная версия | |
| | 10. `list_console_messages` | | 0 ошибок "error" | |
| **UI-007** | **Тест производительности** | | | |
| | 1. `performance_start_trace` | | Трейс начат | |
| | 2. `navigate_page` → staging.example.internal | | Загрузка страницы | |
| | 3. `wait_for` → load | | Полная загрузка | |
| | 4. `performance_stop_trace` | | Трейс остановлен | |
| | 5. `performance_analyze_insight` | | LCP, CLS, INP, TBT | LCP<2.5s, CLS<0.1, INP<200ms |
| | 6. `take_screenshot` → "performance_results" | | Результаты | |
| **UI-008** | **Тест drag-and-drop** | | | |
| | 1. `navigate_page` → редактор (--autoConnect) | | Редактор загружен | |
| | 2. `wait_for` → "editor-canvas" | | Canvas появился | |
| | 3. `take_screenshot` → "before_drag" | | До перемещения | |
| | 4. `drag` → элемент → новая позиция | | Перемещён | |
| | 5. `wait_for` → load (1 сек) | | Стабилизация | |
| | 6. `take_screenshot` → "after_drag" | | После перемещения | |
| | 7. `list_console_messages` | | 0 ошибок "error" | |
| **UI-009** | **Тест загрузки изображений** | | | |
| | 1. `navigate_page` → редактор | | Редактор загружен | |
| | 2. `click` → "Добавить изображение" | | Диалог открыт | |
| | 3. `upload_file` → `data/test_image.png` | | Файл выбран | |
| | 4. `wait_for` → selector "img" | | Изображение появилось | |
| | 5. `take_screenshot` → "image_uploaded" | | Изображение на canvas | |
| | 6. `list_console_messages` | | 0 ошибок "error" | |
| | 7. `list_network_requests` → POST /upload | | 200 | |
| **UI-010** | **Тест ErrorModal (BUG-004)** | | | |
| | 1. `navigate_page` → редактор | | Редактор загружен | |
| | 2. `evaluate_script` → вызов ошибки (debug panel) | | ErrorModal появился | |
| | 3. `take_screenshot` → "error_modal" | | Модальное окно | |
| | 4. `click` → "Написать в поддержку" | | Перезапуск | |
| | 5. `wait_for` → navigate | | Редактор перезагружен | |
| | 6. `take_screenshot` → "editor_restarted" | | Редактор работает | |
| | 7. `list_console_messages` | | Ошибка поймана, не краш | |

**Результат Фазы 2:**
- ✅ 10 UI-тестов реализованы и прошли
- ✅ Responsive-тест на 3 брейкпоинтах
- ✅ Performance-мониторинг (LCP, CLS, INP, TBT)
- ✅ Drag-and-drop, upload, ErrorModal

---

### Фаза 3: Полное покрытие (P2) — НЕДЕЛЯ 4

**Цель:** Покрыть оставшиеся 3 сценария P2 + интеграция с чек-листами.

| # | Сценарий | Шаги | Ожидаемый результат |
|---|----------|------|---------------------|
| **UI-011** | **Тест copy/paste элемента** | Ctrl+C/V внутри одной вкладки, проверка консоли |
| **UI-012** | **Тест группировки элементов** | Group/ungroup + copy, проверка консоли |
| **UI-013** | **Тест вставки HTML-таблиц** | Paste таблицы, проверка стилей ячеек |

**Результат Фазы 3:**
- ✅ 13 UI-тестов реализованы и прошли
- ✅ 100% UI-сценариев из `UI_Automation_Guide.md`
- ✅ Интеграция с `slider-qa-docs/docs/checklists/functional-checklist.md`
- ✅ Обновлена `Traceabilit_ Matrix_Slider_WEB.xlsx`

---

## 6. Интеграция с API-тестами

### 6.1 Порядок выполнения при анализе пуша

```
┌──────────────────────────────────────────────────────────────────┐
│  Шаг 1: Определить затронутые модули (git diff)                  │
│         ↓                                                         │
│  Шаг 2: Запустить API-тесты (pytest)                              │
│         ├── tests/test_<модуль>.py -v --tb=line                  │
│         └── Зафиксировать: ✅ AUTO / ❌ FAIL / ⬜ SKIP            │
│         ↓                                                         │
│  Шаг 3: Для ⬜ SKIP — запустить UI-тесты (MCP)                    │
│         ├── Выбрать шаблон из 13 (UI_Automation_Guide.md)        │
│         ├── Выполнить 6 этапов: SETUP→ACTION→WAIT→VERIFY→SCREEN→ │
│         └── Зафиксировать: ✅ UI / ❌ FAIL                       │
│         ↓                                                         │
│  Шаг 4: Обновить чек-лист (.reports/push-analysis/)               │
│         ├── Итоговая сводка: AUTO / UI / FAIL                    │
│         └── Скриншоты в .reports/screenshots/                    │
│         ↓                                                         │
│  Шаг 5: Вердикт                                                   │
│         ├── Все ✅ AUTO + ✅ UI → ГОТОВО К ПУШУ                   │
│         ├── Есть ❌ FAIL → НЕ ГОТОВО (расследовать)              │
│         └── BUG-004 ⬜ → НЕ ПУШИТЬ EDITOR                        │
└──────────────────────────────────────────────────────────────────┘
```

### 6.2 Маппинг API → UI тестов

| API-модуль | API-тест | UI-тест | Когда нужен UI |
|------------|----------|---------|----------------|
| Auth | `test_auth_login_success` | UI-002 (логин позитивный) | Проверка UI формы, консоли |
| Auth | `test_auth_login_invalid` | UI-003 (логин негативный) | Проверка сообщения об ошибке |
| Dashboard | `test_get_my_presentations` | UI-004 (открытие редактора) | Проверка загрузки редактора |
| Presentation | `test_rename_*` | — | ❌ НЕ нужен (API покрывает) |
| Export | `test_presentation_export` | — | ❌ НЕ нужен (API покрывает) |
| Editor | — | UI-005 (BUG-004), UI-008, UI-011 | ✅ Только UI |
| Editor | — | UI-009 (загрузка изображений) | ✅ Только UI |
| — | — | UI-006 (responsive) | ✅ Только UI |
| — | — | UI-007 (performance) | ✅ Только UI |
| — | — | UI-010 (ErrorModal) | ✅ Только UI |

---

## 7. Хранение артефактов

| Артефакт | Путь | Формат | Пример |
|----------|------|--------|--------|
| Скриншоты | `.reports/screenshots/` | PNG | `20260406_193000_login_success_dashboard.png` |
| MCP-отчёты | `.reports/push-analysis/mcp_results_*.md` | Markdown | `mcp_results_20260406_173000.md` |
| MCP-сценарии | `.reports/push-analysis/mcp_push_*.md` | Markdown | `mcp_push_20260406_173000.md` |
| Чек-листы | `.reports/push-analysis/checklist_*.md` | Markdown | `checklist_20260406_173000.md` |
| Анализ пуша | `.reports/push-analysis/analysis_*.md` | Markdown | `analysis_20260406_173000.md` |
| Анализ пуша (тесты) | `.reports/push-analysis/test_results_*.md` | Markdown | `test_results_20260406_180000.md` |

### Правила именования скриншотов

```
<YYYYMMDD>_<HHMMSS>_<тест>_<этап>.png

Примеры:
20260406_193000_smoke_homepage.png
20260406_193500_login_initial.png
20260406_194000_bug004_tab1_editor.png
20260406_194500_dashboard_mobile.png
20260406_195000_performance_results.png
```

---

## 8. Критерии PASS/FAIL

### 8.1 Функциональные UI-тесты

| Критерий | PASS | FAIL |
|----------|------|------|
| Console errors | 0 ошибок уровня "error" | Любая ошибка "error"/"critical" |
| Network — 5xx | 0 запросов 5xx | Любой 5xx (500, 502, 503) |
| Network — 4xx | 401/403/404 допустимы | 400/422/409/413/другие |
| Navigation | Редирект произошёл, URL совпадает | Таймаут, страница не загрузилась |
| UI элементы | Видны, кликабельны | Не найдены, disabled, перекрыты |
| Формы | Данные отправлены, ответ 200 | Ошибка отправки, пустой ответ |

### 8.2 Производительность (десктоп)

| Метрика | Хорошо ✅ | Допустимо ⚠️ | FAIL ❌ |
|---------|-----------|--------------|---------|
| **LCP** | < 2.5s | < 4.0s | > 4.0s |
| **CLS** | < 0.1 | < 0.25 | > 0.25 |
| **INP** | < 200ms | < 500ms | > 500ms |
| **TBT** | < 200ms | < 600ms | > 600ms |

### 8.3 Производительность (mobile, slow 3G, 4x CPU)

| Метрика | Допустимо ⚠️ | FAIL ❌ |
|---------|--------------|---------|
| **LCP** | < 4.0s | > 6.0s |
| **CLS** | < 0.25 | > 0.25 |

---

## 9. Чек-лист готовности UI-теста

Перед тем как считать UI-тест готовым:

- [ ] Есть `navigate_page` + `take_screenshot` в начале
- [ ] После каждого действия — `list_console_messages`
- [ ] После форм — `list_network_requests`
- [ ] Есть финальный `take_screenshot`
- [ ] Нет `evaluate_script` для кликов/ввода
- [ ] Нет `setTimeout` или polling-циклов
- [ ] Эмуляция восстановлена (если использовалась)
- [ ] Проверены сетевые запросы (нет 5xx)
- [ ] Скриншоты сохранены в `.reports/screenshots/`
- [ ] Отчёт сформирован (PASS/FAIL с деталями)

---

## 10. Риски и зависимости

| Риск | Вероятность | Влияние | Митигация |
|------|------------|---------|-----------|
| API нестабилен (429, 502) | Высокая | Тесты падают | Сохранить failure evidence; при доказанном инфраструктурном blocker использовать `BLOCKED BY ENV`, не runtime skip |
| Credentials невалидны | Средняя | Все тесты FAIL | Регулярная проверка .env |
| Chrome обновился, MCP сломался | Низкая | Все UI-тесты FAIL | Обновить MCP (`npx @chrome-devtools/mcp`) |
| UI изменился, селекторы не найдены | Средняя | Тесты FAIL | Использовать описательные селекторы MCP |
| --autoConnect не работает | Средняя | Авторизованные тесты FAIL | Запустить Chrome с remote debugging |
| Editor branch не слит в stage | Высокая | Тесты на старой версии | Проверить commit editor перед тестом |

---

## 11. Быстрые команды

| Задача | Команда / действие |
|--------|----------------|
| **Запустить API smoke** | `pytest tests/test_auth.py tests/test_dashboard.py tests/test_health.py -v` |
| **Запустить все API** | `pytest tests/ -v --ignore=tests/e2e` |
| **Smoke UI** | Проверить `https://staging.example.internal`: консоль, сеть, скриншот |
| **Логин UI** | Проверить `/auth/login` с валидными данными |
| **BUG-004 UI** | Открыть 2 вкладки редактора, выполнить copy/paste, проверить консоль обеих вкладок |
| **Responsive UI** | Проверить 375×812, 768×1024, 1440×900 и сохранить скриншоты |
| **Performance UI** | Замерить LCP, CLS, INP главной страницы staging.example.internal |
| **Allure отчёт** | `allure serve ./allure-results` |
| **Проверка секретов** | `.venv/bin/python scripts/check_secrets.py --strict` |

---

## 12. Дорожная карта

```
Фаза 1 — P0, критичные                                            [ЗАКРЫТА 2026-04-25]
├── UI-001: Smoke-тест после деплоя                                ✅
├── UI-002: Логин (позитивный)                                     ✅
├── UI-003: Логин (негативный)                                     ✅
├── UI-004: Открытие редактора                                     ✅
└── UI-005: BUG-004 — Cross-tab copy/paste                         ⚠️ a/b ✅, c skip

Фаза 2 — P1, расширенные                                           [ЧАСТИЧНО]
├── UI-006: Responsive (только публичная часть)                    ✅
├── UI-007: Производительность (Web Vitals)                        ❌ gap → Lighthouse-job
├── UI-008: Drag-and-drop                                          ❌ gap → locator/read-back
├── UI-009: Загрузка локального изображения                        ✅
└── UI-010: ErrorModal                                             ❌ gap → подтверждённый oracle

Фаза 3 — P2, полное покрытие                                       [ЗАКРЫТА 2026-04-25]
├── UI-011: Copy/paste элемента (single-tab baseline)              ✅
├── UI-012: Группировка элементов (single-tab baseline)            ✅
├── UI-013: Вставка HTML-таблиц (baseline)                         ✅
└── Интеграция с QA-документацией                                  🔄 в работе

Заблокировано фронт-командой: глобальный рефакторинг под data-testid не делается.
Для UI-007/008/009/010 нужна либо инфраструктура (Lighthouse-job), либо
точечные изменения фронта (debug-флаг ErrorModal).
```

---

## 13. Связь с другими документами

| Документ | Связь |
|----------|-------|
| `docs/ui/UI_Automation_Guide.md` | Главный guide — 13 шаблонов, правила, критерии |
| `docs/Code_Analysis_Rules.md` (разделы 17-18) | Порядок проверок, UI-автотесты |
| `.reports/push-analysis/checklist_*.md` | Чек-листы с результатами AUTO/UI |
| `slider-qa-docs/docs/checklists/functional-checklist.md` | Функциональный чек-лист (311 TC) |
| `slider-qa-docs/docs/checklists/regression-checklist.md` | Smoke/Sanity проверки |
| `docs/Traceabilit_ Matrix_Slider_WEB.xlsx` | Матрица трассировки |

---

> **Создано:** 2026-04-06
> **Обновлено:** На основе полного анализа проекта (1036 API-тестов, 37 файлов, 13 UI-шаблонов)
> **Методология:** ISTQB + Working Effectively with Legacy Code (Feathers) + Chrome DevTools MCP
> **Статус:** УТВЕРЖДЁН — готов к реализации Фазы 1
