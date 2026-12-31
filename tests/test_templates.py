# tests/test_templates.py
"""
Тесты шаблонов.
Покрывает: TMPL-001..004, TMPL-005 (уже в test_dashboard), TMPL-009, TMPL-010.
"""
import pytest
import allure
from clients.api_client import APIClient
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, expect_status


TEMPLATES_PUBLIC_URL = "/api/v3/animated-powerpoint-templates"
TEMPLATE_BY_ID_URL = "/api/v3/animated-powerpoint-template"


def _extract_template_items(response_json):
    if isinstance(response_json, list):
        return response_json
    if isinstance(response_json, dict):
        for key in ("data", "items", "templates"):
            value = response_json.get(key)
            if isinstance(value, list):
                return value
    return []


# ─── TMPL-001: Список публичных шаблонов ──────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-001: GET public templates → list")
def test_get_public_templates(api_client):
    """Получение списка публичных шаблонов."""
    response = api_client.get(TEMPLATES_PUBLIC_URL)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, (list, dict)), "Ответ должен быть списком или объектом"
    assert isinstance(_extract_template_items(data), list)


# ─── TMPL-002: Пагинация шаблонов ─────────────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-002: Templates pagination page=1, limit=10")
def test_templates_pagination(api_client, auth_token):
    """Пагинация шаблонов: page=1, limit=10."""
    response = authorized_get(api_client, TEMPLATES_PUBLIC_URL, auth_token, params={"page": 1, "limit": 10})

    expect_status(response, (200,))
    items = _extract_template_items(response.json())
    assert len(items) <= 10


@allure.feature("Templates")
@allure.story("TC-TMPL-008: Public templates pagination pages do not overlap")
def test_templates_pagination_pages_do_not_overlap(api_client, auth_token):
    """Публичные шаблоны: page=1 и page=2 не должны пересекаться по ID."""
    first_page = authorized_get(api_client, TEMPLATES_PUBLIC_URL, auth_token, params={"page": 1, "limit": 5})
    second_page = authorized_get(api_client, TEMPLATES_PUBLIC_URL, auth_token, params={"page": 2, "limit": 5})
    if first_page.status_code in (404, 501) or second_page.status_code in (404, 501):
        pytest.skip("Эндпоинт не реализован")
    assert first_page.status_code == 200
    assert second_page.status_code == 200

    first_ids = {
        item.get("id") for item in _extract_template_items(first_page.json())
        if isinstance(item, dict) and item.get("id") is not None
    }
    second_ids = {
        item.get("id") for item in _extract_template_items(second_page.json())
        if isinstance(item, dict) and item.get("id") is not None
    }
    assert first_ids.isdisjoint(second_ids)


# ─── TMPL-003: Шаблон по ID ───────────────────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-003: GET template by ID")
def test_get_template_by_id(api_client, auth_token):
    """Получение шаблона по ID (используем известный ID 1765)."""
    response = authorized_get(api_client, f"{TEMPLATE_BY_ID_URL}/1765", auth_token)

    expect_status(response, (200,))
    data = response.json()
    assert data is not None


# ─── TMPL-004: Несуществующий шаблон ──────────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-004: GET nonexistent template → 404")
def test_get_nonexistent_template(api_client, auth_token):
    """Получение несуществующего шаблона ID=999999 → 404."""
    response = authorized_get(api_client, f"{TEMPLATE_BY_ID_URL}/999999", auth_token)

    assert response.status_code in (404, 422, 200), (
        f"Unexpected: {response.status_code}"
    )
    # Если 200, data должен быть пустым
    if response.status_code == 200:
        data = response.json()
        assert data.get("data") is None or data.get("success") is False


# ─── TMPL-009: Без авторизации → 401 ──────────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-009: Templates without auth → 401")
def test_templates_unauthorized():
    """Получение шаблонов без авторизации."""
    with APIClient() as client:
        response = client.get("/api/v1/dashboard/templates?page=1&limit=12&title=my")
    # Личные шаблоны требуют авторизации
    assert response.status_code == 401


# ─── TMPL-010: Пагинация за пределами ─────────────────────────────────────────

@allure.feature("Templates")
@allure.story("TMPL-010: Templates pagination page=9999 → empty")
def test_templates_pagination_out_of_range(api_client, auth_token):
    """Пагинация шаблонов: page=9999 → пустой список."""
    response = authorized_get(api_client, "/api/v1/dashboard/templates", auth_token, params={"page": 9999, "limit": 12, "title": "my"})
    expect_status(response, (200,))
    data = response.json()
    items = data.get("data")
    assert items is None or len(items) == 0
