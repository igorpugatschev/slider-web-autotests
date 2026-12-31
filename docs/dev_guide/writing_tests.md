# Как писать тесты

Руководство по написанию API-тестов для проекта Slider AI.

Повторяющиеся шаги выносятся в общий слой по словарю паттернов —
[`test_framework_patterns.md`](test_framework_patterns.md).

## Подготовка документа через UI

Для обычной презентации используйте общий шаг из
`tests/ui/helpers/ui_owned_document.py`. Он учитывает принятое поведение
[выбора макета пустой презентации](https://gitlab.example.internal/pugachevigor/slider-qa-docs/-/blob/main/docs/test-cases/dashboard-template-presentation-creation.md#выбор-макета-пустой-презентации):
панель появляется автоматически. Не открывайте её повторно и не считайте
видимую панель ошибкой загрузки редактора.

Для проверки пустого черновика:

```python
from playwright.sync_api import expect
from tests.ui.helpers.ui_owned_document import open_ui_draft

source_id = open_ui_draft(authed_page, ui_base_url)
expect(authed_page.locator("#guide-templates")).to_be_visible()
```

Шаг выполняет переход «Дашборд → Выбрать шаблон → Готовые шаблоны →
карточка → Создать презентацию», проверяет панель и доступность макета,
оставляет панель открытой и возвращает ID шаблона-источника. По умолчанию
выбирается первая карточка; `template_id=...` нужен только сценарию,
проверяющему конкретный шаблон. ID источника нельзя регистрировать или удалять
как собственную презентацию. Текущий шаг ожидает существующую карточку
презентации на Дашборде; пустой аккаунт этим шагом пока не поддержан.

Для теста, которому нужен собственный сохранённый документ:

```python
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document

document = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
try:
    # Документ содержит текстовый объект document.text_id.
    # Здесь выполняются действия и проверки сценария.
    saved = document.read()  # Независимое HTTP-чтение, не подготовка данных.
finally:
    dispose_ui_document(document)
```

`create_ui_document` использует тот же черновик, закрывает панель перед
добавлением текста через UI, дожидается сохранения копии по собственному ID
и сверяет текст чтением. Cleanup удаляет только эту копию, не шаблон.
Для матричного теста зарегистрируйте копию в `qa_owned_resources` и
проверьте владение перед удалением. Повторное открытие и его ожидания
проверяются самим сценарием.

`template=True` сохраняет отдельный маршрут создания шаблона. Тесты импорта,
открытия существующей презентации и альтернативных способов создания
сохраняют собственные входные шаги: общий черновик не заменяет проверяемый
ими маршрут.

## Структура тест-файла

Каждый тест-файл следует единому шаблону:

```python
# tests/test_feature.py
import pytest
import allure
from clients.api_client import APIClient, auth_headers
from models.<module> import <ResponseModel>
from config.settings import BASE_URL

# === Тестовые данные ===
VALID_CASES = [...]
INVALID_CASES = [...]

# === Фикстуры (module-scoped, если возможно) ===
@pytest.fixture(scope="module")
def resource_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ресурс один раз на весь модуль."""
    headers = auth_headers(auth_token)
    resp = api_client.get("/api/v1/...", headers=headers)
    assert resp.status_code == 200
    return resp.json()["data"][0]["id"]

# === Позитивные тесты ===
@allure.feature("Feature Name")
@allure.story("Positive: описание сценария")
def test_positive_case(api_client: APIClient, auth_token: str):
    with allure.step("Отправить запрос"):
        headers = auth_headers(auth_token)
        resp = api_client.post("/api/v1/...", json={...}, headers=headers)

    with allure.step("Проверить статус код"):
        assert resp.status_code == 200

    with allure.step("Валидировать структуру ответа через Pydantic"):
        parsed = ResponseModel(**resp.json())
        assert parsed.success is True

# === Негативные тесты ===
@allure.feature("Feature Name")
@allure.story("Negative: описание сценария")
@pytest.mark.parametrize("payload", INVALID_CASES)
def test_negative_case(api_client: APIClient, payload):
    resp = api_client.post("/api/v1/...", json=payload)
    assert resp.status_code in (401, 422)
```

## Именование

| Сущность | Конвенция | Пример |
|----------|-----------|--------|
| Файл теста | `test_<feature>.py` | `test_auth.py`, `test_security_xss.py` |
| Функция теста | `test_<what>_<scenario>` | `test_auth_login_success` |
| Фикстура | snake_case, существительное | `api_client`, `auth_token`, `first_presentation_id` |
| Pydantic-модель | PascalCase + суффикс | `AuthSuccessResponse`, `DashboardPresentationsResponse` |
| Утилита | snake_case, глагол+объект | `load_json`, `wait_for_conversion_complete` |

## Фикстуры

### Session-scoped (conftest.py)

В корневом `conftest.py` определены три фикстуры авторизации, живущие всю сессию:

```python
@pytest.fixture(scope="session")
def api_client():
    """HTTPX-клиент с поддержкой cookies и базовым URL."""
    with APIClient() as client:
        yield client

@pytest.fixture(scope="session")
def auth_token(api_client) -> str:
    """Логин основного пользователя (business_user). Возвращает access_token."""
    response = api_client.post("/api/v1/auth/login", json=VALID_CREDENTIALS)
    parsed = AuthSuccessResponse(**response.json())
    # Токен НЕ логируется в Allure — только статус
    allure.attach("Token obtained successfully", name="JWT статус",
                  attachment_type=allure.attachment_type.TEXT)
    return parsed.data.access_token
```

Аналогично доступны:
- `second_auth_token` — второй аккаунт (free_user) для IDOR / sharing / team;
- `admin_auth_token` — админ для Admin API.

Текущие legacy fixtures могут вызывать runtime skip при отсутствии email, но
это не утверждённая семантика результата. Если аккаунт нужен применимому
сценарию, итог прогона должен быть `BLOCKED BY ENV`; skip допустим только при
доказанной неприменимости сценария к olddev.

Использование в тестах:

```python
def test_dashboard(api_client: APIClient, auth_token: str):
    headers = auth_headers(auth_token)
    resp = api_client.get("/api/v1/dashboard/presentation", headers=headers)
```

### Module-scoped (в тест-файле)

Фикстуры, специфичные для модуля, определяются прямо в тест-файле — это сокращает количество запросов к API:

```python
# tests/test_security_xss.py

@pytest.fixture(scope="module")
def first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ID первой презентации один раз на весь модуль."""
    headers = auth_headers(auth_token)
    resp = api_client.get(
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 1, "title": "my"}
    )
    data = DashboardPresentationsResponse(**resp.json())
    return data.data[0].id
```

### tmp_path для временных файлов

Для тестов, которым нужно записывать файлы на диск, используется встроенная фикстура `tmp_path` вместо ручных временных директорий:

```python
def test_rename_presentation(api_client, auth_token, tmp_path):
    response_json_path = tmp_path / "response.json"
    with open(response_json_path, "w", encoding="utf-8") as f:
        json.dump(resp.json(), f, ensure_ascii=False, indent=2)
```

## Allure-декораторы

Каждый тест оборачивается декораторами Allure для структурирования отчёта:

```python
@allure.feature("Authentication")           # Группировка верхнего уровня
@allure.story("Positive: Valid credentials") # Конкретный сценарий
def test_auth_login_success(api_client):
    with allure.step("Отправить запрос логина"):  # Шаг внутри теста
        response = api_client.post("/api/v1/auth/login", json=VALID_CREDENTIALS)

    with allure.step("Валидировать ответ"):
        parsed = AuthSuccessResponse(**response.json())
        assert parsed.success is True
```

Для вложений:

```python
allure.attach(uid, name="Полученный UID", attachment_type=allure.attachment_type.TEXT)
allure.attach(response.text, name="Ответ сервера", attachment_type=allure.attachment_type.TEXT)
```

Список используемых feature-групп можно увидеть в Allure-отчёте на вкладке Behaviors.

## Параметризация

### Простая параметризация

```python
INVALID_CASES_401 = [
    {"email": "invalid@test.com", "password": "wrongpass"},
    {"email": "fake@example.com", "password": "123456"},
]

@pytest.mark.parametrize("payload", INVALID_CASES_401)
def test_auth_login_invalid(api_client, payload):
    response = api_client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 401
```

### Параметризация с ids

Для security-тестов, где пейлоады могут быть длинными, используется `ids` для читаемых имён:

```python
XSS_PAYLOADS = load_payloads("xss_payloads.txt")

@pytest.mark.parametrize("payload", XSS_PAYLOADS, ids=lambda p: p[:30])
def test_xss_in_auth_email(api_client, payload):
    resp = api_client.post(
        "/api/v1/auth/login",
        json={"email": payload, "password": "123456"}
    )
    assert resp.status_code in (401, 422)
```

### Параметризация файлов

```python
VALID_FILES = ["small.pptx", "dummy.pptx", "medium.pptx"]

@pytest.mark.parametrize("filename", VALID_FILES)
def test_pptx_convert_valid(api_client, auth_token, filename):
    file_path = PPTX_DIR / filename
    assert file_path.exists(), f"Файл {filename} не найден"
```

## Классификация runtime-результатов

Все lifecycle-тесты запускаются локально против `https://staging.example.internal`.
Ответы `404`, `429`, `500` и timeout сами по себе не доказывают
неприменимость сценария и не должны автоматически превращаться в
`pytest.skip()`.

- применимый контракт с неожиданным ответом остаётся `FAILED`;
- доказанный инфраструктурный blocker получает в отчёте `BLOCKED BY ENV`;
- `pytest.skip()` разрешён только для документированной неприменимости к
  фиксированному olddev target с источником и условием применимости.

### Rate Limiting (429)

```python
assert response.status_code != 429, (
    f"Rate limit изменил результат применимого сценария для {filename}"
)
```

### Таймауты (ReadTimeout, WriteTimeout)

```python
import httpx

try:
    with open(file_path, "rb") as f:
        response = api_client.post("/pptx_to_web/api/convert", headers=headers, content=f.read())
except httpx.WriteTimeout as error:
    allure.attach("WriteTimeout: сервер отклонил файл",
                  name="Лог", attachment_type=allure.attachment_type.TEXT)
    pytest.fail(f"Таймаут записи для применимого сценария {filename}: {error}")
```

### Нереализованные эндпоинты (404)

```python
assert response.status_code != 404, "Применимый endpoint отсутствует на olddev"
```

### Конвертация не завершена вовремя

```python
content = wait_for_conversion_complete(api_client.client, auth_header, uid)
if content:
    # продолжаем тест
    ...
else:
    pytest.fail(f"Конвертация {filename} не завершена в polling budget")
```

## Валидация через Pydantic

Каждый ответ API валидируется через Pydantic-модель. Это гарантирует корректность структуры:

```python
from models.auth import AuthSuccessResponse, AuthErrorResponse, ValidationErrorResponse

# Позитивный тест
parsed = AuthSuccessResponse(**response.json())
assert parsed.success is True
assert parsed.data.access_token is not None

# Негативный тест (401)
parsed = AuthErrorResponse(**response.json())
assert parsed.success is False
assert "Неверный email или пароль" in parsed.error

# Ошибка валидации (422)
parsed = ValidationErrorResponse(**response.json())
assert isinstance(parsed.detail, list)
assert len(parsed.detail) > 0
```

Модели находятся в `models/` и организованы по доменам (16 модулей: auth, dashboard, presentation, pptx, user, sharing, export, slide, duplicate, admin, cron, history, library, gigachat, llm, roles).

## Загрузка тестовых данных

### JSON-файлы

```python
from utils.json_loader import load_json
from config.settings import DATA_DIR

PAYLOAD = load_json(DATA_DIR / "presentation_requests" / "create_from_template_1251.json")
```

### Security-пейлоады (TXT)

```python
from utils.payload_loader import load_payloads

XSS_PAYLOADS = load_payloads("xss_payloads.txt")    # Из data/xss_payloads.txt
SQLI_PAYLOADS = load_payloads("sqli_payloads.txt")  # Из data/sqli_payloads.txt
```

Файлы пейлоадов поддерживают комментарии (строки с `#`) и пустые строки.

## Заголовки запросов

### Авторизация

Заголовок собирает хелпер `auth_headers` из `clients.api_client` — он один
отвечает за схему авторизации:

```python
headers = auth_headers(auth_token)
```

### Запросы к редактору (rest_presentation)

Для запросов, имитирующих работу из редактора, нужны заголовки `Origin` и `Referer`:

```python
headers = {
    **auth_headers(auth_token),
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={pres_id}"
}
```

### Загрузка PPTX

```python
headers = {
    **auth_headers(
        auth_token,
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    "x-title": "my_presentation"
}
with open(file_path, "rb") as f:
    response = api_client.post("/pptx_to_web/api/convert", headers=headers, content=f.read())
```

## Чек-лист перед коммитом

1. Тест запускается локально: `.venv/bin/python -m pytest tests/test_<feature>.py -v`
2. Allure-декораторы расставлены (`@allure.feature`, `@allure.story`, `with allure.step`)
3. Ответы валидируются через Pydantic-модели
4. 404/429/500 и timeout не маскируются через `pytest.skip()`; результат
   классифицирован как `FAILED`, `BLOCKED BY ENV` или доказанная неприменимость
5. Нет хардкода секретов (email, пароли, токены) — креды только через `.env`
6. JWT-токен не логируется в Allure
7. Временные файлы через `tmp_path`, а не ручные директории
8. Module-scoped фикстуры для ресурсов, используемых несколькими тестами
9. `.venv/bin/python scripts/check_secrets.py --strict` — без находок
