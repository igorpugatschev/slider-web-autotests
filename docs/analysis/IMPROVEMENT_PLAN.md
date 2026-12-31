# План улучшений: Slider API Tests

## Условные обозначения

| Метка | Значение |
|-------|----------|
| P0 | Блокирующее — без этого тесты не работают как надо |
| P1 | Высокий — существенно влияет на качество |
| P2 | Средний — улучшает поддерживаемость |
| P3 | Низкий — приятно иметь |

---

## 1. CI/CD (GitLab CI)

**Статус:** Есть CI/CD (GitLab CI, 3 jobs: lint, auto-test-p0, supply-chain-scan, локальный runner per-developer)  
**Приоритет:** P0  
**Оценка:** 4–6 часов

### План

**Шаг 1.1:** Создать `.gitlab-ci.yml`

```yaml
stages:
  - lint
  - test
  - report

variables:
  PIP_CACHE_DIR: "$CI_PROJECT_DIR/.cache/pip"

cache:
  paths:
    - .cache/pip/
    - .venv/

lint:
  stage: lint
  image: python:3.12-slim
  before_script:
    - pip install ruff
  script:
    - ruff check .
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == "main"

test-stage:
  stage: test
  image: python:3.12-slim
  before_script:
    - pip install -e .
    - cp .env.example .env
  script:
    - python -m pytest tests/ -v --alluredir=./allure-results -k "not security"
  artifacts:
    paths:
      - allure-results/
    when: always
  rules:
    - if: $CI_PIPELINE_SOURCE == "schedule"
    - if: $CI_COMMIT_BRANCH == "main"

test-security:
  stage: test
  image: python:3.12-slim
  before_script:
    - pip install -e .
    - cp .env.example .env
  script:
    - python -m pytest tests/test_security_xss.py tests/test_security_sql_injection.py -v --alluredir=./allure-results
  artifacts:
    paths:
      - allure-results/
    when: always
  rules:
    - if: $CI_PIPELINE_SOURCE == "schedule"

report:
  stage: report
  image: python:3.12-slim
  script:
    - pip install allure-pytest
    - allure generate ./allure-results -o ./allure-report
  artifacts:
    paths:
      - allure-report/
    when: always
  needs:
    - test-stage
    - test-security
```

**Шаг 1.2:** Настроить переменные CI/CD в GitLab:
- `VALID_EMAIL`, `VALID_PASSWORD`, `SECOND_EMAIL`, `SECOND_PASSWORD`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` — protected masked variables
- `TEST_ENV=stage`

**Шаг 1.3:** Настроить Allure Pages через GitLab Pages:

```yaml
pages:
  stage: deploy
  script:
    - mv allure-report/ public/
  artifacts:
    paths:
      - public/
  only:
    - main
```

### Критерий готовности

- MR создаёт pipeline с lint → test
- Пуш в main запускает полный прогон + Allure report
- Scheduled pipeline запускает security-тесты отдельно
- Allure-отчёт доступен по `https://<namespace>.gitlab.io/slider-autotests`

---

## 2. Единая обработка 429/таймаутов

**Статус:** `_safe_request` дублируется в одном файле, остальные хендлят inline  
**Приоритет:** P1  
**Оценка:** 2–3 часа

### План

**Шаг 2.1:** Создать `utils/safe_request.py`

```python
import httpx
import pytest
from config.settings import SKIP_ON_RATE_LIMIT, SKIP_ON_TIMEOUT


def safe_request(callable_, *args, **kwargs):
    """Обёртка: при ReadTimeout/429 → pytest.skip().
    
    Пример:
        resp = safe_request(api_client.post, "/api/v1/...", json=payload)
    """
    try:
        response = callable_(*args, **kwargs)
    except httpx.ReadTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: read timeout")
        raise
    except httpx.WriteTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: write timeout")
        raise
    except httpx.ConnectTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: connect timeout")
        raise
    if response.status_code == 429 and SKIP_ON_RATE_LIMIT:
        pytest.skip("Пропущено: rate limit (429)")
    return response
```

**Шаг 2.2:** Заменить все inline-обработки:

Найти все вхождения:
- `if response.status_code == 429:` → заменить на `safe_request(api_client.post, ...)`
- `except httpx.ReadTimeout:` → убрать, использовать `safe_request`
- `SKIP_ON_RATE_LIMIT` inline checks → убрать

**Шаг 2.3:** Удалить `_safe_request` из `test_critical14_audit.py`, импортировать из `utils`.

### Критерий готовности

- `grep -r "status_code == 429" tests/` — 0 результатов (все через `safe_request`)
- `grep -r "ReadTimeout" tests/` — 0 результатов (все через `safe_request`)
- Все тесты, которые зависели от 429/timeout, продолжают скипаться, а не падать

