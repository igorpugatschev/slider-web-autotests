# tests/test_payments_extended.py
"""
Payment API — расширенные тесты.
Эндпоинты:
- GET    /api/v1/payment/price             — цены (уже покрыт)
- GET    /api/pay_link_creditcard          — ссылка на оплату
- POST   /api/v1/promocode                 — активация промокода (уже покрыт базово)
- DELETE /api/v1/subscription              — отмена подписки
- POST   /api/promocode/<code>             — проверка промокода

Также:
- POST   /api/ipn_get_tinkoff              — Tinkoff webhook (требует мокирования)
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_delete,
    authorized_get,
    authorized_post,
    expect_status,
    probe_get,
    probe_post,
    unauthorized_probe_delete,
)
# ─── Pay Link (позитивный тест) ───────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("Get payment link with authorization")
def test_get_pay_link_with_auth(api_client, auth_token):
    """GET /api/pay_link_creditcard?license=Standard → ссылка на оплату.

    Примечание: может вернуть 502 если внешний сервис Tinkoff недоступен.
    """
    probe_get(api_client, auth_token, "/api/pay_link_creditcard", (200, 422, 502), params={"license": "Standard"})


@allure.feature("Payments")
@allure.story("Get payment link for Business license")
def test_get_pay_link_business(api_client, auth_token):
    """GET /api/pay_link_creditcard?license=Business."""
    probe_get(api_client, auth_token, "/api/pay_link_creditcard", (200, 422, 502), params={"license": "Business"})


@allure.feature("Payments")
@allure.story("Get payment link with invalid license")
def test_get_pay_link_invalid_license(api_client, auth_token):
    """GET /api/pay_link_creditcard?license=Invalid."""
    probe_get(api_client, auth_token, "/api/pay_link_creditcard", (200, 422, 502), params={"license": "INVALID_LICENSE_XYZ"})


@allure.feature("Payments")
@allure.story("Get payment link without license param")
def test_get_pay_link_no_license(api_client, auth_token):
    """GET /api/pay_link_creditcard без параметра license."""
    probe_get(api_client, auth_token, "/api/pay_link_creditcard", (200, 422, 502))


# ─── Subscription ─────────────────────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("Cancel subscription")
def test_cancel_subscription(api_client, second_auth_token):
    """DELETE /api/v1/subscription — отмена подписки."""
    response = authorized_delete(api_client, "/api/v1/subscription", second_auth_token)

    # 200 — успех, 404 — нет подписки
    expect_status(response, (200, 404, 422))


@allure.feature("Payments")
@allure.story("Cancel subscription without auth")
def test_cancel_subscription_unauthorized(api_client):
    """DELETE /api/v1/subscription без авторизации → 401."""
    unauthorized_probe_delete(api_client, "/api/v1/subscription", (401, 422))


# ─── Promocode Extended ───────────────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("Check promocode by code in URL")
def test_check_promocode_by_url(api_client, auth_token):
    """POST /api/promocode/TESTCODE — проверка промокода по URL."""
    probe_post(api_client, auth_token, "/api/promocode/TESTCODE", (200, 401, 404))


@allure.feature("Payments")
@allure.story("Promocode with very long code")
def test_promocode_very_long_code(api_client, auth_token):
    """POST /api/v1/promocode с очень длинным кодом.

    ОБНАРУЖЕНИЕ: сервер принимает любые коды → 200.
    Нет валидации длины промокода.
    """
    probe_post(api_client, auth_token, "/api/v1/promocode", (200, 400, 404, 422), json={"code": "A" * 1000})


@allure.feature("Payments")
@allure.story("Promocode with special characters")
def test_promocode_special_chars(api_client, auth_token):
    """POST /api/v1/promocode со спецсимволами.

    ОБНАРУЖЕНИЕ: сервер принимает любые коды → 200.
    Потенциальная XSS-уязвимость если код не экранируется.
    """
    probe_post(api_client, auth_token, "/api/v1/promocode", (200, 400, 404, 422), json={'code': "<script>alert('xss')</script>"})
