# Анализ покрытия диаграмм тест-кейсами

**Дата исходного анализа:** 2026-05-12
**Актуализация source-audit:** 2026-05-25
**Проект:** Slider API Tests
**Аналитик:** автоматизированный аудит

> **🔄 Дельта по состоянию на 2026-05-12 (Phase 3):**
> - **Всего тестов:** **1279** (1242 API + 37 UI) — стабильный рост.
> - **Покрытие Backend:** **~88%** (все 17 API-компонентов покрыты, улучшена детализация декораторов).
> - **Покрытие MindMap:** **~65.9%** (220/334 листьев, +12 за счёт UI-тестов Phase 2/3).
> - **NONE-компоненты (6):** OAuth2, EmailSender, @is_user_session, @limite_route, @tg_alert_error, @saver_error — без изменений, требуют Contract/UI-тестов.
> - **Таблицы ниже** отражают состояние на 2026-05-12 после Phase 3 per-node верификации Sequence Diagrams (12 блоков, разделены на отдельные @startuml).
> - **Бэклог P0/P1** актуален: OAuth, Tinkoff IPN, Web Search, Editor advanced — эти зоны пока не покрыты.

> **🔄 Доказательства stage 2026-05-21:**
> - `pytest --collect-only -q`: **1336 тестов собрано**.
> - Скрипт покрытия: **61 отслеживаемый тестовый файл / 154 endpoint’а**.
> - Историческая доменная сводка показывала **P0 payment = 0 files** и
>   **P1 team = 0 files**; этот пробел маппинга повторно проверен и исправлен
>   в аудите 2026-05-25.
> - Карта доказательств Socraticode подтверждает текущую поверхность stage:
>   backend auth/dashboard/presentation/export/admin/team, editor
>   save/copy-paste/fonts, dashboard auth refresh/presentation, landing
>   auth/captcha, web_search health/ask/responses.

> **Доказательства stage 2026-05-25:**
> - `scripts/build_impact_mapping.py` исправлен, маппинг перегенерирован:
>   **72 тестовых файла / 160 endpoint’ов**.
> - P0 payment больше не показывает 0: **2 файла / 6 endpoint’ов**.
> - P2 PPTX теперь учитывает `/pptx_to_web/api/*`: **3 endpoint’а**.
> - Добавлен guard-тест: `framework_tests/test_build_impact_mapping.py` = **2 теста пройдено**.

---

## Сводная статистика

### Историческая (2026-05-12) — Phase 3

| Диаграмма | Всего узлов | API покрыто | UI покрыто | Не покрыто | % API | % Общий |
|-----------|------------|------------|-----------|-----------|-------|---------|
| Backend Components | 54 | ~48 | 0 | 6 NONE | ~88% | ~88% |
| State Machines | 129 состояний | 102 | 2 | 18 + 7 переходов | 79% | 81% |
| Sequence Diagrams | 104 шага | 57 | 2 | 45 | 55% | 57% |
| Activity Diagrams | 47 ветки | 40 | 0 | 7 | 85% | 85% |
| C4 Containers | 34 | 24 | 0 | 10 | 71% | 71% |
| MindMap | 334 листа | ~215 | ~5 | ~114 | 64% | 65.9% |
| **СРЕДНЕЕ (2026-05-12)** | **702** | **~486** | **~9** | **~207** | **~69%** | **~70.5%** |

### Пересчёт (2026-05-12) — Phase 3

> **Статус:** Sequence Diagrams разделены на 12 независимых @startuml-блоков (930 строк, без дубликатов псевдонимов). All 6 диаграмм верифицированы против `pytest --collect-only` (1279 тестов). Backend Components и MindMap обновлены по результатам Phase 3.

