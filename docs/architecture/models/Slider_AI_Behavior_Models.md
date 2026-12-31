# Slider AI — Модели поведения системы

> **Сгенерировано на основе анализа 5 исходных проектов:**
> - `flask-slider-web` — Backend API (Flask, ~200 endpoints, 40+ моделей)
> - `web_search_yandex` — Микросервис поиска (FastAPI, Yandex GPT genSearch)
> - `slider-ai-web-editor` — Редактор презентаций (React 18, MobX, 30 stores)
> - `slider-ai-frontend-landing` — Лендинг (Astro SSR, 33 маршрута)
> - `slider-ai-dashboard-frontend` — Дашборд (Next.js 15, Zustand, React Query)

---

## Методология

Модели созданы на основе методологии **реверс-инжиниринга legacy-систем** без документации:

1. **Статический анализ** — изучение исходного кода всех 5 проектов (маршруты, модели данных, алгоритмы, декораторы, middleware)
2. **Динамический анализ** — трассировка цепочек вызовов между компонентами (API → бизнес-логика → БД → внешние сервисы)
3. **Выявление state machines** — определение состояний сущностей по полям БД и логике переходов
4. **Характеризация** — фиксация текущего поведения системы как baseline для тестирования

### Подход к моделированию

| Диаграмма | Назначение | Формат |
|-----------|-----------|--------|
| **State Machine** | Жизненные циклы сущностей (User, Presentation, Team, Subscription, PPTX, OAuth) | PlantUML `state` |
| **Sequence Diagram** | Взаимодействие компонентов в ключевых сценариях | PlantUML `sequence` |
| **Activity Diagram** | Бизнес-алгоритмы (лицензия, group_operation, приглашение, конвертация, автосохранение) | PlantUML `activity` |
| **C4 Container** | Архитектура системы на уровне контейнеров | PlantUML `component` |
| **Component Diagram** | Модули backend и их связи | PlantUML `component` |

---

## Файлы моделей

| Файл | Содержание | Строк |
|------|-----------|-------|
| [`Slider_AI_State_Machines.puml`](../diagrams/Slider_AI_State_Machines.puml) | **14 State Diagrams**: User, Presentation, Team, Subscription, PPTX, OAuth, History, Library, Cron, Utils, Roles, LLM, GigaChat, Admin | ~620 |
| [`Slider_AI_Sequence_Diagrams.puml`](../diagrams/Slider_AI_Sequence_Diagrams.puml) | **12 Sequence**: создание из шаблона, экспорт, платёж, межсерверное копирование, веб-поиск, history, library, GigaChat, admin, utils, recent fonts, multi-action undo | ~470 |
| [`Slider_AI_Activity_Diagrams.puml`](../diagrams/Slider_AI_Activity_Diagrams.puml) | **12 Activity**: активация ключа, group_operation, приглашение, PPTX→WEB, автосохранение, history, library, cron, utils, gigachat, admin, multi-action undo | ~570 |
| [`Slider_AI_C4_Containers.puml`](../diagrams/Slider_AI_C4_Containers.puml) | C4 Level 2: все контейнеры системы и связи | ~160 |
| [`Slider_AI_Backend_Components.puml`](../diagrams/Slider_AI_Backend_Components.puml) | Component: 19 API модулей, 14 libs, 10 decorators, 9 schemes, внешние сервисы | ~420 |

---

## 1. State Machines — обзор

### 1.1 Пользователь (Users)

```
НеЗарегистрирован → Неактивный → Активный_Free → Активный_{Standard,Pro,Business,Enterprise}
                                                                    ↓
                                                            Заблокированный (admin)
```

**Ключевые переходы:**
- Регистрация → verification email → активация
- Оплата (Tinkoff IPN CONFIRMED) → апгрейд
- Подписка истекла → downgrade до Free
- Admin блокировка → Заблокированный

**Поля, определяющие состояние:**
| Поле | Значение | Состояние |
|------|----------|-----------|
| `verified` | false | Неактивный |
| `blocked` | true | Заблокированный |
| `account_type` | 0-4 | Уровень лицензии |
| `valid_until` | < now | Подписка истекла |

### 1.2 Презентация (SliderPresentation)

```
Создана → Редактируется ↔ Сохранена → Опубликована → ССылкой → Просматривается
                                              ↓
                                        Экспорт (PPTX/PDF)
                                              ↓
                                        Корзина (30 дней) → Удалена
```

**Поля, определяющие состояние:**
| Поле | Значение | Состояние |
|------|----------|-----------|
| `deleted` | false | Активна |
| `deleted` | true, `auto_delete` > now | В корзине |
| `deleted` | true, `auto_delete` < now | Готова к удалению |
| `search_visible` | true | Публичная |
| `content` | 'web' | WEB-редактор |
| `content` | 'pptx' | Загруженный PPTX |
| `template_id` | IS NOT NULL | Это шаблон |

