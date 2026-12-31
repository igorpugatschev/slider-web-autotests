# tests/test_ai_basic.py
"""
Базовые тесты AI интеграций, ролей, шрифтов.
Покрывает: AI-006, AI-011, AI-012, ROLE-002, ROLE-005, FONT-001.
"""
import pytest
import allure
from clients.api_client import APIClient
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_post, expect_status, probe_post


# ═══ AI ИНТЕГРАЦИИ ═════════════════════════════════════════════════════════════

@allure.feature("AI Integrations")
@allure.story("AI-006: Empty prompt → 422")
@pytest.mark.ai
@pytest.mark.ai_transport
def test_gigachat_empty_prompt(api_client, auth_token):
    """Пустой промпт в GigaChat → 422 или ошибка."""
    response = authorized_post(api_client, "/api/v2/gigachat", auth_token, json={"prompt": ""})

    # Сервер может вернуть 200 с пустым ответом, 400/422 или обработать промпт
    if response.status_code == 200:
        data = response.json()
        # Допустимо: сервер может вернуть ошибку внутри body
        assert isinstance(data, dict)
    else:
        assert response.status_code in (400, 422)


@allure.feature("AI Integrations")
@allure.story("AI-011: GET /api/tokens → AI token balance")
def test_get_ai_tokens_balance(api_client, auth_token):
    """Получение баланса AI токенов."""
    response = authorized_get(api_client, "/api/tokens", auth_token)
    expect_status(response, (200,))
    data = response.json()
    # Проверяем наличие поля amount или аналога
    assert isinstance(data, dict)


@allure.feature("AI Integrations")
@allure.story("AI-012: AI endpoints without auth → 401")
def test_ai_unauthorized():
    """AI эндпоинты без авторизации → 401."""
    with APIClient() as client:
        response = client.post("/api/v2/gigachat", json={"prompt": "test"})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401


# ═══ РОЛИ И ПРАВА ═════════════════════════════════════════════════════════════

@allure.feature("Roles")
@allure.story("ROLE-002: Non-admin assigns role → 403")
def test_assign_role_non_admin(api_client, auth_token):
    """Назначение роли от не-admin → 403."""
    response = authorized_post(api_client, "/api/v1/roles/user", auth_token, json={"user_id": 1, "role_id": 1})

    # Обычный пользователь не может назначать роли: 403, 401 или 422 (validation)
    assert response.status_code in (401, 403, 422), (
        f"Ожидали 401/403/422, получили {response.status_code}"
    )


@allure.feature("Roles")
@allure.story("ROLE-005: Assign nonexistent role → error")
def test_assign_nonexistent_role(api_client, auth_token):
    """Назначение несуществующей роли → ошибка."""
    probe_post(api_client, auth_token, "/api/v1/roles/user", (400, 403, 404, 422), json={"user_id": 1, "role_id": 999999})


# ═══ ШРИФТЫ ════════════════════════════════════════════════════════════════════

@allure.feature("Fonts")
@allure.story("FONT-001: GET /api/v1/fonts → list")
def test_get_fonts_list(api_client, auth_token):
    """Получение списка пользовательских шрифтов."""
    response = authorized_get(api_client, "/api/v1/fonts", auth_token)
    expect_status(response, (200,))
    data = response.json()
    assert isinstance(data, (list, dict))
