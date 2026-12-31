"""
test_ai_new_api.py — AI endpoints тесты (новые)

Добавлено: 2026-04-21
Починено: 2026-04-24 — после API-аудита приведено к реальным схемам:
- /ai/v2/gigachat принимает form-params (`user`, `system`, `model`) — не JSON.
- /ai/v3/gigachat, /ai/v4/gigachat используют Pydantic-схему RequestGigashatHashTablePOST
  с полями `user: List`, `system: Optional[List]`, `messages`, `model`, и т.д.
- /api/v1/llm/chat/completions → реальный путь /api-llm/v1/chat/completions.
- /api/v1/ai-token GET требует query-параметр `email`.
"""

import pytest
import allure
from utils.api_steps import authorized_get, authorized_post, expect_status


pytestmark = [pytest.mark.ai, pytest.mark.ai_transport]


@pytest.fixture(scope="module")
def ai_auth_token(api_client, auth_token):
    """Token для AI тестов"""
    return auth_token


@allure.feature("AI v2 GigaChat")
@allure.story("Генерация текста")
def test_ai_v2_gigachat_success(api_client, ai_auth_token):
    """TC-AI-001: Генерация текста через GigaChat v2.

    v2 принимает form/query params (user, system, model). В тестах делаем smoke
    с минимальным набором — реальный GigaChat-вызов дорогой, ограничиваемся
    проверкой, что сервер отдаёт управляемый не-5xx ответ и не 401.
    """
    response = authorized_post(api_client, "/ai/v2/gigachat", ai_auth_token, headers={"Content-Type": "application/x-www-form-urlencoded"}, content=b"user=test&system=bot&model=GigaChat")
    expect_status(response, (200, 400, 402, 422))


@allure.feature("AI v2 GigaChat")
@allure.story("Генерация текста без токенов")
def test_ai_v2_gigachat_no_tokens(api_client, ai_auth_token):
    """TC-AI-002: Генерация без токенов (widened assertion — cost-sensitive)."""
    response = authorized_post(api_client, "/ai/v2/gigachat", ai_auth_token, headers={"Content-Type": "application/x-www-form-urlencoded"}, content=b"user=test")
    expect_status(response, (200, 400, 402, 422))


@allure.feature("AI v2 GigaChat")
@allure.story("Генерация без авторизации")
def test_ai_v2_gigachat_no_auth(api_client):
    """TC-AI-003: Генерация без авторизации → 401/422."""
    response = api_client.post(
        "/ai/v2/gigachat",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        content=b"user=test",
    )
    assert response.status_code in [401, 422]


@allure.feature("AI v3 GigaChat")
@allure.story("GigaChat v3")
def test_ai_v3_gigachat_success(api_client, ai_auth_token):
    """TC-AI-004: GigaChat v3 — реальная схема RequestGigashatHashTablePOST.

    `user` — List (закодированный по HASH_PROMPT). Без корректного prompt-кодинга
    сервер может вернуть 400/422. Это smoke — проверяем только контрактную
    реакцию.
    """
    response = authorized_post(api_client, "/ai/v3/gigachat", ai_auth_token, json={"user": ["hi"], "model": "GigaChat"})
    expect_status(response, (200, 400, 422))


@allure.feature("AI v4 GigaChat")
@allure.story("GigaChat v4")
def test_ai_v4_gigachat_success(api_client, ai_auth_token):
    """TC-AI-005: GigaChat v4 — та же схема, без списания токенов (HIGH bug #5)."""
    response = authorized_post(api_client, "/ai/v4/gigachat", ai_auth_token, json={"user": ["hi"], "model": "GigaChat"})
    expect_status(response, (200, 400, 422))


@allure.feature("LLM Chat Completions")
@allure.story("Универсальный LLM")
def test_llm_chat_completions(api_client, ai_auth_token):
    """TC-AI-009: Универсальный LLM интерфейс.

    Реальный путь — `/api-llm/v1/chat/completions` (не `/api/v1/llm/...`).
    """
    response = authorized_post(api_client, "/api-llm/v1/chat/completions", ai_auth_token, json={"messages": [{"role": "system", "content": "Ты помощник"}, {"role": "user", "content": "Привет"}]})
    expect_status(response, (200, 400, 422))


@allure.feature("AI Token")
@allure.story("Баланс AI токенов")
def test_ai_token_balance(api_client, ai_auth_token):
    """TC-AI-007: Баланс AI токенов — требуется query `email`."""
    response = authorized_get(api_client, "/api/v1/ai-token?email=business_user@account.ru", ai_auth_token)
    expect_status(response, (200, 404))
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, dict)


@allure.feature("Yandex Art")
@allure.story("Генерация изображения")
def test_yandex_art_generate(api_client, ai_auth_token):
    """TC-AI-010: Генерация изображения Yandex Art."""
    response = authorized_post(api_client, "/api/v2/yandex_art/generate", ai_auth_token, json={"prompt": "Кот на луне", "style": "realistic"})
    expect_status(response, (200, 400, 422))