### 1.3 Команда (Teams)

```
НетКоманды → Владелец (Business+) → Приглашённый → Участник
     ↑                                  ↓
     └────── Выйти / Удалён ←──────────┘
```

**Особенность:** `team_admin_id` — ID "fake user" (технического пользователя). Все презентации команды имеют `user_id = fake_user_id`.

### 1.4 Подписка (SubscriptionPayment)

```
НетПодписки → Trial → АктивнаяПодписка ↔ ИстекшаяПодписка → НетПодписки
                              ↓
                       ОшибкаОплаты (Tinkoff IPN failed)
```

### 1.5 PPTX Конвертация

```
Загрузка → ВОбработке (polling 1с) → Конвертирована → Сохранена → ОткрытаВРедакторе
```

### 1.6 OAuth Авторизация

```
ВыборПровайдера → Редирект → Callback → ОбменТокена → Профиль → Новый/Существующий → Авторизован
```

---

## 2. Sequence Diagrams — обзор

### 2.1 Создание презентации из шаблона

```
User → Dashboard → Backend (GET templates) → DB → Dashboard → User (выбор)
     → Dashboard → Backend (POST copy) → DB + S3 → Editor (redirect)
     → Editor → Backend (GET presentation) → DB → Editor (load stores)
```

### 2.2 Экспорт WEB → PPTX

```
User → Editor → Backend (GET export) → Проверка лицензии
     → Backend: для каждого слайда → S3 (скачать cover) → FS (сгенерировать PPTX)
     → Editor (send_file) → User (скачивание)
```

### 2.3 Обработка платежа (Tinkoff)

```
User → Landing → Backend (GET pay_link) → Tinkoff (POST Init) → PaymentURL
     → User (ввод карты) → Tinkoff → Backend (POST IPN)
     → DB (Transaction, SubscriptionPayment, Users.account_type)
     → Telegram (алерт)
```

### 2.4 Межсерверное копирование

```
Source → Target (POST copy с секретом) → Target → Source (GET presentation)
     → SourceS3 (скачать файлы) → TargetS3 (загрузить) → TargetDB (INSERT)
```

### 2.5 Веб-поиск через Yandex GPT

```
User → SliderWeb → WebSearch (POST /ask) → Redis (IAM token) → Yandex (genSearch)
     → WebSearch (run_id) → SliderWeb (polling) → WebSearch → Yandex (GET run)
     → WebSearch → SliderWeb → User (результат)
```

---

## 3. Activity Diagrams — обзор

### 3.1 Активация лицензионного ключа

1. Валидация формата ключа
2. Поиск в Keys_ai (used=false)
3. Вычисление valid_until
4. Создание/обновление пользователя
5. Отправка email
6. Запись в историю

### 3.2 Групповые операции над слайдами

1. Проверка доступа
2. Загрузка api_rest JSON
3. Для каждой операции (add/move/delete):
   - Манипуляция с файлами covers
   - Обновление JSON
4. Сохранение результата

### 3.3 Приглашение в команду

1. Проверка бизнес-лицензии
2. Валидация email
3. Создание TeamsTokens
4. Отправка email с ссылкой
5. При принятии → обновление team_admin_id

### 3.4 PPTX → WEB конвертация

1. Чтение и парсинг PPTX
2. Для каждого слайда: рендер в PNG → cover-файл
3. Генерация api_rest JSON
4. Создание SliderPresentation
5. Сохранение файлов в S3

### 3.5 Автосохранение (Editor)

1. Сериализация SlideStore + ItemStore через hook `useSavePresentation().getSaveObj()` (перенесено из `LoadSlidesStore`)
2. Конвертация blob → base64 (оффлайн)
3. POST /api/rest_presentation
4. При ошибке → IndexedDB fallback
5. При успехе → очистка IndexedDB

### 3.6 Multi-action Undo

1. Пользователь выделяет группу элементов (рамкой/Ctrl+Click)
2. Изменяет свойство (color/opacity/shadow/stroke/border)
3. Вызов `ItemStore.groupOperation(fns, groupProps, isHistory=true)`:
   - `ActionRegisterStore.toggleLockActions(true)` — блокируем запись в историю
   - Для каждого элемента → вызов индивидуальной функции (updateShapeColor и т.п.)
   - `ActionRegisterStore.toggleLockActions(false)` — снимаем блокировку
   - `this.addAction(fns[0])` — **одна** запись в историю для всей группы
4. При `Ctrl+Z` — одна запись отменяется, восстанавливая состояние **всех** элементов одновременно
5. Поддерживаемые функции (см. `src/model/Item/functions.ts::SupportedFnsGroupOperation`):
   - updateShapeColor, updateStrokeWidth/Color/Mode
   - updateShadowType/Value/Opacity, updateOpacity, updateBorderOpacity
   - updateTableMainColor, updateMultipleCellStyle, setAlternateColor

