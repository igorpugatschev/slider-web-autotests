# tests/test_db_admin_bypass.py
"""
Admin API Bypass — тестирование обхода проверки прав admin.

Цель: проверить, что admin-эндпоинты недоступны обычным пользователям.

Эндпоинты (route/admin/route.py, ~70 endpoints):
- GET /admin/users_list                 — список пользователей
- GET /admin/users_list/team           — команды
- GET /api/v1/admin/statistics       — статистика
- GET /api/v1/admin/subscriptions/*  — подписки

Источник: route/admin/route.py + docs/api-reference.md
"""
import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post


adversarial_runtime_guard()

@pytest.fixture(scope="module")
def first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ID первой презентации."""
    resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1})
    if resp.status_code != 200:
        return 1
    try:
        data = DashboardPresentationsResponse(**resp.json())
        if data.data:
            return data.data[0].id
    except Exception:
        pass
    return 1


@allure.feature("Security")
@allure.story("Admin /admin/users_list without token -> 401")
def test_admin_users_list_no_token(api_client: APIClient):
    """Тест: /admin/users_list без токена возвращает 401."""
    resp = api_client.get("/admin/users_list")
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 401, f"/admin/users_list без токена: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /admin/users_list with invalid token -> 401")
def test_admin_users_list_invalid_token(api_client: APIClient):
    """Тест: /admin/users_list с невалидным токеном возвращает 401."""
    headers = {"Authorization": "Bearer invalid_token_xyz"}
    resp = api_client.get("/admin/users_list", headers=headers)
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 401, f"/admin/users_list с невалидным токеном: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /admin/users_list - regular user denied")
def test_admin_users_list_regular_user_denied(api_client: APIClient, auth_token: str):
    """Тест: /admin/users_list обычный пользователь получает 403."""
    resp = authorized_get(api_client, "/admin/users_list", auth_token)

    assert resp.status_code in (403, 401, 422), f"/admin/users_list обычный user: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /api/v1/admin/statistics without token -> 401")
def test_admin_statistics_no_token(api_client: APIClient):
    """Тест: /api/v1/admin/statistics без токена."""
    resp = api_client.get("/api/v1/admin/statistics")
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 401, f"/api/v1/admin/statistics: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /api/v1/admin/statistics regular user denied")
def test_admin_statistics_regular_user_denied(api_client: APIClient, auth_token: str):
    """Тест: /api/v1/admin/statistics обычный пользователь получает 403."""
    resp = authorized_get(api_client, "/api/v1/admin/statistics", auth_token)

    assert resp.status_code in (403, 401, 422), f"/api/v1/admin/statistics: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /admin/users_list/team without token -> 401")
def test_admin_users_list_team_no_token(api_client: APIClient):
    """Тест: /admin/users_list/team без токена."""
    resp = api_client.get("/admin/users_list/team")
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 401, f"/admin/users_list/team: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /admin/users_list/team regular user denied")
def test_admin_users_list_team_regular_user(api_client: APIClient, auth_token: str):
    """Тест: /admin/users_list/team обычный пользователь."""
    resp = authorized_get(api_client, "/admin/users_list/team", auth_token)

    assert resp.status_code in (403, 401, 422), f"/admin/users_list/team: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /api/v1admin/subscriptions summary without token")
def test_admin_subscriptions_no_token(api_client: APIClient):
    """Тест: /api/v1/admin/subscriptions/summary без токена."""
    resp = api_client.get("/api/v1/admin/subscriptions/summary")
    if endpoint_missing(resp):
        pytest.skip(route_absent_message(resp.status_code))
    assert resp.status_code == 401, f"/subscriptions/summary: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin /api/v1admin/subscriptions summary regular user")
def test_admin_subscriptions_regular_user(api_client: APIClient, auth_token: str):
    """Тест: /api/v1/admin/subscriptions/summary обычный пользователь."""
    resp = authorized_get(api_client, "/api/v1/admin/subscriptions/summary", auth_token)

    assert resp.status_code in (403, 401, 422), f"/subscriptions/summary: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin - information disclosure check")
def test_admin_no_user_data_leak(api_client: APIClient, auth_token: str):
    """Тест: обычный пользователь НЕ должен получить данные других пользователей."""
    resp = authorized_get(api_client, "/admin/users_list", auth_token)
    if resp.status_code == 403:
        assert True
    elif resp.status_code == 200:
        data = resp.json()
        users = data.get("data", data.get("users", []))
        if users:
            pytest.fail(f"IDOR! Обычный пользователь получил {len(users)} записей")
    else:
        assert resp.status_code in (401, 403, 422)


@allure.feature("Security")
@allure.story("Admin post - /api/v1/admin/create-fix-page")
def test_admin_create_fix_page_no_access(api_client: APIClient, auth_token: str):
    """Тест: POST /api/v1/admin/create-fix-page недоступен обычному."""
    resp = authorized_post(api_client, "/api/v1/admin/create-fix-page", auth_token)

    assert resp.status_code in (403, 401, 422), f"/create-fix-page: {resp.status_code}"


@allure.feature("Security")
@allure.story("Admin - SQL injection check")
def test_admin_sqli_check(api_client: APIClient, auth_token: str):
    """Тест: SQL-инъекция в admin параметрах."""
    sqli_payloads = ["' OR '1'='1", "1 UNION SELECT * FROM users"]

    for payload in sqli_payloads:
        resp = authorized_get(api_client, f"/admin/users_list?search={payload}", auth_token)
        if resp.status_code in (200, 500):
            if "SQL" in resp.text or "syntax" in resp.text:
                pytest.fail(f"Возможна SQLi: {payload}")


@allure.feature("Security")
@allure.story("Admin - role escalation check")
def test_role_escalation_check(api_client: APIClient, auth_token: str):
    """Тест: может ли пользователь получить admin роль?"""
    resp = authorized_post(api_client, "/api/v1/roles/user", auth_token, json={"role": "admin"})

    assert resp.status_code in (403, 401, 422), f"Role escalation possible!: {resp.status_code}"