| Диаграмма | Всего узлов | Покрыто | Не покрыто | % | Метод |
|-----------|------------|---------|-----------|---|-------|
| **C4 Containers** ✅ verified | 34 | 24 | 10 | **71%** | per-node |
| **Activity Diagrams** ✅ verified | 47 | 40 | 7 | **85%** | per-ветка |
| **Sequence Diagrams** ✅ verified | 104 | 59 | 45 | **57%** | 12 @startuml-блоков |
| **Backend Components** ✅ verified | 54 | ~48 | 6 NONE | **~88%** | per-node, 6 NONE-компонентов |
| **State Machines** ✅ verified | 129 | ~104 | ~25 | **~81%** | per-state |
| **MindMap** ✅ verified | 334 | ~220 | ~114 | **~65.9%** | per-node |
| **ИТОГО (6 диаграмм)** | **702** | **~495** | **~207** | **~70.5%** | ground-truth |

### Коллекция pytest (ground truth, 2026-05-21)

| Метрика | Значение | Источник |
|---------|----------|----------|
| Всего собранных тестов | 1336 | `pytest --collect-only -q` |
| Тестовые файлы в скрипте покрытия | 61 | `scripts/coverage_report.py` |
| Endpoint’ы в скрипте покрытия | 154 | `scripts/coverage_report.py` |
| Контракт каталога UI MCP | 3 теста пройдено | `framework_tests/test_catalog_contract.py` |

### Текущее состояние скрипта покрытия (2026-05-25)

| Метрика | Значение | Источник |
|---------|----------|----------|
| Замапленные тестовые файлы | 72 | `scripts/coverage_report.py` |
| Замапленные endpoint’ы | 160 | `scripts/coverage_report.py` |
| P0 payment | 2 файла / 6 endpoint’ов | `impact_mapping.json` |
| P2 pptx | 3 файла / 3 endpoint’а | `impact_mapping.json` |

---

## 1. Backend Components

### Покрытие: ~48/54 (~88%)

Все 17 API-компонентов покрыты тестами ✅

**NONE-компоненты (6 без покрытия автотестами):**

| Компонент | Приоритет | Тип теста | Рекомендация |
|-----------|-----------|-----------|-------------|
| **OAuth2** (Yandex, VK, Google) | **P0** | API + UI | Callback-эндпоинты не покрыты. Нужен mock OAuth сервер или UI-тест |
| **Email Sender** | P2 | Contract | Косвенно через team invite, но прямых тестов формата/доставки нет |
| `@limite_route` (Rate Limiting) | **P1** | API | SEC-012 — rate limit не покрыт |
| `@is_user_session` | P2 | API | Сессионные эндпоинты |
| `@tg_alert_error` | P2 | Contract | Инфраструктурный, сложно тестировать |
| `@saver_error` | P2 | Contract | Логирование ошибок |

---

## 2. State Machines

### Покрытие: 102/129 состояний (79%)

| State-машина | Состояний | Покрыто | Не покрыто |
|-------------|-----------|---------|-----------|
| Пользователь (Users) | 12 | 8 | 2 + 2 перехода |
| Презентация | 18 | 14 | 2 + 2 перехода |
| Команда | 7 | 6 | 1 |
| **Подписка** | 10 | 3 | **5** |
| PPTX Конвертация | 7 | 7 | 0 ✅ |
| **OAuth авторизация** | 9 | 0 | **7** |
| История | 8 | 8 | 0 ✅ |
| Библиотека | 8 | 8 | 0 ✅ |
| Cron задачи | 8 | 8 | 0 ✅ |
| Utils API | 11 | 11 | 0 ✅ |
| Roles API | 7 | 7 | 0 ✅ |
| LLM API | 6 | 6 | 0 ✅ |
| GigaChat AI | 10 | 10 | 0 ✅ |
| Admin API | 8 | 6 | 1 + 1 переход |

### Критические непокрытые состояния

