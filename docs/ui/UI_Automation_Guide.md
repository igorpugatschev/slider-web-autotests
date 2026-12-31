# UI Automation Guide — Chrome DevTools MCP

> **Назначение:** Создание UI-автотестов через Chrome DevTools MCP для проверки пользовательских сценариев Slider AI.
> **Обновлено:** 2026-04-06
> **Основа:** chrome-devtools-mcp (29 инструментов) + Puppeteer + CDP

> **MCP policy:** allowlist, режимы и conversion rule описаны в
> `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md` в отдельном репозитории `CodexCLI`.
> MCP-находка не считается покрытием без pytest/Playwright теста, documented
> manual-only сценария, blocked-by-testability evidence или rejected/noise записи.

---

## 1. Когда применять

| Ситуация | Действие |
|----------|----------|
| Проверка UI-элементов (кнопки, формы, меню) | ✅ Использовать этот guide |
| E2E-сценарии (логин → дашборд → редактор) | ✅ Использовать этот guide |
| Проверка консоли браузера на ошибки | ✅ Использовать этот guide |
| Тестирование производительности (LCP, CLS, INP) | ✅ Использовать этот guide |
| Responsive-тесты (mobile/tablet/desktop) | ✅ Использовать этот guide |
| BUG-004 (cross-tab copy/paste) | ✅ Использовать этот guide |
| Non-AI создание контента в редакторе | ✅ Использовать `tests/ui/test_editor_content_creation.py` |
| AI в Редакторе и на дашборде | UI contracts запускаются без provider-запросов; real transport: `tests/ui/test_editor_dashboard_ai_layer.py`; test cases: `docs/ui/AI_Test_Cases.md`; quality strategy: `docs/analysis/AI_Quality_Evaluation_Strategy.md` |
| Проверка API-эндпоинтов без UI | ❌ Использовать API-тесты (`pytest`) |
| Smoke-тест здоровья сервера | ❌ Использовать `test_health.py` |
| Проверка контрактов API | ❌ Использовать Pydantic-модели |

### Editor content creation

`tests/ui/test_editor_content_creation.py` покрывает non-AI creation flow.
`tests/ui/test_editor_stable_contracts.py` покрывает стабильные CSS/XPath
контракты без AI.
`tests/ui/test_ai_contracts.py` покрывает AI UI contracts без реальной
генерации. `tests/ui/test_editor_dashboard_ai_layer.py` — отдельный слой AI
transport smoke для Редактора и дашборда.

AI-инструменты внутри Редактора и на дашборде проверяются в двух слоях:

- автоматизировано в `@pytest.mark.ai`: UI/form/source contracts без
  provider-запроса и без auto-send;
- `@pytest.mark.ai_transport`: запрос отправлен, ответ backend/provider
  вернулся без ошибки, Редактор/дашборд не упал;
- quality layer: качество, релевантность и полнота AI-результата.

Качество AI-ответов не смешивать с основным UI gate. Для него нужен отдельный
quality layer: rubric, fixtures/prompts, expected dimensions, thresholds и
решение, кто является oracle — человек, evaluator-модель или product rules.

Основной AI-функционал, который относится к quality layer:

- создание структуры презентации по запросу на дашборде и в Редакторе;
- редактирование/утверждение структуры и генерация презентации на выбранном
  шаблоне;
- генерация слайдов с текстом, графикой, таблицами и диаграммами с учетом
  выбранного макета слайда;
- создание одного слайда по запросу пользователя в Редакторе;
- генерация текста, генерация изображения, рерайт текста;
- перевод текста, слайда или всей презентации на язык из меню Редактора;
- входные данные: prompt плюс опциональный источник в виде текста, `doc` или
  `pptx`.

Принятая стратегия: использовать `meshkovQA/Eval-ai-library` как основную
базу/reference для собственного Slider AI quality runner, но не как готовое
plug-and-play решение. Дополнительные инструменты подключаются по роли:
DeepEval для быстрых pytest-friendly evals, Langfuse для self-hosted tracing,
Ragas для RAG/retrieval сценариев, Evidently AI для мониторинга трендов,
LangSmith как managed/BYOC observability option.

Текущий автоматизированный слой:

- disposable-презентация создаётся через API и удаляется после теста;
- проверяются меню `text`, `media`, `shape`, `table`, `chart`, `3d`;
- выполняется создание текста, таблицы, диаграммы, фигуры и загрузка маленького
  локального изображения;
- проверяются CSS/XPath контракты `#editorLayer #board`,
  `[data-modal-type]`, `[data-testid]`, XPath `menu_item`, grids таблиц/фигур,
  `chart-button`;
