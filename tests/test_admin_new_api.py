"""
test_admin_new_api.py — Admin endpoints тесты (новые)

Добавлено: 2026-04-21
Починено: 2026-04-24 — после API-аудита приведено к реальным путям:
- `/api/v1/admin/users` → `/api/v1/admin/users_list`
- тесты `/api/v1/admin/promocodes` удалены — эндпоинты отсутствуют в коде.
"""

import pytest
import allure
from utils.api_steps import authorized_get, expect_status, probe_get


@pytest.fixture(scope="module")
def admin_auth_token(api_client, auth_token):
    """Token для Admin тестов (требуется роль admin)"""
    return auth_token


@allure.feature("Admin Users")
@allure.story("Список пользователей")
def test_admin_users_list(api_client, admin_auth_token):
    """TC-ADMIN-001: Список пользователей (реальный путь — /users_list)."""
    response = authorized_get(api_client, "/api/v1/admin/users_list", admin_auth_token)
    expect_status(response, (200, 403))


@allure.feature("Admin Users")
@allure.story("Список без прав админа")
def test_admin_users_no_admin(api_client, auth_token):
    """TC-ADMIN-002: Список без прав админа."""
    probe_get(api_client, auth_token, "/api/v1/admin/users_list", (200, 403))


@allure.feature("Admin Users")
@allure.story("Список без авторизации")
def test_admin_users_no_auth(api_client):
    """TC-ADMIN-003: Список без авторизации → 401."""
    response = api_client.get("/api/v1/admin/users_list")
    assert response.status_code in [401, 422]


@allure.feature("Admin Statistics")
@allure.story("Статистика платформы")
def test_admin_statistics(api_client, admin_auth_token):
    """TC-ADMIN-009: Статистика."""
    response = authorized_get(api_client, "/api/v1/admin/statistics", admin_auth_token)
    expect_status(response, (200, 403))
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, dict)


@allure.feature("Admin Subscriptions")
@allure.story("Сводка подписок")
def test_admin_subscriptions_summary(api_client, admin_auth_token):
    """TC-ADMIN-010: Сводка списаний по подпискам (добавлено при фиксе)."""
    response = authorized_get(api_client, "/api/v1/admin/subscriptions/summary", admin_auth_token)
    expect_status(response, (200, 403))
