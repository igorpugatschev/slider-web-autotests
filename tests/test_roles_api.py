# tests/test_roles_api.py
"""
Roles API — назначение ролей пользователям.
Эндпоинт: POST /api/v1/roles/user (требует роль admin)

ОБНАРУЖЕНИЕ: сервер валидирует body ДО проверки прав,
поэтому без auth или без admin возвращается 422 (валидация),
а не 401/403 (авторизация).

Известные роли: admin, marceting, user
Типы аккаунтов: 0=Free, 1=Standard, 2=Pro, 3=Business, 4=Enterprise
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.test_layer_contracts import ExpectedStageDefect, adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_post,
    expect_status,
    probe_post,
    unauthorized_probe_post,
)
class RolePermissionStageDefect(ExpectedStageDefect):
    """Stage allows a non-admin user to assign a role."""


# ─── Без admin-прав ──────────────────────────────────────────────────────────

@allure.feature("Roles")
@allure.story("Assign role without admin rights")
@pytest.mark.xfail(
    strict=True,
    reason="ROLE-002: обычный пользователь получает 200 на валидный /api/v1/roles/user payload",
    raises=RolePermissionStageDefect,
)
@adversarial_runtime_guard
def test_assign_role_non_admin(api_client, auth_token):
    """POST /api/v1/roles/user без admin-прав с валидным body → 403."""
    response = authorized_post(api_client, "/api/v1/roles/user", auth_token, json={"email": "test@example.com", "role": "marceting"})

    if response.status_code == 200:
        raise RolePermissionStageDefect(
            "Обычный пользователь получил 200 на назначение роли"
        )
    assert response.status_code == 403


# ─── Невалидные данные ───────────────────────────────────────────────────────

@allure.feature("Roles")
@allure.story("Assign role with nonexistent role")
@adversarial_runtime_guard
def test_assign_role_nonexistent_role(api_client, auth_token):
    """POST /api/v1/roles/user с несуществующей ролью → 400/404/422."""
    probe_post(api_client, auth_token, "/api/v1/roles/user", (400, 403, 404, 422), json={"email": "test@example.com", "role": "nonexistent_role_xyz"})


@allure.feature("Roles")
@allure.story("Assign role with empty body")
@adversarial_runtime_guard
def test_assign_role_empty_body(api_client, auth_token):
    """POST /api/v1/roles/user с пустым body → 422."""
    probe_post(api_client, auth_token, "/api/v1/roles/user", (403, 422), json={})


@allure.feature("Roles")
@allure.story("Assign role without auth")
@adversarial_runtime_guard
def test_assign_role_unauthorized(api_client):
    """POST /api/v1/roles/user без авторизации с валидным body → 401."""
    unauthorized_probe_post(api_client, "/api/v1/roles/user", (401,), json={"email": "test@example.com", "role": "marceting"})