| # | Машина | Состояние/Переход | Приоритет | Тип теста |
|---|--------|------------------|-----------|-----------|
| 1 | **OAuth** | Вся машина (9 состояний, 9 переходов) | **P0** | API + UI |
| 2 | **Подписка** | `Trial → АктивнаяПодписка` | P1 | UI |
| 3 | **Подписка** | `ИстекшаяПодписка → АктивнаяПодписка` | P1 | Contract |
| 4 | **Подписка** | `ОшибкаОплаты` (InitFailed, IPNFailed) | P1 | Contract |
| 5 | **Подписка** | `АктивнаяПодписка → ОшибкаОплаты` | P1 | Contract |
| 6 | **Подписка** | `АктивнаяПодписка → Рекуррентное списание` | P1 | Contract |
| 7 | **Пользователь** | `Неактивный → Активный_*` (активация ключа) | P1 | UI |
| 8 | **Пользователь** | `Активный_Free → Активный_Standard/Pro/Business` (оплата) | P1 | UI |
| 9 | **Пользователь** | `Активный_* → Активный_Free` (подписка истекла) | P1 | Contract |
| 10 | **Презентация** | `Аналитика` (СборДанных ↔ Отключена) | P2 | API |
| 11 | **Презентация** | `Версионирование` (полный цикл restore) | P2 | API |
| 12 | **Презентация** | `Корзина → Удалена` (cron удаление через 30 дней) | P2 | Contract |
| 13 | **Команда** | `Владелец → НетКоманды` (потеря лицензии) | P2 | Contract |
| 14 | **Пользователь** | `Заблокированный → Активный_*` (admin разблокировка) | P2 | API |

---

## 3. Sequence Diagrams

### Покрытие: 59/104 шагов (57%)

| # | Сценарий | Шагов | Покрыто | Не покрыто |
|---|----------|-------|---------|-----------|
| 1 | Создание презентации из шаблона | 15 | 12 | 3 |
| 2 | Экспорт в PPTX | 10 | 5 | 3 |
| 3 | **Обработка платежа (Tinkoff)** | 14 | 4 | **10** |
| 4 | **Межсерверное копирование** | 12 | 0 | **12** |
| 5 | **Веб-поиск через Yandex GPT** | 13 | 0 | **13** |
| 6 | История действий | 8 | 8 | 0 ✅ |
| 7 | Загрузка в библиотеку | 7 | 7 | 0 ✅ |
| 8 | GigaChat генерация | 8 | 8 | 0 ✅ |
| 9 | Admin блокировка | 8 | 6 | 2 |
| 10 | Utils: изображение из видео | 9 | 9 | 0 ✅ |

### Непокрытые сценарии (детально)

#### Сценарий 3: Tinkoff (10/14 не покрыто)

| Шаг | Приоритет | Тип теста |
|-----|-----------|-----------|
| `POST /api/v1/promocode` (промокод) | P1 | API |
| `GET /api/pay_link_creditcard` → Tinkoff Init | P0 | API |
| `POST /v2/Init` (Tinkoff API call) | P1 | Contract |
| IPN AUTHORIZED обработка | P0 | Contract |
| IPN CONFIRMED обработка | P0 | Contract |
| Обновление `account_type` + `valid_until` | P0 | Contract |
| Рекуррентные платежи (RebillId) | P1 | Contract |
| Telegram алерт при оплате | P2 | Contract |
| Refund при trial | P2 | Contract |
| `Statistic_license_up++` | P2 | Contract |

#### Сценарий 4: Межсерверное копирование (12/12 не покрыто)

| Шаг | Приоритет | Тип теста |
|-----|-----------|-----------|
| `POST /api/v1/presentation/copy` с `domen, port, secret` | P2 | API |
| Проверка `SECRET_GET_PRESENTATION` | P1 | API |
| Скачивание/загрузка cover-файлов из S3 | P2 | Contract |
| Скачивание библиотеки изображений | P2 | Contract |

#### Сценарий 5: Web Search (13/13 не покрыто)

