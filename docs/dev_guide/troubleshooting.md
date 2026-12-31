# Проблемы и решения

## ReadTimeout при запросах к API

### Симптомы

```
httpx.ReadTimeout: timed out
```

Тест падает при ожидании ответа от API, чаще всего при конвертации PPTX или создании презентации.

### Причины

- Stage/dev-среда медленно отвечает под нагрузкой
- Конвертация PPTX — ресурсоёмкая операция
- Дефолтный таймаут чтения — 60 секунд

### Решения

**1. Увеличить таймаут в `.env`:**

```
API_TIMEOUT_READ=120
```

**2. Не маскировать timeout флагом пропуска:**

```
SKIP_ON_TIMEOUT=false
```

**3. В тесте обработать таймаут явно:**

```python
import httpx

try:
    response = api_client.post("/pptx_to_web/api/convert", headers=headers, content=data)
except httpx.ReadTimeout as error:
    pytest.fail(f"Таймаут чтения в применимом сценарии: {error}")
```

**4. Для конвертации PPTX — проверить wait_for_status:**

Утилита `wait_for_conversion_complete()` делает 3 попытки с интервалом 2 секунды.
Исчерпание polling budget остаётся `FAILED`; если доказана недоступность
инфраструктуры, весь прогон получает `BLOCKED BY ENV` с runtime evidence.

---

## 429 Too Many Requests (Rate Limit)

### Симптомы

```
AssertionError: assert 429 == 200
```

Или тест пропускается с сообщением `Пропущено: rate limit (429)`.

### Причины

- Сервер ограничивает количество запросов в минуту
- Параметризованные тесты (security) отправляют сотни запросов подряд
- Параллельный запуск нескольких тестовых сессий

### Решения

**1. Сохранить 429 как диагностируемый результат:**

```python
assert response.status_code != 429, "Rate limit затронул применимый сценарий"
```

**2. Запускать security-тесты отдельно:**

```bash
# Сначала основные тесты
.venv/bin/python -m pytest tests/ -v -k "not security"

# Потом security-тесты
.venv/bin/python -m pytest tests/test_security_xss.py tests/test_security_sql_injection.py -v
```

**3. Проверить флаг в `.env`:**

```
SKIP_ON_RATE_LIMIT=false
```

---

## 404 на нереализованных эндпоинтах

### Симптомы

```
AssertionError: assert 404 == 200
```

Тест падает, потому что эндпоинт ещё не реализован на бэкенде.

### Причины

- Тесты пишутся по спецификации API, которая опережает реализацию
- Эндпоинт временно отключён на тестовой среде

### Решения

**1. Проверить контракт и deployment evidence:**

```python
assert response.status_code != 404, "Применимый endpoint отсутствует на olddev"
```

**2. Не считать `404` доказательством неприменимости.**

Если endpoint входит в prod-контракт, тест остаётся `FAILED`. Если источник
требований доказывает, что endpoint неприменим к olddev, это фиксируется в
test metadata и только тогда допускается `pytest.skip()`. Недоступность
окружения для применимого endpoint получает verdict `BLOCKED BY ENV`.

---

## Конфликт pytest.ini и pyproject.toml

### Симптомы

```
WARNING: pytest.ini file found alongside pyproject.toml. Configurations from pytest.ini will take precedence.
```

Или тесты не находятся, а явно запрошенные Allure-результаты пишутся не туда.

### Решение

Файл `pytest.ini` должен отсутствовать. Единственный источник конфигурации pytest — `pyproject.toml`:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-p utils.pytest_test_layers --strict-markers --ignore=tests/test_db_debug_endpoints.py"
```

Если pytest.ini появится — удалить его и оставить только `pyproject.toml`.
Allure не должен находиться в глобальном `addopts`: для отчёта используйте
`./scripts/run_tests.sh` или явный `--alluredir`. В sandbox направляйте его в
доступный ignored-каталог `/private/tmp/...`.

В linked worktree запускайте `scripts/run_tests.sh` как обычно: если локального
`.venv` нет, wrapper использует `.venv` основной рабочей копии того же
Git-репозитория. При отсутствии обоих окружений запуск завершается статусом
`VENV BLOCKED`; fallback на системный Python запрещён.

---

## .env отсутствует

### Симптомы

```
AssertionError: Login failed: {"success":false,"error":"Неверный email или пароль"}
```

Тесты авторизации падают, потому что `VALID_EMAIL` и `VALID_PASSWORD` пустые.

### Причины

- Файл `.env` не создан
- Файл `.env` создан, но поля не заполнены
- Переменные окружения не переданы при запуске

### Решения

**1. Создать `.env` из шаблона:**

```bash
cp .env.example .env
```

**2. Заполнить обязательные поля:**

```
VALID_EMAIL=your_test_email@example.com
VALID_PASSWORD=your_test_password
```

**3. Передать через переменные окружения (без файла):**

```bash
VALID_EMAIL="test@example.com" VALID_PASSWORD="pass" .venv/bin/python -m pytest tests/ -v
```

**4. Проверить, что python-dotenv загружает файл:**

```python
# В Python-консоли
from dotenv import load_dotenv
import os
load_dotenv()
print(os.getenv("VALID_EMAIL"))  # Должен быть не пустой
```

---

## WriteTimeout при загрузке PPTX

### Симптомы

```
httpx.WriteTimeout: timed out
```

Возникает при отправке тела запроса (upload файла).

### Причины

- Файл слишком большой для текущего таймаута записи
- Медленное соединение с тестовым сервером

### Решения

**1. Увеличить таймаут записи:**

```
API_TIMEOUT_WRITE=120
```

**2. В тесте обработать WriteTimeout:**

```python
try:
    response = api_client.post("/pptx_to_web/api/convert", headers=headers, content=data)
