# tests/test_alert_error.py
"""
Тесты декоратора @tg_alert_error.
Проверяет, что при возникновении ошибки на сервере он не падает,
а декоратор корректно перехватывает исключение.
Косвенное тестирование server-side middleware.
"""
import pytest
import allure
import httpx
from config.settings import SKIP_ON_TIMEOUT
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, authorized_put


adversarial_runtime_guard()

@allure.feature("@tg_alert_error")
@allure.story("Malformed JSON body → not 500")
def test_malformed_json_body(api_client, auth_token):
    """Отправка малформированного JSON → не 500."""
    headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}
    try:
        response = api_client.post(
            "/api/v1/presentation/rename",
            headers=headers,
            content=b"not valid json {{{{",
        )
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    # Сервер не должен упасть с 500 из-за плохого JSON
    assert response.status_code != 500, (
        f"Сервер вернул 500 на malformed JSON: {response.text[:200]}"
    )


@allure.feature("@tg_alert_error")
@allure.story("SQL injection payload → not 500")
def test_sqli_payload(api_client, auth_token):
    """SQL injection пейлоад → не 500 (декоратор ловит ошибку БД)."""
    sqli_payloads = [
        "' OR '1'='1",
        "'; DROP TABLE users; --",
        "' AND SLEEP(5)--",
    ]
    for payload in sqli_payloads:
        try:
            response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 12, "title": payload})
        except (httpx.ReadTimeout, httpx.ConnectError):
            if SKIP_ON_TIMEOUT:
                pytest.skip("Таймаут")
            raise
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code != 500, (
            f"Сервер вернул 500 на SQLi пейлоад: {payload}"
        )


@allure.feature("@tg_alert_error")
@allure.story("XSS payload in user name → not 500")
def test_xss_payload(api_client, auth_token):
    """XSS в имени пользователя → не 500."""
    xss_payloads = [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        '"><svg onload=alert(1)>',
    ]
    for payload in xss_payloads:
        try:
            response = authorized_put(api_client, "/api/v1/user", auth_token, json={"name": payload})
        except (httpx.ReadTimeout, httpx.ConnectError):
            if SKIP_ON_TIMEOUT:
                pytest.skip("Таймаут")
            raise
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code != 500, (
            f"Сервер вернул 500 на XSS пейлоад: {payload}"
        )


@allure.feature("@tg_alert_error")
@allure.story("Extremely large payload → not 500")
def test_large_payload(api_client, auth_token):
    """Очень большой payload → не 500."""
    large_payload = {"id_pres": 1, "title": "A" * 10000}
    try:
        response = authorized_post(api_client, "/api/v1/presentation/rename", auth_token, json=large_payload)
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    # Сервер может вернуть 400/413/422, но не 500
    assert response.status_code != 500, (
        f"Сервер вернул 500 на large payload: {response.status_code}"
    )
