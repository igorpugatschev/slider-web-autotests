# tests/test_security_extended.py
"""
Расширенные тесты безопасности.
Покрывает: SEC-005, SEC-008, SEC-010, SEC-011, SEC-014.
"""
import pytest
import allure
from clients.api_client import APIClient
from config.settings import BASE_URL
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.api_steps import authorized_get, authorized_put, expect_status


adversarial_runtime_guard()

# ─── SEC-005: XSS в имени пользователя ────────────────────────────────────────

@allure.feature("Security")
@allure.story("SEC-005: XSS in user name → not 500")
def test_xss_in_user_name(api_client, auth_token):
    """XSS в имени пользователя → не 500."""
    xss_payloads = [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        '"><svg onload=alert(1)>',
    ]
    for payload in xss_payloads:
        response = authorized_put(api_client, "/api/v1/user", auth_token, json={"name": payload})

        assert response.status_code != 500, (
            f"Сервер вернул 500 на XSS пейлоад: {payload}"
        )


# ─── SEC-008: SQLi в поиске презентаций ───────────────────────────────────────

SQLI_SEARCH_PAYLOADS = [
    "' OR '1'='1",
    "'; DROP TABLE users; --",
    "1 UNION SELECT null,null--",
    "' AND SLEEP(5)--",
]


@allure.feature("Security")
@allure.story("SEC-008: SQLi in presentation search → not 500")
@pytest.mark.parametrize("sqli_payload", SQLI_SEARCH_PAYLOADS)
def test_sqli_in_presentation_search(api_client, auth_token, sqli_payload):
    """SQL injection в поиске презентаций → не 500, нет утечки."""
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 12, "title": sqli_payload})
    assert response.status_code != 500, (
        f"Сервер вернул 500 на SQLi пейлоад: {sqli_payload}"
    )
    # Проверяем отсутствие утечки БД
    text = response.text.lower()
    assert not ("sql" in text and "syntax" in text), (
        f"Утечка SQL в ответе на пейлоад: {sqli_payload}"
    )


# ─── SEC-010: JWT подмена payload ──────────────────────────────────────────────

@allure.feature("Security")
@allure.story("SEC-010: Tampered JWT → 401")
def test_tampered_jwt(api_client, auth_token):
    """Модифицированный JWT payload → 401."""
    parts = auth_token.split(".")
    if len(parts) != 3:
        pytest.skip("Токен не в формате JWT")

    # Меняем последний символ payload
    modified_payload = parts[1][:-1] + ("X" if parts[1][-1] != "X" else "Y")
    tampered = f"{parts[0]}.{modified_payload}.{parts[2]}"

    response = authorized_get(api_client, "/api/v1/dashboard/presentation", tampered, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (401,))


# ─── SEC-011: Просроченный JWT ─────────────────────────────────────────────────

@allure.feature("Security")
@allure.story("SEC-011: Expired JWT → 401")
def test_expired_jwt(api_client):
    """Просроченный JWT → 401."""
    expired = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxIiwiZXhwIjoxNjAwMDAwMDAwLCJpc3MiOiJzbGlkZXItYXV0aCIsImF1ZCI6InNsaWRlci1hcGkifQ."
        "invalid_signature_here"
    )
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", expired, params={"page": 1, "limit": 1, "title": "my"})
    expect_status(response, (401,))


# ─── SEC-014: Все защищённые эндпоинты без auth → 401 ──────────────────────────

PROTECTED_GET_ENDPOINTS = [
    "/api/v1/dashboard/presentation?page=1&limit=1&title=my",
    "/api/v1/dashboard/templates?page=1&limit=1&title=my",
    "/api/v1/user",
    "/api/v1/dashboard/notification?page=1",
]


@allure.feature("Security")
@allure.story("SEC-014: Protected GET endpoints without auth → 401")
@pytest.mark.parametrize("url", PROTECTED_GET_ENDPOINTS,
                         ids=[u.split("?")[0].split("/")[-1] for u in PROTECTED_GET_ENDPOINTS])
def test_protected_get_endpoints_unauthorized(url):
    """GET защищённые эндпоинты без Authorization → 401."""
    with APIClient() as client:
        response = client.get(url)
    assert response.status_code == 401, (
        f"GET {url}: ожидали 401, получили {response.status_code}"
    )