---

## 3. Общие фикстуры (убрать дублирование)

**Статус:** 10+ файлов дублируют `first_presentation_id`, `headers`  
**Приоритет:** P1  
**Оценка:** 2–3 часа

### План

**Шаг 3.1:** Добавить в `conftest.py`:

```python
@pytest.fixture(scope="session")
def auth_headers(api_client, auth_token) -> dict:
    return {"Authorization": f"Bearer {auth_token}"}


@pytest.fixture(scope="module")
def first_presentation_id(api_client, auth_token) -> int:
    """Получить ID первой презентации один раз на модуль."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = api_client.get(
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 1, "title": "my"},
    )
    assert resp.status_code == 200, f"Не удалось получить список: {resp.text}"
    data = resp.json().get("data")
    assert data, "Нет презентаций для теста"
    return data[0]["id"]


@pytest.fixture(scope="session")
def admin_auth_headers(api_client, admin_auth_token) -> dict:
    return {"Authorization": f"Bearer {admin_auth_token}"}


@pytest.fixture(scope="session")
def second_auth_headers(api_client, second_auth_token) -> dict:
    return {"Authorization": f"Bearer {second_auth_token}"}
```

**Шаг 3.2:** Пройти по всем тестовым файлам и заменить:

```python
# Было:
headers = {"Authorization": f"Bearer {auth_token}"}
resp = api_client.get("/api/v1/...", headers=headers)

# Стало:
resp = api_client.get("/api/v1/...", headers=auth_headers)
```

**Шаг 3.3:** Удалить локальные фикстуры `first_presentation_id` из:
- `test_security_sql_injection.py`
- `test_security_xss.py`
- `test_security_extended.py`
- `test_db_admin_bypass.py`
- `test_db_privilege_escalation.py`
- `test_db_debug_endpoints.py`
- `test_characterization.py`
- `test_presentations_api.py`
- `test_slide_management.py`

### Критерий готовности

- `grep -r 'headers = {"Authorization"' tests/ | wc -l` — 0 (все через `auth_headers`)
- `grep -r 'def first_presentation_id' tests/ | wc -l` — 1 (только в `conftest.py`)

---

## 4. Ужесточение assert-диапазонов

**Статус:** Множество тестов используют `status_code in (200, 400, 401, 422, 404, 502)`  
**Приоритет:** P1  
**Оценка:** 4–6 часов

### План

**Шаг 4.1:** Категоризировать по модулям:

| Файл | Текущий assert | Должен быть | Обоснование |
|------|---------------|-------------|-------------|
| `test_characterization.py` | `in (200, 403, 500, 429, 404, 502)` | Удалить или сузить | Любой ответ = тест бесполезен |
| `test_pptx_convert_boundary.py` | `in (200, 400, 413, 422, 502)` | `in (200, 400, 422)` | 413/502 — нестабильность среды |
| `test_export.py` | `in (200, 403, 500, 429, 404, 502)` | `in (200, 403)` | 500/502 — баги, их нельзя пропускать |
| `test_oauth_complete.py` | `in (200, 400, 401, 422)` | `in (400, 401, 422)` | 200 — успех, не ожидается для невалидного state |
| `test_team.py` | `in (404, 501)` | `pytest.skip()` с сообщением | Не 404 а skip |

**Шаг 4.2:** Для characterization-тестов:
- Переименовать в `test_documented_behavior.py`
- Каждый "любой ответ" документировать ссылкой на issue в трекере
- Если ответ не соответствует ни одному ожиданию — FAIL, а не pass

**Шаг 4.3:** Добавить `pytest.mark.xfail` для известных багов вместо `in (500, 502)`.

### Критерий готовности

- `grep -r 'status_code in (' tests/ | grep -v '200, 401\|200, 422\|200, 400\|401, 422\|404, 501'` — только обоснованные диапазоны
- Characterization-тесты либо удалены, либо документируют конкретные issue

---

## 5. Cleanup-фикстуры и изоляция тестов

**Статус:** Одна cleanup-фикстура на весь проект (`slide_cleanup`), session-scoped без финализаторов  
**Приоритет:** P1  
**Оценка:** 4–5 часов

### План

**Шаг 5.1:** Добавить session-scoped cleanup в `conftest.py`:

```python
@pytest.fixture(scope="session", autouse=True)
def session_cleanup(api_client, auth_token):
    """Удалить все созданные тестами презентации после сессии."""
    created_pres_ids = []
    yield created_pres_ids
    
    headers = {"Authorization": f"Bearer {auth_token}"}
    for pres_id in created_pres_ids:
        try:
            api_client.delete(f"/api/v1/dashboard/presentation/{pres_id}", headers=headers)
        except Exception:
            pass
```

