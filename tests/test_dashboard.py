# tests/test_dashboard.py
import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import (
    DashboardPresentationsResponse,
    DashboardTemplatesResponse,
    PreviewResponse,
    SendSupportRequest,
    SendSupportResponse,
    DashboardErrorResponse
)
from utils.api_steps import authorized_get, authorized_post, authorized_put, authorized_delete, expect_status

DASHBOARD_ENDPOINTS = {
    "presentations": "/api/v1/dashboard/presentation",
    "templates": "/api/v1/dashboard/templates"
}

@allure.feature("Dashboard")
@allure.story("Get personal presentations (title=my)")
def test_get_my_presentations(api_client, auth_token):
    params = {"page": 1, "limit": 12, "title": "my"}
    response = authorized_get(api_client, DASHBOARD_ENDPOINTS["presentations"], auth_token, params=params)
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True
    # data может быть списком или None — оба варианта допустимы

@allure.feature("Dashboard")
@allure.story("Get team presentations (title=team)")
def test_get_team_presentations(api_client, auth_token):
    params = {"page": 1, "limit": 12, "title": "team"}
    response = authorized_get(api_client, DASHBOARD_ENDPOINTS["presentations"], auth_token, params=params)
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True

@allure.feature("Dashboard")
@allure.story("Get trash presentations (title=trash)")
def test_get_trash_presentations(api_client, auth_token):
    params = {"page": 1, "limit": 12, "title": "trash"}
    response = authorized_get(api_client, DASHBOARD_ENDPOINTS["presentations"], auth_token, params=params)
    expect_status(response, (200,))
    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True

@allure.feature("Dashboard")
@allure.story("Get personal templates (title=my)")
def test_get_my_templates(api_client, auth_token):
    params = {"page": 1, "limit": 12, "title": "my"}
    response = authorized_get(api_client, DASHBOARD_ENDPOINTS["templates"], auth_token, params=params)
    expect_status(response, (200,))
    parsed = DashboardTemplatesResponse(**response.json())
    assert parsed.success is True

@allure.feature("Dashboard")
@allure.story("Send support message")
def test_send_support_message(api_client, auth_token):
    payload = {"category": "Тест", "message": "Автотест", "title": "Поддержка"}
    response = authorized_post(api_client, "/api/v1/dashboard/send_support", auth_token, json=payload)
    expect_status(response, (200,))
    parsed = SendSupportResponse(**response.json())
    assert parsed.success is True
    assert "Сообщение отправлено" in parsed.data.get("description", "")

@allure.feature("Dashboard")
@allure.story("Unauthorized access → 401")
def test_dashboard_unauthorized():
    with APIClient() as client:
        response = client.get("/api/v1/dashboard/presentation?page=1&limit=12&title=my")
    assert response.status_code == 401
    DashboardErrorResponse(**response.json())
    assert "Access is denied" in response.json()["error"]

# --- Тесты, требующие существующей презентации ---
@pytest.fixture(scope="session")
def sample_presentation_id(api_client, auth_token) -> int:
    """Получить ID первой личной презентации для операций delete/restore/preview."""
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (200,))
    data = response.json()
    presentations = data.get("data")
    if presentations and isinstance(presentations, list) and len(presentations) > 0:
        return presentations[0]["id"]
    pytest.skip("Нет личных презентаций для тестирования операций")

@allure.feature("Dashboard")
@allure.story("Preview presentation")
def test_preview_presentation(api_client, auth_token, sample_presentation_id):
    response = authorized_get(api_client, f"/api/v1/preview-{sample_presentation_id}", auth_token)
    expect_status(response, (200,))
    parsed = PreviewResponse(**response.json())
    assert parsed.success is True
    # data может быть null (если презентация не найдена), но валидация пройдёт

@allure.feature("Dashboard")
@allure.story("Delete presentation (soft delete → move to trash)")
def test_delete_presentation(api_client, auth_token, sample_presentation_id):
    response = authorized_delete(api_client, f"/api/v1/dashboard/presentation/{sample_presentation_id}", auth_token)
    expect_status(response, (200,))
    assert response.json()["success"] is True

@allure.feature("Dashboard")
@allure.story("Restore presentation from trash")
def test_restore_presentation(api_client, auth_token, sample_presentation_id):
    # Убедимся, что презентация в корзине (удалим, если нужно)
    authorized_delete(api_client, f"/api/v1/dashboard/presentation/{sample_presentation_id}", auth_token)
    # Восстанавливаем
    response = authorized_put(api_client, f"/api/v1/dashboard/presentation/{sample_presentation_id}", auth_token)
    expect_status(response, (200,))
    assert response.json()["success"] is True