except httpx.WriteTimeout as error:
    pytest.fail(f"Таймаут записи для применимого сценария {filename}: {error}")
```

---

## Тесты не находятся (collected 0 items)

### Симптомы

```
collected 0 items
```

Pytest не нашёл ни одного теста.

### Причины

- Запуск из неправильной директории
- Конфликт конфигурации (pytest.ini перебивает testpaths)
- Файлы тестов не начинаются с `test_`

### Решения

**1. Убедиться, что запуск из корня `slider-autotests/`:**

```bash
cd slider-autotests
.venv/bin/python -m pytest tests/ -v
```

**2. Проверить, что pytest.ini не существует:**

```bash
ls pytest.ini  # Файла быть не должно
```

**3. Проверить конфигурацию:**

```bash
.venv/bin/python -m pytest --collect-only -q  # Показывает найденные тесты без запуска
```

---

## Ошибки Pydantic при валидации ответа

### Симптомы

```
pydantic_core._pydantic_core.ValidationError: 1 validation error for AuthSuccessResponse
data -> access_token
  field required (type=missing)
```

### Причины

- API изменил структуру ответа
- Модель устарела и не соответствует текущему API

### Решения

**1. Проверить актуальный ответ API:**

```python
import httpx
resp = httpx.post("https://staging.example.internal/api/v1/auth/login", json={...})
print(resp.json())
```

**2. Обновить Pydantic-модель в `models/`.**

**3. Использовать `Optional` для полей, которые могут отсутствовать:**

```python
from typing import Optional
from pydantic import BaseModel

class TokenData(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
```

---

## Не то окружение (тесты бьют в prod вместо stage)

### Симптомы

Запросы летят в `https://slider-ai.ru` (production) вместо `https://staging.example.internal`.

### Причины

- В `.env` явно указан `BASE_URL`, который перебивает `TEST_ENV`
- `TEST_ENV` установлен в `prod`

### Решения

**1. Проверить эффективный URL:**

```bash
.venv/bin/python -c "from config.settings import BASE_URL, TEST_ENV; print(TEST_ENV, BASE_URL)"
```

**2. Не задавать `BASE_URL` в `.env` явно** — пусть выбирается из `TEST_ENV`:

```env
TEST_ENV=stage   # → https://staging.example.internal
TEST_ENV=dev     # → https://dev.example.internal
TEST_ENV=prod    # → https://slider-ai.ru (НЕ ТЕСТИРОВАТЬ!)
```

**3. Запуск с переопределением:**

```bash
TEST_ENV=dev .venv/bin/python -m pytest tests/ -v
```

---

## Общие рекомендации при отладке

1. Запустить один тест с подробным выводом:
   ```bash
   .venv/bin/python -m pytest tests/test_auth.py::test_auth_login_success -v -s
   ```

2. Посмотреть, какие тесты собираются:
   ```bash
   .venv/bin/python -m pytest tests/ --collect-only -q
   ```

3. Проверить переменные окружения:
   ```bash
   .venv/bin/python -c "from config.settings import *; print(BASE_URL, VALID_EMAIL)"
   ```

4. Проверить доступность API (используя текущее окружение):
   ```bash
   curl -s https://staging.example.internal/api/v1/auth/login -X POST \
     -H "Content-Type: application/json" \
     -d '{"email":"test@test.com","password":"test"}'
   ```

5. Проверить отсутствие хардкода секретов:
   ```bash
   .venv/bin/python scripts/check_secrets.py --strict
   ```