**Шаг 5.2:** Создать фикстуру `created_presentation` для тестов, которым нужна своя презентация:

```python
@pytest.fixture(scope="module")
def created_presentation(api_client, auth_token, session_cleanup):
    """Создать тестовую презентацию и добавить в cleanup."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    payload = {"title": f"test_{uuid4().hex[:8]}", "template_id": 1}
    resp = api_client.post("/api/v1/presentation/create", json=payload, headers=headers)
    assert resp.status_code == 200
    pres_id = resp.json()["data"]["id"]
    session_cleanup.append(pres_id)
    return pres_id
```

**Шаг 5.3:** Заменить `first_presentation_id` на `created_presentation` в тестах, где возможно. Где нельзя (тесты на существующие данные) — добавить teardown.

**Шаг 5.4:** Для slide-тестов: расширить `slide_cleanup` до общей фикстуры или merge в `created_presentation`.

### Критерий готовности

- После прогона тестов на stage/dev не остаётся мусора (презентации `test_*`)
- `test_slide_management.py` использует общую фикстуру, не свою копию

---

## 6. Рефакторинг auth: function-scoped токены

**Статус:** Session-scoped — несовместимы с xdist  
**Приоритет:** P1  
**Оценка:** 6–8 часов

### План

**Шаг 6.1:** Изменить `conftest.py`:

```python
import threading

_token_cache = {}
_token_lock = threading.Lock()


def _login_and_get_token(api_client, credentials, cache_key: str) -> str:
    """Логин с кэшированием — один запрос на сессию процесса."""
    if cache_key in _token_cache:
        return _token_cache[cache_key]
    
    with _token_lock:
        if cache_key in _token_cache:
            return _token_cache[cache_key]
        
        response = api_client.post("/api/v1/auth/login", json=credentials)
        assert response.status_code == 200
        parsed = AuthSuccessResponse(**response.json())
        assert parsed.success is True
        _token_cache[cache_key] = parsed.data.access_token
        return parsed.data.access_token


@pytest.fixture(scope="function")
def auth_token(api_client) -> str:
    """Auth token — function-scoped с кэшированием."""
    return _login_and_get_token(api_client, VALID_CREDENTIALS, "main")
```

**Шаг 6.2:** Протестировать с `pytest-xdist`:

```bash
pip install pytest-xdist
python -m pytest tests/ -v -n 4 --dist loadscope
```

**Шаг 6.3:** Убедиться, что Allure-отчёты корректно собираются при параллельном запуске.

### Критерий готовности

- `python -m pytest tests/ -n auto --dist loadscope` — работает
- Все тесты проходят тот же набор проверок
- Allure-отчёт содержит все тесты

---

## 7. Линтер и pre-commit

**Статус:** Нет ruff/black/isort, нет pre-commit  
**Приоритет:** P2  
**Оценка:** 1–2 часа

### План

**Шаг 7.1:** Добавить ruff в `pyproject.toml`:

```toml
[tool.ruff]
line-length = 120
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP", "B", "SIM"]

[tool.ruff.lint.per-file-ignores]
"tests/*" = ["S101"]  # allow assert

[tool.ruff.format]
quote-style = "double"
```

**Шаг 7.2:** Добавить `check_secrets.py` в pre-commit:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.11.0
    hooks:
      - id: ruff
        args: [--fix]
      - id: ruff-format
  - repo: local
    hooks:
      - id: check-secrets
        name: check secrets
        entry: python scripts/check_secrets.py --strict
        language: system
        files: \.py$
        pass_filenames: false