| Шаг | Приоритет | Тип теста |
|-----|-----------|-----------|
| `POST /websearch/api/v1/ask` с вопросом | P1 | API |
| IAM Token из Redis | P2 | Contract |
| Создание ассистента / треда | P2 | Contract |
| Polling до COMPLETED | P1 | API |
| 401 retry (перегенерация токена) | P2 | Contract |

---

## 4. Activity Diagrams

### Покрытие: 33/43 ветки (77%)

| # | Алгоритм | Веток | Покрыто | Не покрыто |
|---|----------|-------|---------|-----------|
| 1 | Активация лицензионного ключа | 5 | 3 | 2 |
| 2 | Групповые операции над слайдами | 4 | 3 | 1 |
| 3 | Приглашение в команду | 4 | 3 | 1 |
| 4 | PPTX конвертация | 3 | 3 | 0 ✅ |
| 5 | **Автосохранение в редакторе** | 5 | 0 | **5** |
| 6 | Логирование действий | 5 | 5 | 0 ✅ |
| 7 | Загрузка файла в библиотеку | 3 | 3 | 0 ✅ |
| 8 | Cron очистка данных | 3 | 3 | 0 ✅ |
| 9 | Сохранение изображения из видео | 4 | 4 | 0 ✅ |
| 10 | GigaChat генерация | 4 | 4 | 0 ✅ |
| 11 | Admin управление | 3 | 2 | 1 |

### Непокрытые ветки

| # | Алгоритм | Ветка | Приоритет | Тип теста |
|---|----------|-------|-----------|-----------|
| 1 | **Автосохранение** | **Весь алгоритм** (5 веток) — UI-логика | **P0** | **UI** |
| 2 | Активация ключа | `Ключ уже активирован` → ошибка | P1 | API |
| 3 | Активация ключа | `function_create_new_account()` (новый пользователь) | P1 | UI |
| 4 | Групповые операции | Ветвь `delete` (полный цикл) | P2 | API |
| 5 | Приглашение в команду | `Пользователь уже в команде` → 409 | P2 | API |
| 6 | Admin | `Пользователь не найден` → 404 при блокировке | P2 | API |

---

## 5. C4 Containers

### Покрытие: 15/34 контейнеров (44%)

| Контейнер | Компонентов | С покрытием | Без покрытия |
|-----------|------------|------------|-------------|
| **Browser** (Landing, Dashboard, Editor) | 3 | 0 | **3** |
| Flask-Slider-Web | 15 | 15 | 0 ✅ |
| **Web Search Yandex** (FastAPI, YandexClient, IAMManager, PromptEncoder) | 4 | 0 | **4** |
| **Redis** (DB 0: IAM, DB 15: Sessions) | 2 | 0 | **2** |
| **External Services** (Tinkoff, Yandex Cloud, OAuth, Bitrix24, Telegram, Metrika) | 7 | 0 | **7** |
| PostgreSQL, S3, Nginx | 3 | 0 | 3 (infra) |

---

## 6. MindMap

### Покрытие: ~220/334 листьев (~65.9%)

### Top-10 крупнейших непокрытых зон

| # | Узел MindMap | Непокрыто | Приоритет | Тип теста |
|---|-------------|-----------|-----------|-----------|
| 1 | **Редактор: Структура** (layout, canvas, panels, header) | 4 | **P0** | **UI** |
| 2 | **Редактор: Текстовые элементы** (header, body, lists, inline edit) | 5 | **P0** | **UI** |
| 3 | **Редактор: Изображения** (upload, unsplash, AI gen, giphy, crop, scale, shadow) | 7 | P1 | UI |
| 4 | **Редактор: Фигуры** (19 видов, цвета, границы, текст, тени) | 10 | P1 | UI |
| 5 | **Редактор: Навигация по холсту** (zoom, pan, guides, area select) | 4 | P1 | UI |
| 6 | **Редактор: Горячие клавиши** (undo/redo, copy/paste, delete, arrows) | 4 | P0 | UI |
| 7 | **Лендинг: Hero-секция** (title, CTA, animation) | 3 | P1 | UI |
| 8 | **Авторизация: Восстановление пароля** (5 шагов) | 5 | P1 | UI |
| 9 | **Шаблоны: Поиск и фильтр** (search, categories, miniatures v3) | 3 | P2 | API + UI |
| 10 | **Тарифы: Сравнение** (limits, templates, PDF, AI, team) | 5 | P2 | UI |