---

## 4. C4 Architecture — обзор

### Контейнеры

| Контейнер | Технология | Назначение |
|-----------|-----------|-----------|
| **Landing** | Astro SSR (Node.js) | Публичные страницы, SEO, блоги |
| **Dashboard** | Next.js 15 (App Router) | Управление презентациями, шаблонами, командой |
| **Editor** | React 18 + MobX | Редактирование презентаций |
| **Flask-Slider-Web** | Python/Flask | Backend API (~200 endpoints) |
| **Web Search Yandex** | FastAPI (Python) | Веб-поиск через Yandex GPT |
| **PostgreSQL** | SQLAlchemy ORM | Основная БД (40+ таблиц) |
| **Redis** | DB 0 + DB 15 | Кэш, сессии, JWT auth |
| **S3 Storage** | Файлы | Covers, PPTX, user files |

### Внешние сервисы

| Сервис | Назначение |
|--------|-----------|
| **Tinkoff** | Платежи (Init, Cancel, IPN, Recurrent) |
| **Yandex Cloud** | IAM tokens, Assistant API (genSearch) |
| **GigaChat** | AI-генерация текста/изображений |
| **OAuth (Yandex/VK/Google)** | Авторизация |
| **Bitrix24** | CRM (формы, воронки) |
| **Telegram Bot** | Алерты об ошибках |
| **Yandex.Metrika** | Аналитика посещений |

---

## 5. Backend Components — обзор

### API модули (19)

Auth, Dashboard, Presentation, Template, Team, Payment, Convertor, Fonts, History, News, Gigachat AI, LLM, Promocode, Roles, Cron, Utils, Library, Admin, Public.

### Бизнес-логика (14 модулей)

JWT Auth, OAuth2, Presentation Module, Template Module, Team Module, Payment Module, PPTX Converter, Web Export, GigaChat Client, User Library, Cron Procedures, Email Sender, Role Checker, AI Tokens Users.

### Декораторы (10)

@jwt_required, @is_user_session, @is_business, @is_admin, @is_role, @is_shared, @limite_route, @tg_alert_error, @try_api_response, @route_rest_presentation.

### Pydantic Schemes (9)

Auth, Dashboard, Presentation, Team, Template, Fonts, Payment, Convertor, Cron + Base, Pagination.

---

## 6. Ключевые архитектурные особенности

### 6.1 Fake User архитектура (Команды)

- При создании команды владелец (Business+) создаёт "fake user" — технического пользователя
- `team_admin_id` владельца указывает на fake user
- Все презентации команды имеют `user_id = fake_user_id`
- Участники команды получают доступ через общий `team_admin_id`

### 6.2 Хранение презентаций

- **PostgreSQL:** метаданные (name, user_id, template_id, deleted, api_rest LONGTEXT)
- **S3:** файлы слайдов (`covers/slide-XX.png`, `mini_slides/`, `{id}.pptx`, `{id}.pdf`)
- **Redis:** сессии Flask (DB 15)
- **IndexedDB:** оффлайн-режим редактора

### 6.3 Межсервисная аутентификация

- Flask и Web Search используют **общий Redis (DB 15)** для JWT auth
- Ключи: `auth:access:{token_id}`, `user:{user_id}`
- Совместимые настройки: `SECRET_KEY`, `HS256`, `issuer=slider-auth`, `audience=slider-api`

### 6.4 Обработка ошибок

- **Middleware** (flask-slider-web): перехват всех исключений → S3 recover → Telegram alert → 500 с UUID
- **Editor** (web-editor): ❌ `ErrorBoundary` удалён. White screen без fallback при React-ошибках — требует восстановления либо альтернативного решения (window error listener, react-error-boundary).
- **Web Search**: 401 от Yandex → автоматическая перегенерация IAM token → retry

### 6.5 Версионирование API

| API | Версии | Назначение |
|-----|--------|-----------|
| Presentation | v1, v2 | v1: основные операции, v2: публичные ссылки |
| Templates | v1, v2, v3 | v1: базовые, v2: SEO-фильтр, v3: анимированные |
| Team | v1, v2 | v2: обновлённый sign_in_team |
| GigaChat | v1-v4 | Итеративное развитие API |
| Blog | v1, v2 | v2: детальные статьи |

---

## 7. Как использовать модели для тестирования

### 7.1 Покрытие тестами State Machines

Для каждой State Machine:
1. **Позитивные тесты** — все валидные переходы
2. **Негативные тесты** — невалидные переходы (ожидаемый ответ: 400/403/422)
3. **Граничные случаи** — пограничные значения полей состояния

