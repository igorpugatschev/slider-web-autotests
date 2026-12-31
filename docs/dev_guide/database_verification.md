# Верификация состояния через БД

## Зачем

Read-only доступ к БД OLDDEV (`t_slider_web_db`) даёт возможность **проверять реальное состояние данных после API-вызовов**. Это закрывает класс багов, которые HTTP-ответ не показывает: фантомные записи, рассинхронизацию, неудалённые записи, неправильные флаги.

## Подключение

В `.env`:
```
DB_ENGINE=postgresql
DB_HOST=staging.example.internal
DB_PORT=84
DB_USER=<stage-db-user>
DB_PASSWORD=<пароль>
DB_NAME=t_slider_web_db
DB_CONNECT_TIMEOUT=10
```

`STAGE` в Slider AI соответствует `staging.example.internal`: на этом хосте всегда
развернута ветка `stage` для сервисов приложения. `staging.slider-ai.ru` не
используется.

Для PostgreSQL используется `psycopg` v3. Старый MySQL-клиент сохранён только
как fallback для исторических конфигураций с `DB_ENGINE=mysql`.

Если БД нужна применимому сценарию, отсутствие `DB_HOST` или соединения
останавливает fixture как `BLOCKED BY ENV`; skip допустим только для
документированно неприменимой DB-проверки.

## Использование в тестах

```python
from clients.db_client import DBQueryProfile

users_table = db_client.qualified_table(
    "users",
    required_columns=(
        "id", "email", "account_type", "is_admin", "blocked", "deleted",
    ),
    profile=DBQueryProfile.ACCOUNT_STATE,
)
row = db_client.fetch_one(
    "SELECT id, account_type, is_admin, blocked, deleted "
    f"FROM {users_table} WHERE email = %s",
    (configured_account_email,),
    profile=DBQueryProfile.ACCOUNT_STATE,
)
assert row is not None
```

## Защита от write

Primary boundary — отдельная DB role только с `SELECT`. Поверх неё `DBClient`
для PostgreSQL задаёт `statement_timeout=5000`,
`default_transaction_read_only=on`, включает session read-only и до драйвера
разрешает только один statement из явно выбранного capability profile:

- `FRAMEWORK_HEALTH`;
- `ACCOUNT_STATE`;
- `EDITOR_PERSISTENCE`.

Без `profile=` даже синтаксически корректный `SELECT` отклоняется. Внутри
profile разрешены только зарегистрированные exact shapes. Guard fail-closed
также отклоняет:

- CTE (`WITH`), включая DML внутри CTE;
- `SELECT INTO`, `SET`, DDL/DML/privilege keywords;
- volatile function `pg_sleep` и любые незарегистрированные functions;
- locking clauses `FOR UPDATE` / `FOR SHARE`;
- direct reads e-mail, credentials и raw `api_rest`;
- multi-statement, `;` и SQL comments;
- несоответствие числа `%s` placeholders отдельным bind-параметрам.

Каждый table caller сначала использует `qualified_table()`: method проверяет
table/columns against profile, делает `information_schema` discovery, требует
ровно одну schema и возвращает безопасный schema-qualified identifier.
Динамические значения передаются только через `params`. Контракт проверяет
`framework_tests/test_db_client_read_only.py`.

## Structural persistence oracle Редактора

`tests/ui/oracles/editor_persistence.py` сначала читает
`information_schema.columns`, требует ровно одну schema с доказанными полями
`slider_presentation`, валидирует schema identifier и использует
schema-qualified table. Затем bounded polling получает только:

- `id`, `version`, `slides_num`, `template_id`, `deleted`;
- `md5(api_rest)` как необратимый `content_digest`.

Raw `api_rest`, e-mail, credentials и presentation payload не возвращаются и
не попадают в repr/Allure. API JSON проверяется отдельно через
`/api/rest_presentation`; DB fingerprint доказывает согласованное изменение
структуры/version, а не раскрывает содержимое.

Для готовых `QA_CONTENT_PRESENTATION_ID` и `QA_CONTENT_TEMPLATE_ID` setup и
cleanup выполняются только product API: original JSON читается до действия и
восстанавливается в `finally`. После закрытия Editor page restore требует
HTTP 200, `success=true` и bounded API read-back с semantic digest, равным
original. Teardown mismatch остаётся видимым failure. Новые
presentation/template не создаются.

## Карта "endpoint → table → проверка идемпотентности"

### Презентации (`slider_presentation`)

Колонки: `id`, `name`, `user_id`, `created`, `deleted` (0/1), `auto_delete`, `slides_num`, `template_id`, `version`, `api_rest` (longtext, JSON).