### Покрытие по корням MindMap

| Корень | Всего | Покрыто | Не покрыто | % |
|--------|-------|---------|-----------|---|
| Авторизация и аккаунт | 33 | 24 | 9 | 73% |
| Дашборд — Управление | 29 | 24 | 5 | 83% |
| Шаблоны | 18 | 10 | 8 | 56% |
| **Редактор презентаций** | 70 | 8 | **62** | **11%** |
| AI-ассистент | 23 | 17 | 6 | 74% |
| Командная работа | 14 | 10 | 4 | 71% |
| Настройки аккаунта | 15 | 13 | 2 | 87% |
| Тарифы и оплата | 12 | 6 | 6 | 50% |
| **Лендинг** | 24 | 5 | **19** | **21%** |
| Блог и новости | 5 | 4 | 1 | 80% |
| **Публичный просмотр** | 5 | 0 | **5** | **0%** |
| **Корпоративные функции** | 5 | 0 | **5** | **0%** |
| Безопасность | 13 | 11 | 2 | 85% |
| Dashboard UI | 10 | 10 | 0 | 100% ✅ |
| E2E сценарии | 3 | 3 | 0 | 100% ✅ |
| История и аудит | 4 | 4 | 0 | 100% ✅ |
| Библиотека | 7 | 7 | 0 | 100% ✅ |
| Cron задачи | 6 | 6 | 0 | 100% ✅ |
| Admin API | 14 | 14 | 0 | 100% ✅ |
| Utils API | 9 | 9 | 0 | 100% ✅ |
| Roles API | 3 | 3 | 0 | 100% ✅ |
| GigaChat AI | 7 | 7 | 0 | 100% ✅ |
| LLM API | 4 | 4 | 0 | 100% ✅ |

---

## Приоритизированный бэклог тестов

### P0 — Критические (блокируют релиз)

| # | Что тестировать | Тип | Название теста | Источник |
|---|----------------|-----|----------------|----------|
| 1 | **OAuth callbacks** (Google/VK/Yandex) | API + UI | `test_oauth_callbacks.py` | State Machine #6, MindMap |
| 2 | **Автосохранение редактора** (IndexedDB fallback) | UI | `ui_smoke_cdp.py::test_autosave` | Activity #5, BUG-004 |
| 3 | **Редактор: базовая структура** (layout, canvas, panels) | UI | `ui_smoke_cdp.py::test_editor_layout` | MindMap (62 uncovered) |
| 4 | **Редактор: Undo/Redo и Copy/Paste** | UI | `ui_smoke_cdp.py::test_hotkeys_undo_redo` | MindMap, BUG-004 |
| 5 | **Tinkoff IPN CONFIRMED** → `account_type` обновлён | Contract | `test_ipn_confirmed.py` | Sequence #3 |

### P1 — Высокий приоритет

