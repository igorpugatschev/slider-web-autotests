# Slider AI — Postman API Tests

Postman-коллекция для ручного и smoke-тестирования API Slider AI.
Автогенерирована из `openapi.json`, но текущий OpenAPI является частичным
контрактом со статусом `needs-refresh`, а не единственным источником истины.

Канонические принятые требования и тест-кейсы находятся в
`slider-qa-docs`. Актуальное исполняемое покрытие определяется pytest collection
и `impact_mapping.json`.

## Структура

```
postman/
├── collections/
│   ├── SliderAI_Integration_Tests.postman_collection.json              ← основная (155 запросов)
│   ├── SliderAI_Bug_Preconditions.postman_collection.json               ← воспроизводимые API-предусловия
│   └── SliderAI_Integration_Tests.postman_collection.deprecated.json   ← бэкап ручной коллекции до 2026-04-24
├── environments/
│   ├── dev.postman_environment.json
│   ├── staging.postman_environment.json
│   └── production.postman_environment.json
├── openapi.json                                                          ← частичный API-контракт
└── README.md
```

## Быстрый старт

### Newman (CLI)

```bash
npm install -g newman newman-reporter-htmlextra

newman run collections/SliderAI_Integration_Tests.postman_collection.json \
  -e environments/staging.postman_environment.json \
  --env-var "user_password=YOUR_PASSWORD" \
  --reporters cli,htmlextra \
  --reporter-htmlextra-export ./report.html \
  --timeout-request 30000
```

### Postman GUI

1. Импортировать `collections/SliderAI_Integration_Tests.postman_collection.json`.
2. Импортировать нужный environment из `environments/`.
3. Выбрать environment в правом верхнем углу.
4. Заполнить пароли (`admin_password`, `user_password`) в active environment — **без коммита в git**.

## Воспроизводимые предусловия багов

`SliderAI_Bug_Preconditions.postman_collection.json` применяется, когда
состояние нельзя создать пользовательскими инструментами Редактора, например
для презентации с legacy-моделью. Коллекция выполняется последовательно:

1. авторизуется через `/api/v1/auth/login` и сохраняет bearer token локально;
2. создаёт одноразовую презентацию из `prepared_request_json`;
3. читает её обратно и сохраняет `presentation_id`;
4. опционально заменяет модель значением `prepared_api_payload`.

Email, пароль, token и подготовленный JSON задаются в локальных переменных
Postman и не коммитятся. API создаёт только предусловие. Действие, на котором
проявляется баг, выполняется в UI и записывается полностью — от открытия
подготовленной презентации до наблюдаемого результата.

## Переменные окружения

| Переменная | Заполнение |
|------------|-----------|
| `base_url` | предзаполнено (URL сервера) |
| `blog_base_url` | предзаполнено (URL Blog API) |
| `admin_email` / `user_email` | предзаполнено (тестовые аккаунты) |
| `admin_password` / `user_password` | **secret** — заполнить локально или через `--env-var` / CI Secrets |
| `access_token` / `refresh_token` | заполняется автоматически после логина |
| `presentation_id` / `template_id` / `template_web_id` / `notification_id` / `share_link` | передаются между запросами через `pm.environment.set()` |

## Регенерация из OpenAPI

Если в `openapi.json` появились новые эндпоинты — пересобрать коллекцию:

```bash
npx --yes openapi-to-postmanv2@4 \
  -s openapi.json \
  -o collections/SliderAI_Integration_Tests.postman_collection.json \
  -p
```

После регенерации **унифицировать переменную базового URL** под существующие environments:

```bash
sed -i '' 's/{{baseUrl}}/{{base_url}}/g' collections/SliderAI_Integration_Tests.postman_collection.json
```

## Freshness и покрытие

```yaml
status: needs-refresh
last_openapi_update: 2026-04-24
role: technical-manual-api-tooling
canonical_requirements_owner: slider-qa-docs
executable_coverage_owner: pytest + impact_mapping.json
```

| Источник | Уникальных эндпоинтов |
|----------|----------------------|
| OpenAPI | 133 paths |
| WebSearch OpenAPI | 5 paths |
| Текущий `impact_mapping.json` | 160 endpoint entries |

Числа имеют разную нормализацию и не сравниваются как процент покрытия.
Перед использованием коллекции как полного regression scope нужно повторно
сверить OpenAPI с product routes и `impact_mapping.json`, затем регенерировать
коллекцию. До этого она пригодна для точечных ручных проверок и bug packages.

## Владение и cleanup

Прежний каталог `slider-API-docs/` смешивал технический API tooling со старой
wiki, generated test cases и бинарными справочными документами. После
подтверждённой миграции принятой QA-базы в `slider-qa-docs`:

- Postman/OpenAPI tooling перенесён в этот каталог;
- дублирующие и неподдерживаемые документы удалены;
- task-specific коллекция `BUG-004` удалена: постоянные regression assets
  должны быть task-neutral, а одноразовые bug packages живут в ignored
  `.reports/`;
- удалённые исходники остаются доступны через Git history, отдельный архив в
  рабочем дереве не создаётся.

## Безопасность

- Пароли и токены не хранятся в файлах окружений (только `type: "secret"`-плейсхолдеры).
- Для CI используйте GitLab CI Variables / GitHub Secrets.
- Бэкап `.deprecated.json` — устаревшая ручная коллекция. Если в ней были полезные ассерты — переносить вручную в новую коллекцию.

## Известные ограничения

1. **Сгенерированная коллекция не содержит ручных ассертов** (`pm.test(...)`) — только базовые проверки из OpenAPI-схемы. Бизнес-проверки и chain-передача данных — в pytest-автотестах.
2. **OAuth-логин (`/api/v1/auth/{google,vk,yandex}/login`)** — нельзя автоматизировать, требует браузера.
3. **Имена папок** — взяты из `tags` в `openapi.json`. Если в спецификации не указан `tag` для эндпоинта, он попадает в папку с длинным русскоязычным именем (например, «Возвращает количество токенов…»). Чинится на стороне OpenAPI.
