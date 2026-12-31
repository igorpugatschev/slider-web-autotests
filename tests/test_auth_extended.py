# tests/test_auth_extended.py
"""
Расширенные тесты авторизации.
Покрывает: AUTH-009, AUTH-010, AUTH-013..015, AUTH-016..020.
"""
import pytest
import allure
import httpx
from clients.api_client import APIClient
from config.settings import get_valid_credentials, SKIP_ON_RATE_LIMIT, SKIP_ON_TIMEOUT
from models.auth import (
    AuthSuccessResponse,
    AuthErrorResponse,
    ValidationErrorResponse,
    RefreshSuccessResponse,
)
from utils.api_steps import authorized_get, expect_status

VALID_CREDENTIALS = get_valid_credentials()


@allure.feature("Authentication")
@allure.story("AUTH-T03: protected resource rejects missing credentials")
def test_protected_resource_without_auth_returns_typed_401_without_payload(api_client):
    response = api_client.get("/api/v1/auth/token/verify")
    payload = response.json()

    assert response.status_code == 401
    assert set(payload) == {"detail"}
    assert isinstance(payload["detail"], str) and payload["detail"]
    assert not {
        "data",
        "resource",
        "resources",
        "presentation",
        "presentations",
        "user",
        "token",
        "access_token",
        "refresh_token",
    } & set(payload)


# ─── AUTH-009, AUTH-010: Граничные значения email ──────────────────────────────

BOUNDARY_EMAIL_CASES = [
    pytest.param(
        {"email": "user @example.com", "password": "ValidPass123!"},
        id="email_with_space",
    ),
    pytest.param(
        {"email": "a" * 245 + "@test.com", "password": "ValidPass123!"},
        id="email_254_chars",
    ),
]


@allure.feature("Authentication")
@allure.story("AUTH-009/010: Boundary email values → 401 or 422")
@pytest.mark.parametrize("payload", BOUNDARY_EMAIL_CASES)
def test_auth_login_boundary_email(api_client, payload):
    """Граничные значения email: пробелы, максимальная длина."""
    response = api_client.post("/api/v1/auth/login", json=payload)
    assert response.status_code in (401, 422), (
        f"Ожидали 401/422, получили {response.status_code}"
    )


# ─── AUTH-013..015: Негативные сценарии refresh token ──────────────────────────

@allure.feature("Authentication")
@allure.story("AUTH-013: Refresh with invalid token → 401")
def test_auth_refresh_invalid_token(api_client):
    """Refresh с невалидным refresh_token → 401."""
    response = api_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": "invalid.token.value.here"},
    )
    assert response.status_code == 401


@allure.feature("Authentication")
@allure.story("AUTH-014: Refresh with expired token → 401")
def test_auth_refresh_expired_token(api_client):
    """Refresh с заведомо просроченным токеном → 401."""
    # JWT с истёкшим exp (сгенерированный вручную, невалидная подпись)
    expired_token = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxIiwiZXhwIjoxNjAwMDAwMDAwfQ."
        "invalid_signature"
    )
    response = api_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": expired_token},
    )
    assert response.status_code == 401


@allure.feature("Authentication")
@allure.story("AUTH-015: Refresh without body → 422")
def test_auth_refresh_empty_body(api_client):
    """Refresh без body → 422."""
    response = api_client.post("/api/v1/auth/refresh", json={})
    assert response.status_code in (400, 422), (
        f"Ожидали 400/422, получили {response.status_code}"
    )


# ─── AUTH-016..020: Проверка JWT (GET /api/v1/auth) ────────────────────────────

@allure.feature("Authentication")
@allure.story("AUTH-016: Valid Bearer token on protected resource → 200")
def test_auth_check_valid_token(api_client, auth_token):
    """Запрос к защищённому ресурсу с валидным Bearer token → 200."""
    try:
        response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 1, "title": "my"})
    except httpx.ReadTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут сервера")
        raise
    assert response.status_code == 200


@allure.feature("Authentication")
@allure.story("AUTH-017: No Authorization header → 401")
def test_auth_check_no_header(api_client):
    """Защищённый ресурс без заголовка Authorization → 401."""
    response = api_client.get(
        "/api/v1/dashboard/presentation",
        params={"page": 1, "limit": 1, "title": "my"},
    )
    assert response.status_code == 401


@allure.feature("Authentication")
@allure.story("AUTH-018: Corrupted JWT → 401")
def test_auth_check_corrupted_jwt(api_client):
    """Запрос к защищённому ресурсу с повреждённым JWT → 401."""
    headers = {"Authorization": "Bearer invalid.jwt.token"}
    response = api_client.get(
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 1, "title": "my"},
    )
    assert response.status_code == 401


@allure.feature("Authentication")
@allure.story("AUTH-019: Expired JWT → 401")
def test_auth_check_expired_jwt(api_client):
    """Запрос к защищённому ресурсу с истекшим access_token → 401."""
    expired_jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxIiwiZXhwIjoxNjAwMDAwMDAwLCJpc3MiOiJzbGlkZXItYXV0aCJ9."
        "fake_signature"
    )
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", expired_jwt, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (401,))


@allure.feature("Authentication")
@allure.story("AUTH-020: Modified JWT payload → 401")
def test_auth_check_modified_jwt(api_client, auth_token):
    """Запрос к защищённому ресурсу с модифицированным payload JWT → 401."""
    parts = auth_token.split(".")
    if len(parts) == 3:
        modified_payload = parts[1][:-1] + ("A" if parts[1][-1] != "A" else "B")
        tampered = f"{parts[0]}.{modified_payload}.{parts[2]}"
    else:
        tampered = auth_token + "tampered"
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", tampered, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (401,))