| # | Что тестировать | Тип | Название теста | Источник |
|---|----------------|-----|----------------|----------|
| 6 | **Межсерверное копирование** презентаций | API | `test_cross_server_copy.py` | Sequence #4 |
| 7 | **Web Search** (Yandex GPT assistant) | API | `test_websearch_api.py` | Sequence #5 |
| 8 | **Rate Limiting** (429 после N запросов) | API | `test_rate_limiting.py` | Decorator `@limite_route` |
| 9 | **Лендинг: основные страницы** | UI | `test_landing_pages.py` | MindMap (19 uncovered) |
| 10 | **Шаблоны: полный CRUD** (list, rename, delete, send to team) | API | `test_templates_full_crud.py` | MindMap (8 uncovered) |
| 11 | **Подписка: upgrade/downgrade** | Contract | `test_subscription_lifecycle.py` | State Machine #4 |
| 12 | **Активация лицензионного ключа** (повторное использование) | API | `test_license_key_reuse.py` | Activity #1 |
| 13 | **Редактор: изображения** (upload, crop, fill, AI gen) | UI | `ui_smoke_cdp.py::test_image_operations` | MindMap (7 uncovered) |
| 14 | **Редактор: фигуры** (19 видов, цвета, границы, текст) | UI | `ui_smoke_cdp.py::test_shapes` | MindMap (10 uncovered) |
| 15 | **Восстановление пароля** (полный цикл) | UI | `test_password_reset.py` | MindMap |
| 16 | **Редактор: горячие клавиши** (undo/redo, copy/paste, delete) | UI | `ui_smoke_cdp.py::test_hotkeys` | MindMap |
| 17 | **Редактор: текстовые элементы** (header, body, lists) | UI | `ui_smoke_cdp.py::test_text_elements` | MindMap |
| 18 | **Публичный просмотр** (/s/[id], /presentation-[id]) | UI | `test_public_view.py` | MindMap |

### P2 — Средний приоритет

| # | Что тестировать | Тип | Название теста | Источник |
|---|----------------|-----|----------------|----------|
| 19 | **Email Sender** формат и доставка | Contract | `test_email_format.py` | Backend Components |
| 20 | **AITokensUsers** управление | API | `test_ai_tokens_management.py` | Backend Components |
| 21 | **Redis** (IAM cache, сессии) | Contract | `test_redis_integration.py` | C4 |
| 22 | **Аналитика слайдов** (toggle on/off, данные) | API | `test_slide_analytics.py` | State Machine #2 |
| 23 | **Версионирование презентаций** (save → list → restore) | API | `test_version_restore.py` | State Machine #2 |
| 24 | **CSRF** (межсайтовые запросы) | Security | `test_csrf_protection.py` | MindMap |
| 25 | **Редактор: навигация по холсту** (zoom, pan, guides) | UI | `ui_smoke_cdp.py::test_canvas_navigation` | MindMap |
| 26 | **Шаблоны: поиск и фильтр** | API + UI | `test_template_search_filter.py` | MindMap |

### P3 — Низкий приоритет

| # | Что тестировать | Тип | Название теста | Источник |
|---|----------------|-----|----------------|----------|
| 27 | **Bitrix24** webhook формы | Contract | `test_bitrix24_webhook.py` | C4 |
| 28 | **Yandex.Metrika** цели | E2E | `test_metrika_goals.py` | C4 |
| 29 | **Корпоративный оффер** | UI | `test_corporate_offer.py` | MindMap |
| 30 | **FusionBrain** (если включат) | API | `test_fusionbrain.py` | Backend Components |

---

## Ключевые выводы

### ✅ Что хорошо

1. **API-покрытие стабильное** (65-80% по всем диаграммам). Все 17 API-компонентов имеют тесты.
2. **Backend-модули полностью покрыты**: Admin, Utils, Cron, Library, Roles, GigaChat, LLM, History, Fonts.
3. **Security-тесты**: XSS (150 параметризованных), SQLi (80 параметризованных), IDOR (15 тестов).
4. **Диаграммы актуальны** — цветовое кодирование покрытия соответствует реальным тестам.

### ⚠️ Главные пробелы

1. **UI-тесты редактора** — 62 из 70 узлов MindMap не покрыты (11%). Это **самая важная часть продукта**.
   - Файлы `ui_smoke_cdp.py` и `ui_smoke_cdp_extra.py` уже существуют — нужно расширить.

