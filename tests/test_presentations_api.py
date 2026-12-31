# tests/test_presentations_api.py
"""
Тесты API презентаций: ссылки, приватность, SEO, история, превью по share_link.
Новые эндпоинты из Postman-коллекции.
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.api_steps import authorized_get, authorized_post, expect_status, probe_get, probe_post


@pytest.fixture(scope="module")
def first_presentation_id(api_client, auth_token) -> int:
    """Получить ID первой презентации."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    if resp.status_code != 200:
        pytest.skip("Не удалось получить презентации")
    items = resp.json().get("data")
    if not items:
        pytest.skip("Нет презентаций")
    return items[0]["id"]


# ─── Presentation Link ────────────────────────────────────────────────────────

@allure.feature("Presentations")
@allure.story("Get sharing link for presentation")
def test_get_presentation_link(api_client, auth_token, first_presentation_id):
    """GET /api/v1/presentation/link → ссылка для шаринга."""
    probe_get(api_client, auth_token, "/api/v1/presentation/link", (200, 422), params={"id": first_presentation_id})


# ─── Privacy Settings ─────────────────────────────────────────────────────────

@allure.feature("Presentations")
@allure.story("Get privacy settings for presentation")
def test_get_presentation_privacy(api_client, auth_token, first_presentation_id):
    """GET /api/v1/presentation/settings/private → настройки приватности."""
    response = authorized_get(api_client, "/api/v1/presentation/settings/private", auth_token, params={"id": first_presentation_id})

    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


# ─── SEO Data ─────────────────────────────────────────────────────────────────

@allure.feature("Presentations")
@allure.story("Get SEO data for presentations")
def test_get_presentation_seo(api_client, auth_token):
    """GET /api/v1/presentation/seo → SEO-данные с пагинацией."""
    probe_get(api_client, auth_token, "/api/v1/presentation/seo", (200,), params={"page": 1, "limit": 10})


# ─── Presentation History ─────────────────────────────────────────────────────

@allure.feature("Presentations")
@allure.story("Record action in presentation history")
def test_presentation_history(api_client, auth_token, first_presentation_id):
    """POST /api/v1/presentation/history → запись действия."""
    probe_post(api_client, auth_token, "/api/v1/presentation/history", (200, 201, 422), json={"presentation_id": first_presentation_id, "action": "view"})


# ─── Dashboard Menu ───────────────────────────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("Get dashboard menu")
def test_get_dashboard_menu(api_client, auth_token):
    """GET /api/v1/dashboard/menu → меню дашборда по роли."""
    response = authorized_get(api_client, "/api/v1/dashboard/menu", auth_token)
    expect_status(response, (200,))
    data = response.json()
    # Для обычного пользователя меню может быть пустым (success=false, "No additional menu")
    assert isinstance(data, dict)


# ─── Slider Templates (title=slider) ──────────────────────────────────────────

@allure.feature("Dashboard")
@allure.story("Get Slider templates (title=slider)")
def test_get_slider_templates(api_client, auth_token):
    """GET /api/v1/dashboard/templates?title=slider → шаблоны Slider."""
    response = authorized_get(api_client, "/api/v1/dashboard/templates", auth_token, params={"page": 1, "limit": 12, "title": "slider"})
    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


# ─── Templates V2 ─────────────────────────────────────────────────────────────

@allure.feature("Templates")
@allure.story("Get templates V2 (public)")
def test_get_templates_v2(api_client, auth_token):
    """GET /api/v2/slider_templates → список шаблонов V2."""
    probe_get(api_client, auth_token, "/api/v2/slider_templates", (200,))


# ─── User Account & Volume ────────────────────────────────────────────────────

@allure.feature("User Profile")
@allure.story("Get cached user profile (Redis)")
def test_get_user_account_cached(api_client, auth_token):
    """GET /api/v1/account → кешированный профиль."""
    probe_get(api_client, auth_token, "/api/v1/account", (200,))


@allure.feature("User Profile")
@allure.story("Get user storage volume")
def test_get_user_volume(api_client, auth_token):
    """GET /api/v1/user/volume → информация о хранилище."""
    probe_get(api_client, auth_token, "/api/v1/user/volume", (200,))
