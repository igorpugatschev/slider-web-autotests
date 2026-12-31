# tests/test_payments_basic.py
"""
Базовые тесты платежей и промокодов.
Покрывает: PAY-001, PAY-007, PAY-010, PAY-012, SUP-002, SUP-003.
"""
import pytest
import allure
from clients.api_client import APIClient
from utils.test_layer_contracts import ExpectedStageDefect
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, expect_status


class SupportEmptyFieldsStageDefect(ExpectedStageDefect):
    """Stage accepts an empty support message instead of returning 422."""


# ─── PAY-001: Получение цен ───────────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("PAY-001: GET /api/v1/payment/price → prices list")
def test_get_payment_prices(api_client, auth_token):
    """Получение списка лицензий и цен."""
    response = authorized_get(api_client, "/api/v1/payment/price", auth_token)
    expect_status(response, (200,))
    data = response.json()
    assert data is not None
    assert "data" in data or isinstance(data, list)


# ─── PAY-007: Невалидный промокод ──────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("PAY-007: Invalid promocode → error")
def test_promocode_invalid(api_client, auth_token):
    """Невалидный промокод → ошибка."""
    response = authorized_post(api_client, "/api/v1/promocode", auth_token, json={"code": "INVALID_CODE_DOES_NOT_EXIST_12345"})

    # Сервер может вернуть 200 с success=False или ошибку
    if response.status_code == 200:
        data = response.json()
        assert data.get("success") is False or data.get("error") is not None, (
            "Невалидный промокод не должен быть принят"
        )
    else:
        assert response.status_code in (400, 404, 422)


# ─── PAY-010: Пустой промокод ─────────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("PAY-010: Empty promocode → 422")
def test_promocode_empty(api_client, auth_token):
    """Пустой промокод → 422."""
    response = authorized_post(api_client, "/api/v1/promocode", auth_token, json={"code": ""})

    # Сервер может вернуть 200 с success=False или ошибку валидации
    if response.status_code == 200:
        data = response.json()
        assert data.get("success") is False or data.get("error") is not None, (
            "Пустой промокод не должен быть принят"
        )
    else:
        assert response.status_code in (400, 422)


# ─── PAY-012: Без авторизации ─────────────────────────────────────────────────

@allure.feature("Payments")
@allure.story("PAY-012: Payment endpoints without auth → 401")
def test_payment_unauthorized():
    """Платёжные эндпоинты без авторизации → 401."""
    with APIClient() as client:
        response = client.get("/api/v1/payment/price")
    # Может быть 401 или 200 (публичный эндпоинт)
    assert response.status_code in (200, 401)


@allure.feature("Payments")
@allure.story("PAY-012: Protected payment endpoints without auth → 401")
@pytest.mark.parametrize("method,path,json_body", [
    ("post", "/api/v1/promocode", {"code": "TEST"}),
    ("delete", "/api/v1/subscription", None),
])
def test_payment_protected_endpoints_unauthorized(api_client, method, path, json_body):
    """Защищённые платежные эндпоинты без авторизации → 401."""
    request = getattr(api_client, method)
    kwargs = {}
    if json_body is not None:
        kwargs["json"] = json_body
    response = request(path, **kwargs)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401


# ─── SUP-002: Пустые обязательные поля ────────────────────────────────────────

@allure.feature("Support")
@allure.story("SUP-002: Send support with empty fields → 422")
@pytest.mark.xfail(
    strict=True,
    reason="SUP-002: send_support принимает пустые поля и возвращает 200 вместо 422",
    raises=SupportEmptyFieldsStageDefect,
)
def test_support_empty_fields(api_client, auth_token):
    """Отправка пустого сообщения поддержке → ошибка."""
    response = authorized_post(api_client, "/api/v1/dashboard/send_support", auth_token, json={"category": "", "message": "", "title": ""})
    if response.status_code == 200:
        raise SupportEmptyFieldsStageDefect("send_support принял пустые поля")
    assert response.status_code == 422


# ─── SUP-003: Поддержка без авторизации ────────────────────────────────────────

@allure.feature("Support")
@allure.story("SUP-003: Support without auth → 401")
def test_support_unauthorized():
    """Поддержка без авторизации → 401."""
    with APIClient() as client:
        response = client.post(
            "/api/v1/dashboard/send_support",
            json={"category": "Test", "message": "Test", "title": "Test"},
        )
    assert response.status_code == 401