2. **OAuth-машина полностью непокрыта** — 9 состояний, 9 переходов, 0 тестов. Callbacks — чёрный ящик.

3. **Платежи Tinkoff** — 10 из 14 шагов Sequence Diagram #3 не проверены. IPN-callback критичен для бизнес-логики.

4. **Межсерверное копирование** — полностью непокрыт (12/12 шагов). Важно для миграций между средами.

5. **Web Search микросервис** — полностью непокрыт (13/13 шагов). Yandex GPT assistant не тестируется.

6. **State Machine подписок** — 5 из 10 состояний не покрыты. Логика upgrade/downgrade/error критична для revenue.

### 📊 Рекомендуемый порядок действий

1. **P0 (неделя 1-2)**: OAuth callbacks + Автосохранение редактора (UI)
2. **P0 (неделя 2-3)**: Редактор — базовая структура + Undo/Redo (UI)
3. **P1 (неделя 3-4)**: Tinkoff IPN + Web Search API + Rate Limiting
4. **P1 (неделя 4-5)**: Лендинг UI + Шаблоны CRUD + Подписка lifecycle
5. **P2 (неделя 5-6)**: Email, Redis, Analytics, Версионирование, CSRF

---

## Дельта vs 2026-04-08 — что изменилось

### ✅ Что закрыто (за 17 дней)

1. **UI-автоматизация на pytest-playwright** (0 → 37 функций, 8 файлов):
   - `test_public_smoke.py` (UI-001) — публичная часть, 8 тестов
   - `test_auth_flow.py` (UI-002/003) — login happy/error → закрыло часть state machine «Пользователь»
   - `test_editor_smoke.py` (UI-004) — открытие редактора, 3 теста
   - `test_bug004_crosstab.py` (UI-005) — регресс на cross-tab paste, 3 теста (2 passed + 1 skip)
   - `test_responsive_public.py` (UI-006) — responsive публичной части × 3 viewport, 13 тестов
   - исторические UI-007/008/009/010 — на дату среза 4 skip; 2026-07-14
     placeholder удалены, требования ведутся как backlog/manual gaps
   - `test_editor_singletab.py` (UI-011/012) — single-tab copy/paste/группировка baseline
   - `test_html_table_paste.py` (UI-013) — clipboard HTML

2. **API-тесты (+206 функций)**:
   - `test_critical14_audit.py` — закрыл 8 недостающих эндпоинтов (включая AITokensUsers)
   - `test_admin_new_api.py` — +2 admin endpoints
   - `test_ai_new_api.py` — +3 AI endpoints
   - `test_pptx_convert_upload.py` — частичное покрытие `@limite_route` (HTTP 429)

3. **Покрытие диаграмм** (оценка):
   - C4 Containers: Browser-слой 0 → 3 (landing + dashboard + editor smoke)
   - MindMap: Авторизация 73% → ~79%, Публичный просмотр 0% → ~40%
   - Backend Components: 74% → 76%

### ❌ Что осталось критичным (P0/P1, без изменений с 2026-04-08)

| Зона | Статус 2026-04-08 | Статус 2026-04-25 | Файл-ожидаемое |
|------|--------------------|--------------------|-----------------|
| **OAuth** (Google/VK/Yandex callbacks) | 0/9 состояний | 0/9 состояний | `test_oauth_callbacks.py` (не существует) |
| **Tinkoff платежи / IPN** | 4/14 шагов | 4/14 шагов | `test_ipn_confirmed.py` (не существует) |
| **Автосохранение редактора** | 0/5 веток | 0/5 веток | UI-тест на debounce + IndexedDB fallback |
| **Web Search (Yandex GPT)** | 0/13 шагов | 0/13 шагов | `test_websearch_api.py` (не существует) |
| **Межсерверное копирование** | 0/12 шагов | 0/12 шагов | `test_cross_server_copy.py` (не существует) |
| **Редактор: основные операции** | 8/70 листьев MindMap | ~10/70 листьев | 30+ UI-тестов (заблокировано отсутствием `data-testid`) |

