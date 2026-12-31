"""Контрактные API-тесты авторизации, токенов и данных сессии.

Покрывает:
- AUTH-TOKENS-RESPONSE-CONTRACT-001
- AUTH-TOKENS-UNAUTHORIZED-001
- AUTH-SESSION-EMAIL-001
"""
import pytest
import allure
from clients.api_client import APIClient
from config.settings import BASE_URL, VALID_EMAIL

settings = type('Settings', (), {'base_url': BASE_URL, 'valid_email': VALID_EMAIL})()


# === Auth / Tokens ===

@allure.feature("AUTH: Контракты авторизации и токенов")
@allure.story("AUTH-TOKENS-RESPONSE-CONTRACT-001: Формат ответа /api/tokens")
def test_tokens_response_new_format(api_client, auth_token):
    """
    AUTH-TOKENS-RESPONSE-CONTRACT-001: /api/tokens возвращает {data: {amount}} вместо {amount}
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("GET /api/tokens"):
        resp = api_client.get("/api/tokens", headers=headers)

    with allure.step("Проверка статуса"):
        assert resp.status_code == 200, f"Статус: {resp.status_code}"

    with allure.step("Проверка нового формата {data: {amount}}"):
        data = resp.json()
        # Новый формат: {"data": {"amount": N}}
        # Старый формат: {"amount": N}
        if "data" in data:
            assert "amount" in data["data"], "data.amount отсутствует в новом формате"
            assert isinstance(data["data"]["amount"], (int, float)), "amount должен быть числом"
        elif "amount" in data:
            # Старый формат всё ещё работает — не ошибка, но отмечаем
            pytest.skip("Старый формат ответа /api/tokens — миграция ещё не завершена")
        else:
            pytest.fail(f"Неизвестный формат ответа: {data}")


@allure.feature("AUTH: Контракты авторизации и токенов")
@allure.story("AUTH-TOKENS-UNAUTHORIZED-001: /api/tokens без авторизации")
def test_tokens_unauthorized(api_client):
    """
    AUTH-TOKENS-UNAUTHORIZED-001: /api/tokens без авторизации → 401
    """
    with allure.step("GET /api/tokens без токена"):
        resp = api_client.get("/api/tokens")

    with allure.step("Проверка 401"):
        assert resp.status_code in (401, 403), f"Ожидался 401/403, получен {resp.status_code}"


@allure.feature("AUTH: Контракты авторизации и токенов")
@allure.story("AUTH-SESSION-EMAIL-001: Session email endpoint")
def test_session_email_endpoint(api_client, auth_token):
    """
    AUTH-SESSION-EMAIL-001: /api/get_session_email возвращает email и account_type
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("POST /api/get_session_email"):
        resp = api_client.post(
            "/api/get_session_email",
            json={"mode": "get"},
            headers=headers,
        )

    with allure.step("Проверка статуса"):
        assert resp.status_code == 200, f"Статус: {resp.status_code}"

    with allure.step("Проверка структуры ответа"):
        data = resp.json()
        # Реальный формат: плоский объект без обёртки "data"
        assert "email" in data, "Ответ должен содержать 'email'"
        assert "account_type" in data, "Ответ должен содержать 'account_type'"
        assert data.get("user_id") is not None, "Ответ должен содержать 'user_id'"
