# tests/test_email_sender.py
"""
Тесты email-отправки.
Покрывает: forgot_password (капча), reset_password, send_support.
"""
import pytest
import allure
from utils.api_steps import (
    authorized_post,
    expect_status,
    unauthorized_probe_get,
)
@allure.feature("EmailSender")
@allure.story("Forgot password captcha → 200")
def test_forgot_password_captcha(api_client):
    """GET /api/v1/auth/forgot_password → 200, возвращает данные капчи."""
    unauthorized_probe_get(api_client, "/api/v1/auth/forgot_password", (200,))


@allure.feature("EmailSender")
@allure.story("Reset password with invalid token → error")
def test_reset_password_invalid_token(api_client):
    """POST /api/v1/auth/reset_password с невалидным токеном → ошибка."""
    response = api_client.post("/api/v1/auth/reset_password", json={
        "token": "invalid_reset_token_12345",
        "password": "NewPassword123!",
    })
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    if response.status_code == 200:
        data = response.json()
        assert data.get("success") is False, "Невалидный reset token не должен быть принят"
    else:
        assert response.status_code in (400, 422)


@allure.feature("EmailSender")
@allure.story("Reset password with empty body → 422")
def test_reset_password_empty_body(api_client):
    """POST /api/v1/auth/reset_password с пустым телом → 422."""
    response = api_client.post("/api/v1/auth/reset_password", json={})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code in (400, 422), (
        f"Ожидали 400/422, получили {response.status_code}"
    )


@allure.feature("EmailSender")
@allure.story("Send support message → 200")
def test_send_support_email(api_client, auth_token):
    """POST /api/v1/dashboard/send_support → 200, сообщение отправлено."""
    payload = {
        "category": "Тест",
        "message": "Автотест email sender",
        "title": "EmailSender Test",
    }
    response = authorized_post(api_client, "/api/v1/dashboard/send_support", auth_token, json=payload)
    expect_status(response, (200,))
    data = response.json()
    assert data.get("success") is True


@allure.feature("EmailSender")
@allure.story("Send support without auth → 401")
def test_send_support_no_auth(api_client):
    """POST /api/v1/dashboard/send_support без авторизации → 401."""
    payload = {
        "category": "Тест",
        "message": "Автотест email sender",
        "title": "EmailSender Test",
    }
    response = api_client.post("/api/v1/dashboard/send_support", json=payload)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401
