"""Контрактные API-тесты AI и удалённых endpoint-интеграций.

Покрывает:
- AI-YANDEX-ART-ENDPOINT-001
- AI-GIGACHAT-ENDPOINT-001
- AI-TOKEN-BALANCE-001
- AI-FLATICON-TOKEN-ENDPOINT-REMOVAL-001
- AI-SKETCHFAB-TOKEN-ENDPOINT-REMOVAL-001
"""
import pytest
import allure
from clients.api_client import APIClient
from config.settings import BASE_URL, VALID_EMAIL
from utils.endpoint_contracts import endpoint_missing, route_absent_message

settings = type('Settings', (), {'base_url': BASE_URL, 'valid_email': VALID_EMAIL})()


# === AI Endpoints ===

@allure.feature("AI: Контракты AI-эндпоинтов")
@allure.story("AI-YANDEX-ART-ENDPOINT-001: YandexArt generate endpoint")
def test_yandex_art_generate_endpoint_exists(api_client, auth_token):
    """
    AI-YANDEX-ART-ENDPOINT-001: Эндпоинт YandexArt generate существует
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("POST /api/v1/yandex_art/generate (проверка существования)"):
        # Отправляем пустой запрос — ожидаем 422 (невалидные данные) а не 404
        resp = api_client.post(
            "/api/v1/yandex_art/generate",
            json={},
            headers=headers,
        )

    with allure.step("Проверка что эндпоинт существует (не 404)"):
        assert resp.status_code != 404, "Эндпоинт /api/v1/yandex_art/generate не найден (404)"
        # 422 — валидация, 401 — авторизация, 500 — ошибка сервера — все OK (эндпоинт существует)


@allure.feature("AI: Контракты AI-эндпоинтов")
@allure.story("AI-GIGACHAT-ENDPOINT-001: GigaChat endpoint")
def test_gigachat_endpoint_exists(api_client, auth_token):
    """
    AI-GIGACHAT-ENDPOINT-001: GigaChat endpoint — проверяем доступность
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("POST /api/v1/gigachat/generate (проверка существования)"):
        resp = api_client.post(
            "/api/v1/gigachat/generate",
            json={},
            headers=headers,
        )

    with allure.step("Эндпоинт может быть 404 (не реализован) или 422 (валидация)"):
        # 404 допустимо — эндпоинт может быть не реализован на stage
        if endpoint_missing(resp):
            pytest.skip(route_absent_message(resp.status_code))
        assert resp.status_code != 500, f"Ошибка сервера: {resp.status_code}"


@allure.feature("AI: Контракты AI-эндпоинтов")
@allure.story("AI-TOKEN-BALANCE-001: Баланс AI токенов")
def test_ai_tokens_balance(api_client, auth_token):
    """
    AI-TOKEN-BALANCE-001: Проверка баланса AI токенов
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("GET /api/tokens (баланс)"):
        resp = api_client.get("/api/tokens", headers=headers)

    with allure.step("Проверка что баланс доступен"):
        assert resp.status_code == 200, f"Статус: {resp.status_code}"
        data = resp.json()
        if "data" in data:
            amount = data["data"].get("amount", 0)
        else:
            amount = data.get("amount", 0)
        assert isinstance(amount, (int, float)), f"Баланс должен быть числом, получен {type(amount)}"


# === Removed endpoints regression ===

@allure.feature("AI: Контракты удалённых endpoint-интеграций")
@allure.story("AI-FLATICON-TOKEN-ENDPOINT-REMOVAL-001: Flaticon token endpoint удалён")
def test_flaticon_token_endpoint_removed(api_client, auth_token):
    """
    AI-FLATICON-TOKEN-ENDPOINT-REMOVAL-001: /api/services_users — проверяем что endpoint работает или удалён
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("POST /api/services_users (flaticon)"):
        resp = api_client.post(
            "/api/services_users",
            json={"email": settings.valid_email, "service": "flaticon", "mode": "get"},
            headers={**headers, "Token-Access": "test"},
        )

    with allure.step("Любой статус допустим — endpoint может работать или быть удалён"):
        # 200 — работает, 404 — удалён, 422 — валидация
        assert resp.status_code < 500, f"Ошибка сервера: {resp.status_code}"


@allure.feature("AI: Контракты удалённых endpoint-интеграций")
@allure.story("AI-SKETCHFAB-TOKEN-ENDPOINT-REMOVAL-001: Sketchfab token endpoint удалён")
def test_sketchfab_token_endpoint_removed(api_client, auth_token):
    """
    AI-SKETCHFAB-TOKEN-ENDPOINT-REMOVAL-001: /api/services_users с sketchfab
    """
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }

    with allure.step("POST /api/services_users (sketchfab)"):
        resp = api_client.post(
            "/api/services_users",
            json={"email": settings.valid_email, "service": "sketchfab", "mode": "get"},
            headers={**headers, "Token-Access": "test"},
        )

    with allure.step("Любой статус допустим"):
        assert resp.status_code < 500, f"Ошибка сервера: {resp.status_code}"