- после каждого действия проверяется, что Редактор не стал пустой страницей,
  нет 5xx и нет critical `console.error`.
- Радиус углов локального видео покрыт отдельным regular regression:
  `tests/ui/test_editor_video_radius.py` загружает локальный MP4
  (`UI_VIDEO_FIXTURE_PATH` или системный macOS fixture), применяет
  `Радиус углов` и проверяет controls/fullscreen.

Strict read-back содержимого, drag/resize/rotate, save/autosave, export,
3D и pixel-level визуальная корректность требуют стабильных локаторов
рабочей области/элементов или отдельного test-stand-only debug/API oracle.

---

## 2. Структура UI-автотеста

Каждый UI-тест следует **единой последовательности из 6 этапов**:

```
┌─────────────────────────────────────────────────────────┐
│  1. [SETUP]      navigate_page + take_screenshot        │
│  2. [ACTION]     fill / click / hover / drag / type     │
│  3. [WAIT]       wait_for(navigate | selector | load)   │
│  4. [VERIFY]     list_console_messages                  │
│                  list_network_requests                  │
│                  take_snapshot                           │
│  5. [SCREENSHOT] take_screenshot (доказательство)       │
│  6. [REPORT]     PASS / FAIL с деталями                 │
└─────────────────────────────────────────────────────────┘
```

---

## 3. Обязательные правила (MUST)

### Правило 1: Фиксация начального состояния

**ВСЕГДА** начинай тест с `navigate_page` + `take_screenshot`.

```
1. navigate_page → https://staging.example.internal/auth/login
2. take_screenshot → "login_page_initial"
```

**Зачем:** Фиксирует отправную точку. Без скриншота невозможно доказать, что тест стартовал корректно.

### Правило 2: Проверка консоли после КАЖДОГО действия

**После** каждого `fill`, `click`, `wait_for` — вызывай `list_console_messages`.

```
3. fill → { email: "...", password: "..." }
4. click → "Войти"
5. wait_for → navigate
6. list_console_messages → ПРОВЕРИТЬ: нет ли ошибок уровня "error"
```

**Зачем:** UI может выглядеть нормально, но в консоли могут быть критические ошибки (React crash, JS exceptions, Promise rejections). Любая ошибка уровня `"error"` или `"critical"` = **FAIL**.

### Правило 3: Проверка сетевых запросов после форм

**После** отправки форм — вызывай `list_network_requests`.

```
7. list_network_requests → найти POST /api/v1/auth/login
8. get_network_request(id) → проверить статус 200, тело ответа
```

**Зачем:** UI может показать успех, но сервер вернул 500 или неправильный JSON.

### Правило 4: Трейсинг производительности

Для тестов производительности **обязательна** полная последовательность:

```
performance_start_trace → [действие] → performance_stop_trace → performance_analyze_insight
```

**Запрещено** вызывать `performance_analyze_insight` без `performance_start_trace`.

### Правило 5: Восстановление после эмуляции

После `emulate_cpu` или `emulate_network` **обязательно** восстановить:

```
emulate_cpu → off
emulate_network → off
resize_page → 1440, 900
```

**Зачем:** Иначе следующий тест запустится в неправильных условиях.

### Правило 6: Финальный скриншот

**Всегда** делай `take_screenshot` в конце теста — как доказательство результата.

```
take_screenshot → "test_result_final"
```

---

## 4. Запрещённые практики (MUST NOT)

### ❌ Запрещено: Использовать `evaluate_script` для кликов/ввода

```
// ПЛОХО — ручной клик через JS
evaluate_script → "document.querySelector('button').click()"

// ХОРОШО — нативный MCP клик
click → "Кнопка Войти"
```

**Почему:** `evaluate_script` обходит реальные события браузера (pointer events, focus, blur). Результат не отражает реальное поведение пользователя.

### ❌ Запрещено: Писать polling-циклы

```
// ПЛОХО — ручной polling
evaluate_script → "setInterval(() => { ... }, 1000)"

// ХОРОШО — нативный wait_for
wait_for → selector, ".dashboard-content"
```

**Почему:** Puppeteer уже знает о DOM-мутация и ждёт автоматически. `wait_for` надёжнее.

### ❌ Запрещено: Игнорировать console errors

```
list_console_messages → ["Error: Cannot read property 'x' of undefined"]
// ПЛОХО — проигнорировать и продолжить
// ХОРОШО — зафиксировать FAIL и остановить тест
```

**Почему:** Console error = приложение сломалось, даже если UI выглядит нормально.

