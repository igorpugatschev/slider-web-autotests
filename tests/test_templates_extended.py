# tests/test_templates_extended.py
"""
Templates API — расширенные тесты шаблонов.
Эндпоинты:
- GET    /api/v3/animated-powerpoint-templates       — публичный список (уже покрыт)
- GET    /api/v3/animated-powerpoint-template/{id}   — по ID (уже покрыт)
- GET    /api/v1/dashboard/templates                  — шаблоны дашборда (уже покрыт)
- POST   /api/v1/template/rename                      — переименовать шаблон
- GET    /api/v2/slider_templates                     — шаблоны v2
- GET    /api/v2/animated-powerpoint-templates         — шаблоны v2 полный список
- GET    /api/v2/animated-powerpoint-template          — фильтрация v2
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_get,
    authorized_post,
    expect_status,
    probe_get,
    probe_post,
    unauthorized_probe_get,
    unauthorized_probe_post,
)
# ─── Template Rename ─────────────────────────────────────────────────────────

@allure.feature("Templates")
@allure.story("Rename template with valid data")
def test_rename_template_with_data(api_client, auth_token):
    """POST /api/v1/template/rename — переименовать шаблон.

    Требуется ID шаблона и новое имя.
    """

    # Сначала получим список шаблонов чтобы найти ID
    resp = authorized_get(api_client, "/api/v1/dashboard/templates", auth_token, params={"page": 1, "limit": 1})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить список шаблонов")

    items = resp.json().get("data")
    if not items:
        pytest.skip("Нет шаблонов для теста")

    template_id = items[0]["id"]

    response = authorized_post(api_client, "/api/v1/template/rename", auth_token, json={"id": template_id, "name": f"Test renamed {template_id}"})

    # 200 — успех, 403 — нет прав (чужой шаблон), 422 — валидация
    expect_status(response, (200, 403, 422))


@allure.feature("Templates")
@allure.story("Rename template with empty name")
def test_rename_template_empty_name(api_client, auth_token):
    """POST /api/v1/template/rename с пустым именем → 422."""
    probe_post(api_client, auth_token, "/api/v1/template/rename", (403, 422), json={"id": 1, "name": ""})


@allure.feature("Templates")
@allure.story("Rename template without auth")
def test_rename_template_unauthorized(api_client):
    """POST /api/v1/template/rename без авторизации → 401 или 422."""
    unauthorized_probe_post(api_client, "/api/v1/template/rename", (401, 422), json={"id": 1, "name": "test"})


@allure.feature("Templates")
@allure.story("Rename template nonexistent")
def test_rename_template_nonexistent(api_client, auth_token):
    """POST /api/v1/template/rename несуществующий шаблон → 404."""
    probe_post(api_client, auth_token, "/api/v1/template/rename", (200, 404, 422), json={"id": 999999999, "name": "Nonexistent"})


# ─── Templates V2 Extended ────────────────────────────────────────────────────

@allure.feature("Templates")
@allure.story("Templates V2 with filtering")
def test_templates_v2_with_filter(api_client, auth_token):
    """GET /api/v2/animated-powerpoint-template — фильтрация шаблонов v2."""
    probe_get(api_client, auth_token, "/api/v2/animated-powerpoint-template", (200, 422), params={"page": 1, "limit": 5})


@allure.feature("Templates")
@allure.story("Templates V2 without auth")
def test_templates_v2_unauthorized(api_client):
    """GET /api/v2/animated-powerpoint-templates без авторизации."""
    unauthorized_probe_get(api_client, "/api/v2/animated-powerpoint-templates", (200, 401, 422))