### 🔄 Что заблокировано фронтом

См. `docs/Frontend_Locators_Audit_2026-04-25.md` — фронт-команда отказалась от глобального рефакторинга под `data-testid`. Это значит, что для редактора доступны только baseline-ассерты («не белеет, нет 5xx, нет console.error»), а 30+ UI-тестов из бэклога невозможно реализовать стабильно без правок фронта.

---

## Приоритизированный бэклог (обновлён 2026-04-25)

### P0 — Критические (блокируют релиз)

| # | Что тестировать | Тип | Статус | Ожидаемый файл |
|---|----------------|-----|--------|----------------|
| 1 | OAuth callbacks (Google/VK/Yandex) | API + UI | ❌ TODO | `test_oauth_callbacks.py` |
| 2 | Tinkoff IPN CONFIRMED → обновить `account_type` | Contract | ❌ TODO | `test_ipn_confirmed.py` |
| 3 | Автосохранение редактора (IndexedDB fallback, debounce) | UI | ❌ TODO (после `data-testid`) | `tests/ui/test_editor_autosave.py` |
| 4 | Редактор: базовая структура (layout, canvas, panels) | UI | ❌ GAP | разблокировать после стабильных locator/read-back контрактов |
| 5 | Cross-tab copy/paste (BUG-004) | UI | ⚠️ ЧАСТИЧНО реализован | `tests/ui/test_bug004_crosstab.py` (2 passed + 1 skip) |

### P1 — Высокий приоритет

| # | Что тестировать | Тип | Статус |
|---|----------------|-----|--------|
| 6 | Web Search (Yandex GPT assistant) | API | ❌ TODO |
| 7 | Межсерверное копирование презентаций | API | ❌ TODO |
| 8 | Rate Limiting (429 после N запросов) | API | ⏳ Частично (test_pptx_convert_upload.py) |
| 9 | Лендинг: расширенный smoke (главная, /pricing, /templates, /blog) | UI | ⏳ test_public_smoke.py — частично |
| 10 | Редактор: drag-and-drop и ErrorModal | UI | ❌ GAP; image upload покрыт отдельным UI-тестом |
| 11 | Подписка lifecycle (upgrade/downgrade/expiry) | Contract | ❌ TODO |
| 12 | Восстановление пароля (5 шагов) | UI | ❌ TODO |

### P2 — Средний приоритет

| # | Что тестировать | Тип | Статус |
|---|----------------|-----|--------|
| 13 | Email Sender формат и доставка | Contract | ❌ TODO |
| 14 | AITokensUsers управление | API | ✅ DONE (test_critical14_audit) |
| 15 | Аналитика слайдов (toggle) | API | ❌ TODO |
| 16 | Версионирование презентаций (save → list → restore) | API | ❌ TODO |
| 17 | CSRF (межсайтовые запросы) | Security | ❌ TODO |
| 18 | Шаблоны: поиск и фильтр | API + UI | ❌ TODO |

### P3 — Низкий приоритет

| # | Что тестировать | Тип | Статус |
|---|----------------|-----|--------|
| 19 | Bitrix24 webhook | Contract | ❌ TODO |
| 20 | Yandex.Metrika цели | E2E | ❌ TODO |
| 21 | Корпоративный оффер | UI | ❌ TODO |
| 22 | FusionBrain (если включат) | API | — (отключён) |

---

*Сформировано: 2026-04-08*
*Дельта (UI/API-тесты + бэклог) пересчитана: 2026-04-25*
*Phase 3: 2026-05-12 — Sequence Diagrams разделены на 12 @startuml-блоков, обновлены метрики (88% backend, 65.9% mindmap, 6 NONE-компонентов)*