### ❌ Запрещено: Оставлять эмуляцию включённой

```
emulate_cpu → 4x
// ... тест ...
// ПЛОХО — забыть восстановить
// ХОРОШО — emulate_cpu → off в конце теста
```

### ❌ Запрещено: Считать тест пройденным без проверки сети

```
// ПЛОХО — только скриншот
take_screenshot → PASS ❌

// ХОРОШО — скриншот + консоль + сеть
list_console_messages → ✅ чисто
list_network_requests → ✅ нет 5xx
take_screenshot → ✅ PASS
```

---

## 5. Критерии PASS/FAIL

### 5.1 Функциональные тесты

| Критерий | PASS | FAIL |
|----------|------|------|
| Console errors | Нет ошибок уровня "error" | Любая ошибка "error" / "critical" |
| Network — 5xx | Нет 5xx-ответов | Любой 5xx (500, 502, 503) |
| Network — 4xx | 401/403/404 допустимы (неавторизованный доступ) | 400/422/409/413/другие |
| Navigation | Редирект произошёл, URL совпадает | Таймаут, страница не загрузилась |
| UI элементы | Видны, кликабельны | Не найдены, disabled, перекрыты |
| Формы | Данные отправлены, ответ 200 | Ошибка отправки, пустой ответ |

### 5.2 Производительность (десктоп)

| Метрика | Хорошо ✅ | Допустимо ⚠️ | FAIL ❌ |
|---------|-----------|--------------|---------|
| **LCP** (Largest Contentful Paint) | < 2.5s | < 4.0s | > 4.0s |
| **CLS** (Cumulative Layout Shift) | < 0.1 | < 0.25 | > 0.25 |
| **INP** (Interaction to Next Paint) | < 200ms | < 500ms | > 500ms |
| **TBT** (Total Blocking Time) | < 200ms | < 600ms | > 600ms |

### 5.3 Производительность (mobile, slow 3G, 4x CPU)

| Метрика | Допустимо ⚠️ | FAIL ❌ |
|---------|--------------|---------|
| **LCP** | < 4.0s | > 6.0s |
| **CLS** | < 0.25 | > 0.25 |

### 5.4 Сетевые запросы

| Метрика | PASS | FAIL |
|---------|------|------|
| 5xx-ответы | 0 | Любой |
| Запросы > 5 сек | 0 | Любой (WARN) |
| Запросы > 10 сек | 0 | Любой (FAIL) |

---

## 6. Шаблоны тест-сценариев

### 6.1 Smoke-тест после деплоя

```
ЦЕЛЬ: Проверить базовую работоспособность сервера
СЕРВЕР: https://staging.example.internal

Шаги:
1. navigate_page → https://staging.example.internal
2. take_screenshot → "smoke_homepage"
3. list_console_messages → нет "error"
4. list_network_requests → нет 5xx
5. evaluate_script → document.title
6. PASS/FAIL: заголовок содержит "Slider AI", нет ошибок
```

### 6.2 Тест формы логина (позитивный)

```
ЦЕЛЬ: Авторизация валидными данными
СЕРВЕР: https://staging.example.internal/auth/login
КРЕДЫ: из .env (VALID_EMAIL, VALID_PASSWORD)

Шаги:
1. navigate_page → https://staging.example.internal/auth/login
2. take_screenshot → "login_initial"
3. fill_form → { email: "...", password: "..." }
4. click → "Войти"
5. wait_for → navigate (редирект на /dashboard)
6. take_screenshot → "login_success_dashboard"
7. list_console_messages → нет "error"
8. list_network_requests → POST /api/v1/auth/login → 200
9. PASS/FAIL: дашборд загружен, нет ошибок
```

### 6.3 Тест формы логина (негативный)

```
ЦЕЛЬ: Авторизация невалидными данными
СЕРВЕР: https://staging.example.internal/auth/login

Шаги:
1. navigate_page → https://staging.example.internal/auth/login
2. fill_form → { email: "invalid@invalid.com", password: "wrong" }
3. click → "Войти"
4. wait_for → selector, "[role='alert']" (сообщение об ошибке)
5. take_screenshot → "login_error"
6. list_console_messages → нет "error" (ожидаемо)
7. list_network_requests → POST /api/v1/auth/login → 401
8. PASS/FAIL: ошибка показана, нет крашей
```

### 6.4 Тест редактора (открытие презентации)

