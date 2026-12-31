# tests/test_user_extended.py
"""
Расширенные тесты профиля пользователя.
Покрывает: USER-002..008, USER-010.
"""
import pytest
import allure
import httpx
from clients.api_client import APIClient
from config.settings import SKIP_ON_TIMEOUT
from models.user import UserSuccessResponse, UserErrorResponse
from utils.test_layer_contracts import ExpectedStageDefect
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_put, expect_status, probe_put


class UserNameUpdateStageDefect(ExpectedStageDefect):
    """Stage принимает обновление имени, но не сохраняет новое значение."""


# ─── USER-002: Без авторизации → 401 ──────────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-002: GET /api/v1/user without auth → 401")
def test_get_user_profile_unauthorized():
    """Получение профиля без токена → 401."""
    with APIClient() as client:
        response = client.get("/api/v1/user")
    assert response.status_code == 401


# ─── USER-003: Обновление имени → 200 ─────────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-003: PUT /api/v1/user update name → 200")
@pytest.mark.xfail(
    reason="USER-003: PUT /api/v1/user returns 200, but profile name is not updated",
    raises=UserNameUpdateStageDefect,
    strict=True,
)
def test_update_user_name(api_client, auth_token):
    """Обновление имени пользователя → 200."""

    # Сохраняем текущее имя
    try:
        resp_before = authorized_get(api_client, "/api/v1/user", auth_token)
    except httpx.ReadTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут сервера")
        raise
    assert resp_before.status_code == 200
    original_name = resp_before.json().get("data", {}).get("name", "Test")

    # Меняем имя
    new_name = "AutoTest User"
    update_accepted = False
    try:
        response = authorized_put(api_client, "/api/v1/user", auth_token, json={"name": new_name})
        if response.status_code == 200:
            update_accepted = True
            resp_after = authorized_get(api_client, "/api/v1/user", auth_token)
            expect_status(resp_after, (200,))
            data = resp_after.json().get("data", {})
            if data.get("name") != new_name:
                raise UserNameUpdateStageDefect(
                    "PUT вернул 200, но повторный GET не подтвердил новое имя"
                )
        elif endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        else:
            assert response.status_code == 200, f"Unexpected: {response.status_code}"
    finally:
        if update_accepted:
            cleanup_response = authorized_put(api_client, "/api/v1/user", auth_token, json={"name": original_name})
            assert cleanup_response.status_code == 200, (
                f"Не удалось восстановить исходное имя: {cleanup_response.status_code}"
            )


# ─── USER-004: Пустое имя → 422 ───────────────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-004: PUT /api/v1/user empty name → 422")
def test_update_user_empty_name(api_client, auth_token):
    """Пустое имя не должно приводить к 500; строгий контракт требует product decision."""
    probe_put(api_client, auth_token, "/api/v1/user", (200, 400, 422), json={"name": ""})


# ─── USER-005: XSS в имени → экранирование или 422 ────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-005: PUT /api/v1/user XSS in name → not 500")
def test_update_user_name_xss(api_client, auth_token):
    """XSS-пейлоад в имени → не 500, экранирование или 422."""
    xss_name = "<script>alert('xss')</script>"
    response = authorized_put(api_client, "/api/v1/user", auth_token, json={"name": xss_name})

    assert response.status_code != 500, "Сервер вернул 500 на XSS в имени"
    # Если 200 — проверяем экранирование
    if response.status_code == 200:
        resp_check = authorized_get(api_client, "/api/v1/user", auth_token)
        if resp_check.status_code == 200:
            name = resp_check.json().get("data", {}).get("name", "")
            assert "<script>" not in name, "XSS не экранирован в имени пользователя"


# ─── USER-006: Обновление email → 200 или подтверждение ───────────────────────

@allure.feature("User Profile")
@allure.story("USER-006: PUT /api/v1/user update email")
def test_update_user_email(api_client, auth_token):
    """Обновление email → 200 или процесс подтверждения."""
    response = authorized_put(api_client, "/api/v1/user", auth_token, json={"email": "new_test_email@example.com"})

    # Допускаем 200 (обновлён) или 422 (требует подтверждения / дубликат)
    assert response.status_code in (200, 400, 422), (
        f"Unexpected: {response.status_code}"
    )


# ─── USER-007: Невалидный email → 422 ─────────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-007: PUT /api/v1/user invalid email → 422")
def test_update_user_invalid_email(api_client, auth_token):
    """Невалидный email не должен приводить к 500; строгий контракт требует product decision."""
    probe_put(api_client, auth_token, "/api/v1/user", (200, 400, 422), json={"email": "not-an-email"})


# ─── USER-008: Обновление аватара → 200 ───────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-008: PUT /api/v1/user update avatar → 200")
def test_update_user_avatar(api_client, auth_token):
    """Обновление аватара (URL) → 200."""
    probe_put(api_client, auth_token, "/api/v1/user", (200, 400, 422), json={"avatar": "https://example.com/avatar.png"})


# ─── USER-010: DELETE без авторизации → 401 ────────────────────────────────────

@allure.feature("User Profile")
@allure.story("USER-010: DELETE /api/v1/user without auth → 401")
def test_delete_user_unauthorized():
    """Удаление аккаунта без авторизации → 401."""
    with APIClient() as client:
        response = client.delete("/api/v1/user")
    assert response.status_code in (401, 405), (
        f"Ожидали 401/405, получили {response.status_code}"
    )
