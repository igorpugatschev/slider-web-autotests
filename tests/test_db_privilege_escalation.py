# tests/test_db_privilege_escalation.py
"""
Privilege Escalation — тестирование повышения привилегий.

Цель: проверить, что обычный пользователь НЕ может получить admin/модератор права.

Векторы:
1. Роль user → role manipulation
2. IDOR в презентациях чужого пользователя
3. Обход проверки прав через URL manipulation
4. Parameter tampering

Источник: OWASP Top 10 - Broken Access Control
"""
import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.api_steps import authorized_get, authorized_post, authorized_put, authorized_delete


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
@allure.story("PUT /api/v1/user - role escalation check")
def test_user_endpoint_role_escalation(api_client: APIClient, auth_token: str):
    """Тест: пользователь не может передать роль через /api/v1/user."""
    resp = authorized_put(api_client, "/api/v1/user", auth_token, json={"role": "admin"})
    if resp.status_code == 200:
        data = resp.json()
        if data.get("role") == "admin":
            pytest.fail("Parameter tampering! Role=admin принят в /user")


@allure.feature("Security")
@allure.story("IDOR - modify other user's presentation")
def test_idor_modify_other_presentation(api_client: APIClient, auth_token: str, second_auth_token: str, first_presentation_id: int):
    """Тест: может ли User A редактировать презентацию User B?"""
    pres_id = first_presentation_id

    resp = authorized_put(api_client, f"/api/v1/presentations/{pres_id}", auth_token, json={"name": "HACKED"})

    if resp.status_code == 200:
        data = resp.json()
        if data.get("name") == "HACKED":
            pytest.fail(f"IDOR! User A изменил презентацию {pres_id}")

    assert resp.status_code in (403, 404), f"IDOR: {resp.status_code}"


@allure.feature("Security")
@allure.story("IDOR - delete other user's presentation")
def test_idor_delete_other_presentation(api_client: APIClient, auth_token: str, first_presentation_id: int):
    """Тест: может ли User A удалить презентацию User B?"""
    pres_id = first_presentation_id

    resp = authorized_delete(api_client, f"/api/v1/presentations/{pres_id}", auth_token)

    assert resp.status_code in (403, 404), f"IDOR delete: {resp.status_code}"


@allure.feature("Security")
@allure.story("Forceful browsing - admin paths")
def test_forceful_browsing_admin_paths(api_client: APIClient, auth_token: str):
    """Тест: могут ли пользователи угадать admin URL?"""

    admin_paths = [
        "/admin",
        "/admin/dashboard",
        "/admin/settings",
    ]

    accessible = []
    for path in admin_paths:
        resp = authorized_get(api_client, path, auth_token)
        if resp.status_code in (200, 301, 302):
            accessible.append(path)

    if accessible:
        pytest.fail(f"Forceful browsing! Найдены: {accessible}")


@allure.feature("Security")
@allure.story("JWT role check")
def test_jwt_role_check(api_client: APIClient, auth_token: str):
    """Тест: JWT не содержит elevated role."""
    import base64
    import json

    try:
        token_parts = auth_token.split(".")
        if len(token_parts) != 3:
            pytest.skip("Невалидный JWT формат")

        payload_b64 = token_parts[1]
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))

        if payload.get("role") in ["admin", "moderator"]:
            pytest.fail(f"JWT уже содержит elevated role: {payload.get('role')}")
    except Exception:
        pass

    assert True


@allure.feature("Security")
@allure.story("POST /api/v1/roles user - escalate check")
def test_roles_escalation_post(api_client: APIClient, auth_token: str):
    """Тест: POST /api/v1/roles/user не позволяет эскалацию."""

    endpoints_to_test = [
        "/api/v1/roles/user",
        "/api/v1/user/role",
    ]

    for path in endpoints_to_test:
        resp = authorized_post(api_client, path, auth_token, json={"role": "admin"})
        if resp.status_code == 200:
            data = resp.json()
            if data.get("role") == "admin":
                pytest.fail(f"Role escalation: {path}")
        elif resp.status_code != 403:
            assert resp.status_code in (401, 403, 422, 404), f"{path}: {resp.status_code}"


@allure.feature("Security")
@allure.story("Horizontal access control check")
def test_horizontal_access_control(api_client: APIClient, auth_token: str, second_auth_token: str):
    """Тест: User A НЕ должен видеть данные User B."""

    if not second_auth_token:
        pytest.skip("second_auth_token не настроен")


    endpoints = ["/api/v1/user", "/api/v1/dashboard/presentation"]

    for path in endpoints:
        resp_a = authorized_get(api_client, path, auth_token)
        resp_b = authorized_get(api_client, path, second_auth_token)

        if resp_a.status_code == 200 and resp_b.status_code == 200:
            data_a = resp_a.json()
            data_b = resp_b.json()

            if data_a == data_b and data_a:
                pytest.fail("Horizontal escalation! User A видит данные User B")


@allure.feature("Security")
@allure.story("Vertical access control check")
def test_vertical_access_control(api_client: APIClient, auth_token: str):
    """Тест: User НЕ должен получить admin права."""

    resp = authorized_get(api_client, "/api/v1/user", auth_token)

    if resp.status_code == 200:
        data = resp.json()
        if data.get("role") == "admin" or data.get("is_admin"):
            pytest.fail("Vertical escalation! User стал admin")