```
ЦЕЛЬ: Открыть редактор презентации
СЕРВЕР: https://staging.example.internal/dashboard
ПРЕД-УСЛОВИЕ: Авторизован (через --autoConnect)

Шаги:
1. navigate_page → https://staging.example.internal/dashboard
2. take_screenshot → "dashboard_loaded"
3. list_console_messages → нет "error"
4. click → первая презентация в списке
5. wait_for → selector, "[data-testid='editor-canvas']" или " SideEditMenu"
6. take_screenshot → "editor_opened"
7. list_console_messages → нет "error"
8. list_network_requests → GET /api/v1/presentation/* → 200
9. PASS/FAIL: редактор загружен, canvas виден
```

### 6.5 BUG-004 — Cross-tab copy/paste

```
ЦЕЛЬ: Проверить краш при copy/paste между вкладками
СЕРВЕР: https://staging.example.internal
ПРЕД-УСЛОВИЕ: Авторизован, есть 2 презентации

Шаги:
1. navigate_page → презентация 1
2. wait_for → selector, "[data-testid='editor-canvas']"
3. take_screenshot → "tab1_editor"
4. new_page → презентация 2
5. wait_for → selector, "[data-testid='editor-canvas']"
6. take_screenshot → "tab2_editor"
7. select_page → 0 (вкладка 1)
8. click → элемент на canvas
9. press_key → Control+a (выделить всё)
10. press_key → Control+c (копировать)
11. select_page → 1 (вкладка 2)
12. press_key → Control+v (вставить)
13. wait_for → load (2 сек)
14. take_screenshot → "tab2_after_paste"
15. list_console_messages → вкладка 1: нет "error"
16. list_console_messages → вкладка 2: нет "error"
17. select_page → 0
18. list_console_messages → вкладка 1: нет "error"
19. PASS/FAIL: обе вкладки живы, нет крашей
```

### 6.6 Responsive-тест

```
ЦЕЛЬ: Проверить адаптивность на 3 брейкпоинтах
СЕРВЕР: https://staging.example.internal/dashboard

Шаги:
1. navigate_page → https://staging.example.internal/dashboard
2. resize_page → 375, 812 (mobile)
3. take_screenshot → "dashboard_mobile"
4. list_console_messages → нет "error"
5. resize_page → 768, 1024 (tablet)
6. take_screenshot → "dashboard_tablet"
7. list_console_messages → нет "error"
8. resize_page → 1440, 900 (desktop)
9. take_screenshot → "dashboard_desktop"
10. list_console_messages → нет "error"
11. PASS/FAIL: на всех брейкпоинтах нет ошибок
```

### 6.7 Тест производительности

```
ЦЕЛЬ: Замерить LCP, CLS, INP главной страницы
СЕРВЕР: https://staging.example.internal

Шаги:
1. performance_start_trace
2. navigate_page → https://staging.example.internal
3. wait_for → load
4. performance_stop_trace
5. performance_analyze_insight → получить LCP, CLS, INP, TBT
6. take_screenshot → "performance_results"
7. PASS/FAIL: LCP < 2.5s, CLS < 0.1, INP < 200ms
```

### 6.8 Тест drag-and-drop

```
ЦЕЛЬ: Переместить элемент на слайде
СЕРВЕР: редактор презентации
ПРЕД-УСЛОВИЕ: Авторизован, редактор открыт

Шаги:
1. take_screenshot → "before_drag"
2. drag → "[data-testid='text-box-1']" → "[data-testid='slide-canvas-top']"
3. wait_for → load (1 сек)
4. take_screenshot → "after_drag"
5. list_console_messages → нет "error"
6. PASS/FAIL: элемент перемещён, нет ошибок
```

---

## 7. Интеграция с API-тестами

### 7.1 Порядок выполнения

```
1. ЗАПУСТИТЬ API-ТЕСТЫ (pytest):
   .venv/bin/python -m pytest tests/test_<модуль>.py -v --tb=line

2. ЗАФИКСИРОВАТЬ результаты:
   - ✅ AUTO — API-тест прошёл
   - ❌ FAIL — API-тест упал (расследовать!)
   - ⬜ SKIP — API-теста нет

3. ДЛЯ ⬜ SKIP — запустить UI-тест через MCP:
   - Навигация → действие → верификация → скриншот

4. ОБНОВИТЬ чек-лист:
   - ✅ AUTO (pytest) — прошло API-тест
   - ✅ UI (MCP) — прошло UI-тест
   - ❌ FAIL — упало
```

### 7.2 Когда UI-тест НЕ нужен