**Пример для Presentation State Machine:**
- ✅ Создать из шаблона → Редактировать → Сохранить → Опубликовать
- ❌ Удалить чужую презентацию → 403
- ❌ Экспорт Free-пользователя → Ограничение
- ⚠️ Восстановить из корзины после 30 дней → 404

### 7.2 Покрытие тестами Sequence Diagrams

Для каждого сценария:
1. **Happy path** — все шаги успешны
2. **Ошибка на каждом шаге** — проверка обработки ошибок
3. **Таймауты** — проверка retry-логики

### 7.3 Покрытие тестами Activity Diagrams

Для каждого алгоритма:
1. **Все ветви** — проверить каждый if/else
2. **Циклы** — 0, 1, N итераций
3. **Пограничные значения** — мин/макс размеры, количество

### 7.4 Характеризационные тесты (Characterization Tests)

Тесты, которые фиксируют **текущее** поведение системы без оценки его корректности:

```python
# Пример: characterization test для активации ключа
def test_activate_license_key_happy_path(api_client):
    """Фиксирует текущее поведение активации ключа."""
    response = api_client.post("/api/activation_key", json={
        "key": "TEST-KEY-123",
        "email": "test@example.com",
        "name": "Test User",
        "country": "RU"
    })
    # Фиксируем что есть, а не что должно быть
    assert response.status_code in (200, 400, 500)  # Может быть любой
    # Записать результат как baseline
```

---

## 8. TODO: Что ещё смоделировать

### Непокрытые области

| Область | Что смоделировать | Приоритет |
|---------|------------------|-----------|
| **Редактор (web-editor)** | State Machine элементов (текст, фигура, изображение, таблица, диаграмма, 3D) | Высокий |
| **Редактор** | Sequence: Drag-and-Drop, Copy-Paste (BUG-004, вложенные msoGroup) | Высокий |
| **Редактор: vector editing** | Activity: bezier editor, узлы, усы (функция возвращена на доработку) | Высокий |
| **Аналитика** | Sequence: сбор view → slide_timings → dashboard | Средний |
| **AI-генерация** | Sequence: prompt → GigaChat → ответ → вставка в слайд | Средний |
| **Шрифты** | Activity: загрузка → валидация → привязка к презентации | Средний |
| **Блог/Новости** | Sequence: CRUD статей, фильтрация по типам | Низкий |
| **Опросы (Survey)** | State Machine опросов | Низкий |

### Уже покрыто (добавлено в 2026-04)
- ✅ Multi-action Undo — Activity + Sequence
- ✅ Recent fonts (LIFO, max 3) — Sequence
- ✅ 8 дополнительных state machines (History, Library, Cron, Utils, Roles, LLM, GigaChat, Admin)
- ✅ Fill/Crop переключение — описано в slider-qa-docs/docs/checklists/functional-checklist.md

### Модели для тест-дизайна

| Техника | Где применить |
|---------|--------------|
| **All-Pairs** | Комбинации лицензий × действий (экспорт, шаринг, AI) |
| **Boundary Values** | Длина title (50 символов), размер PPTX (60MB), кол-во слайдов (200) |
| **Equivalence Classes** | Типы аккаунтов (Free/Standard/Pro/Business/Enterprise) |
| **Decision Tables** | Права доступа к презентациям (владелец/команда/публичный/админ) |
| **State Transition** | Все 6 State Machines выше |

---

## 9. Инструменты для работы с моделями

### Генерация изображений из PlantUML

```bash
# Установка PlantUML
brew install plantuml  # macOS
# или
sudo apt install plantuml  # Linux

# Генерация PNG
plantuml docs/Slider_AI_*.puml

# Генерация SVG
plantuml -tsvg docs/Slider_AI_*.puml

# Проверка синтаксиса
plantuml -checkonly docs/Slider_AI_*.puml
```

### CI-валидация (пример GitHub Actions)

```yaml
- name: Validate PlantUML
  run: plantuml -checkonly docs/*.puml

- name: Generate diagrams
  run: plantuml -tsvg docs/*.puml

- name: Upload SVG artifacts
  uses: actions/upload-artifact@v4
  with:
    name: diagrams
    path: docs/*.svg
```

---

> **Создано:** 2026-04-06
> **Обновлено:** 2026-04-10 (+8 state machines; +multi-action undo; обновление счётчиков: 6→14 state, 5→12 sequence, 5→12 activity)
> **Методология:** ISTQB + Working Effectively with Legacy Code (Feathers) + Google Testing Blog
> **На основе анализа:** 5 проектов, ~200 backend endpoints, ~30 frontend stores, 33 landing routes, 8 dashboard routes
> **Актуальное покрытие тестами:** 56 тест-файлов (52 API + 4 UI), 1131 тест собран, ~88% Backend API