| Endpoint | Что проверять в БД | Idempotency-кейс |
|----------|---------------------|------------------|
| `POST /api/rest_presentation` mode=SET (создание) | `WHERE user_id=X AND deleted=0`, count до/после | Повторный вызов с теми же данными → не создаёт дубликат |
| `POST /api/rest_presentation` mode=SET (обновление) | API read-back semantic digest + DB `md5(api_rest)`/`version`, без raw DB payload | Повтор → `version` не растёт без изменений |
| `POST /api/v1/dashboard/presentation/duplicate` | новая запись с `user_id=X`, `deleted=0`, отличается от source | Повтор → 2 дубликата (или ошибка по контракту) |
| `POST /api/v1/presentation/rename` | `name` = новое значение | Повтор с тем же именем → name не меняется (idempotent) |
| `DELETE /api/v1/dashboard/presentation/{id}` | `deleted=1` | Повторный delete → `deleted` остаётся 1, не меняется |
| `POST /api/v1/dashboard/presentation/restore/{id}` | `deleted=0` | Повтор restore на активной → 4xx или 200 без изменений |
| `POST /api/v1/presentation/copy` | новая запись | См. duplicate |
| `POST /api/v1/presentation/group_operation` | массовое изменение `deleted` | Лимит 10 операций — проверить, что не больше |

### Шаринг (`presentation_link`)

Колонки: `id`, `presentation_id`, `id_owner`, `name`, `is_visible`, `created`.

| Endpoint | Что проверять | Idempotency |
|----------|---------------|-------------|
| `POST /api/v1/presentation/link` (share) | новая запись с `presentation_id=X`, `id_owner=Y` | Повторный share той же презентации тому же юзеру → не дубликат |
| `GET /api/v1/presentation/links` | количество совпадает с count в БД | — |
| revoke | `is_visible=0` | Повтор revoke → остаётся 0 |

### История (`history_user_presentation` + справочник `action_user_presentation`)

`action_user_presentation`: 1=создание, 2=сохранение, 3=экспорт PPTX, 4=экспорт PDF, 5=удаление, 6=открытие, 7=закрытие, 8=создал ссылку.

| Endpoint | Запись в history | Что проверять |
|----------|-------------------|---------------|
| Любое API-действие пользователя над презентацией | `action_id` соответствующий | После каждого API-вызова — новая запись с правильным `user_id`, `presentation_id`, `action_id`, `created` ≈ now |

Это **главный инструмент верификации идемпотентности**: посчитай `COUNT(*)` до и после.

### Пользователи (`users`)

Колонки: `id`, `email`, `account_type`, `is_admin`, `team_admin`, `blocked`, `deleted`, `created`.

| Endpoint | Что проверять | Idempotency |
|----------|---------------|-------------|
| `POST /api/v1/auth/register` | новый ряд с `email=X`, `created` ≈ now | Повтор → 422 "email exists" + count не растёт |
| `POST /api/v1/admin/blocked_users` | `blocked=1` | Повторный block — `blocked` остаётся 1 |
| `DELETE /api/v1/user` | `deleted = timestamp` | (См. BUG-018, не тестировать positive) |
| `POST /api/v1/admin/activation-account` | `account_type` обновлён, новая запись в `subscription_payment` | — |

### Биллинг (`subscription_payment`, `transaction`, `tokens_users`, `users_promocode`)

| Endpoint | Что проверять | Idempotency |
|----------|---------------|-------------|
| `POST /api/v1/promocode` | новая запись в `users_promocode` (`user_id`, `promocode_id`) | Повтор → 4xx + counter_activation не двойной |
| `POST /api/v1/cancel/payment` | `subscription_payment.last_payment_date` обновлён | — |
| Платёж (webhook) | новая запись в `transaction`, `payment_status='success'` | По `payment_id` уникальность |
| `/ai/v3/gigachat` | `tokens_users.token` уменьшается | После N запросов — баланс − N |
| `/ai/v4/gigachat` | `tokens_users.token` НЕ меняется (BUG-011) | xfail-тест: подтверждение бага |

### Ошибки UI (`errors_front`)

Колонки: `id`, `email`, `path`, `method`, `service`, `description`, `created`.

| Endpoint | Что проверять | Кейс |
|----------|---------------|------|
| `POST /api/v1/error` | новая запись в errors_front | DoS-кейс (BUG-012): отправить 100 запросов → проверить, что count = 100 (без rate limit), значит баг подтверждён |

### Уведомления (`notification`), команды (`team_admin`+`team_admin_id`), AI-токены (`ai_tokens_users`), просмотры (`presentation_views`) — аналогично.

## Антипаттерны

❌ **Не использовать БД для setup/cleanup** — DB остаётся read-only. Setup и
cleanup делать только через UI/product API.

❌ **Не делать ассерты на live-данных без изоляции** — `users` содержит чужие email. Фильтруй по `WHERE user_id = (SELECT id FROM users WHERE email = %s)`.

❌ **Не использовать `SELECT *`** — таблицы широкие (users — 56 колонок), это раздувает Allure-вложения.

❌ **Не логировать `api_rest` (longtext) в Allure** — это полный JSON презентации, килобайты данных.

## Производительность

- Подключение открывается **один раз на сессию** (фикстура `scope="session"`).
- Тяжёлый запрос в N тестов = N round-trip к БД OLDDEV — учитывать сетевую латентность.
- Если тестов с DB много — рассмотреть `module`-scoped ресурсы.

## Безопасность кредов

- `.env` в `.gitignore`, не коммитится.
- В CI (когда появится) — через GitLab Secrets.
- Read-only пользователь не может ничего испортить, но утечка пароля → утечка чтения всех данных пользователей. Хранить аккуратно.