| API-тест | UI-тест | Почему |
|----------|---------|--------|
| `test_auth_login_success` | ❌ НЕ нужен | API уже проверяет контракт |
| `test_get_my_presentations` | ❌ НЕ нужен | API проверяет список |
| `test_health_check` | ❌ НЕ нужен | Health — чисто API |
| Переименование презентации | ⚠️ Нужен если проверяем UI редактора | API проверяет бэкенд, UI — фронтенд |
| Drag-and-drop элемента | ✅ Нужен | Только UI может проверить |
| BUG-004 (cross-tab) | ✅ Нужен | Только UI может проверить |

---

## 8. Конфигурация окружения

### 8.1 Требования

| Компонент | Версия | Проверка |
|-----------|--------|----------|
| Node.js | >= 20.19.0 | `node --version` |
| Chrome | Stable (текущая) | `chrome://version` |
| chrome-devtools-mcp | Latest (npx) | `npx @chrome-devtools/mcp --version` |

### 8.2 Подключение к браузеру

**Вариант A: --autoConnect (рекомендуется для авторизованных тестов)**

```bash
# 1. Запустить Chrome с remote debugging
# Chrome 144+: chrome://inspect/#remote-debugging → включить

# 2. Chrome DevTools MCP подключается к живой сессии
# Преимущество: сессия уже авторизована
```

**Вариант B: Изолированный режим (для негативных тестов)**

```bash
# Chrome DevTools MCP запускает изолированный headless Chrome
# Преимущество: чистое состояние, воспроизводимо
```

### 8.3 Переменные окружения

| Переменная | Значение | Описание |
|-----------|----------|----------|
| `TEST_ENV` | `stage` или `dev` | Целевое окружение |
| `BASE_URL` | из `.env` | URL сервера (приоритет .env над системными) |
| `VALID_EMAIL` | из `.env` | Email для авторизации |
| `VALID_PASSWORD` | из `.env` | Пароль для авторизации |

---

## 9. Формат отчёта

После выполнения каждого UI-теста фиксируйте отчёт:

```markdown
## UI-тест: <название сценария>

| Этап | Действие | Результат | Статус |
|------|----------|-----------|--------|
| SETUP | navigate_page → ... | 200 OK | ✅ |
| SETUP | take_screenshot | сохранён | ✅ |
| ACTION | fill_form | заполнено | ✅ |
| ACTION | click → "Войти" | клик выполнен | ✅ |
| WAIT | wait_for → navigate | редирект на /dashboard | ✅ |
| VERIFY | list_console_messages | 0 ошибок | ✅ |
| VERIFY | list_network_requests | POST /login → 200 | ✅ |
| SCREENSHOT | take_screenshot | сохранён | ✅ |

**Итог:** ✅ PASS / ❌ FAIL

**Детали:**
- Console errors: 0
- Network errors: 0
- Скриншоты: `.reports/screenshots/<timestamp>_*.png`
```

---

## 10. Хранение артефактов

| Артефакт | Путь | Формат |
|----------|------|--------|
| Скриншоты | `.reports/screenshots/` | PNG |
| MCP-сценарии | `.reports/push-analysis/mcp_push_*.md` | Markdown |
| MCP-результаты | `.reports/push-analysis/mcp_results_*.md` | Markdown |
| Отчёты | `.reports/screenshots/` | HTML/Markdown |

### Именование скриншотов

```
<дата>_<время>_<тест>_<этап>.png
Пример: 20260406_193000_login_success_dashboard.png
```

---

## 11. Чек-лист готовности UI-теста

Перед тем как считать UI-тест готовым, проверь:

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

## 12. Связь с другими документами

| Документ | Связь |
|----------|-------|
| `docs/Code_Analysis_Rules.md` — раздел 17 | Порядок проверок при анализе пуша |
| `.reports/push-analysis/checklist_*.md` | Чек-листы с результатами AUTO/UI |

---

## 13. Быстрые команды

| Задача | Что выполнить |
|--------|-------------|
| Smoke-тест | Проверить `https://staging.example.internal`: консоль, сеть, скриншот |
| Логин | Проверить `/auth/login` с валидными данными |
| Редактор | Открыть редактор первой презентации, проверить консоль и сеть |
| BUG-004 | Открыть 2 вкладки редактора, скопировать элемент из 1 во 2, проверить консоль обеих вкладок |
| Responsive | Проверить дашборд на 375×812, 768×1024, 1440×900 и сохранить скриншоты |
| Performance | Замерить LCP, CLS, INP главной страницы staging.example.internal |

---

> **Создано:** 2026-04-06
> **Основа:** chrome-devtools-mcp v1.0, 29 инструментов, Puppeteer + CDP