```

**Шаг 7.3:** Установить:

```bash
pip install pre-commit ruff
pre-commit install
pre-commit run --all-files
```

### Критерий готовности

- `pre-commit run --all-files` — проходит
- `ruff check .` — 0 errors
- `ruff format --check .` — 0 changes

---

## 8. Тестовые данные: setup вместо dependency on server data

**Статус:** Тесты зависят от существующих данных на сервере  
**Приоритет:** P2  
**Оценка:** 3–4 часа

### План

**Шаг 8.1:** Создать `tests/conftest.py` (или дополнить существующий) фикстурой `test_presentation`:

```python
@pytest.fixture(scope="module")
def test_presentation(api_client, auth_token) -> Generator[int, None, None]:
    """Создать презентацию для теста, удалить после."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = api_client.post(
        "/api/v1/presentation/create",
        json={"title": f"test_{uuid4().hex[:8]}", "template_id": 1765},
        headers=headers,
    )
    assert resp.status_code == 200
    pres_id = resp.json()["data"]["id"]
    yield pres_id
    api_client.delete(f"/api/v1/dashboard/presentation/{pres_id}", headers=headers)
```

**Шаг 8.2:** Перевести тесты с `first_presentation_id` на `test_presentation`.

**Шаг 8.3:** Для тестов, которым нужна презентация опредёленного состояния (в корзине, с N слайдами), создать специализированные фикстуры.

### Критерий готовности

- `grep -r 'page=1.*limit=1' tests/ | wc -l` — 0 (все через setup-фикстуру)
- Тесты работают на пустой БД (после регистрации есть хотя бы базовая презентация)

---

## 9. Обновление документации

**Статус:** README устарел (62 файла вместо 69), Allure-results не в .gitignore  
**Приоритет:** P2  
**Оценка:** 1 час

### План

**Шаг 9.1:** Поправить README:

```diff
- **Статистика:** 62 тест-файла, 1244 тестовых функции
+ **Статистика:** 69 тест-файлов (61 API + 8 UI), ~1279 тестовых функций
```

**Шаг 9.2:** Добавить `allure-results/` в `.gitignore`.

**Шаг 9.3:** Обновить профильный runbook проекта — добавить секцию про `pre-commit`, CI/CD и уточнить количество файлов.

### Критерий готовности

- `git check-ignore allure-results/` — возвращает `allure-results/`
- README содержит актуальные цифры

---

## 10. Модели: рефакторинг dashboard.py + orphan модели

**Статус:** `models/dashboard.py` — god object (14 зависимостей), orphan модели не используются  
**Приоритет:** P3  
**Оценка:** 2–3 часа

### План

**Шаг 10.1:** Проверить, какие модели реально используются:

```bash
for f in models/*.py; do
    name=$(basename $f .py)
    if [ "$name" = "__init__" ]; then continue; fi
    count=$(grep -rl "from models.$name\|import models.$name\|models\.$name" tests/ | wc -l)
    echo "$name: $count test files"
done
```

**Шаг 10.2:** Если модель не используется — закомментировать `# TODO: удалить, если не используется в тестах` и удалить через месяц, если не появилась необходимость.

**Шаг 10.3:** Разбить `models/dashboard.py` если содержит более 3 моделей, не связанных логически.

### Критерий готовности

- `models/cron.py` и другие orphan-модели либо используются, либо помечены к удалению
- `models/dashboard.py` не превышает 200 строк

---

## Матрица приоритетов и зависимостей

```
P0 ─ 1. CI/CD
      └── нет зависимостей

P1 ─ 2. Единая safe_request
      └── нет зависимостей

P1 ─ 3. Общие фикстуры
      └── нет зависимостей

P1 ─ 4. Ужесточение assert-диапазонов
      └── зависит от (2) — после единой safe_request

P1 ─ 5. Cleanup + изоляция
      └── зависит от (3) — использует общие фикстуры

P1 ─ 6. Function-scoped auth
      └── зависит от (5) — cleanup будет работать с function-scoped

P2 ─ 7. Линтер + pre-commit
      └── нет зависимостей, но лучше после (1) — CI будет его запускать

P2 ─ 8. Setup-данные
      └── зависит от (5) — использует cleanup

P2 ─ 9. Документация
      └── нет зависимостей

P3 ─ 10. Модели
      └── нет зависимостей
```

---

## Рекомендованный порядок выполнения

```mermaid
gantt
    title План улучшений
    dateFormat  YYYY-MM-DD
    section P0
    CI/CD                       :2026-05-11, 2d
    
    section P1
    safe_request                :2026-05-12, 1d
    Общие фикстуры              :2026-05-12, 1d
    Ужесточение assert          :2026-05-13, 2d
    Cleanup + изоляция          :2026-05-13, 2d
    Function-scoped auth        :2026-05-15, 2d
    
    section P2
    Линтер + pre-commit         :2026-05-16, 1d
    Setup-данные                :2026-05-16, 1d
    Документация                :2026-05-17, 0.5d
    
    section P3
    Модели                      :2026-05-17, 1d
```

**Итого:** ~13.5 рабочих дней (пересекающиеся задачи можно делать параллельно).

---

## Риски и блокеры

| Риск | Вероятность | Влияние | Митигация |
|------|------------|---------|-----------|
| После рефакторинга auth упадут тесты с shared state | Высокая | Среднее | Прогонять полный набор на stage до и после |
| function-scoped auth замедлит тесты | Средняя | Среднее | Кэширование токенов (1 запрос на процесс) |
| Ужесточение assert-диапазонов выявит скрытые баги API | Высокая | Низкое | Баги документировать, тесты → xfail |
| Нет доступа к GitLab для настройки CI/CD | Средняя | Критическое | Альтернатива: GitHub Actions (если зеркало) |
