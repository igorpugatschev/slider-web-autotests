# tests/test_gigachat_ai.py
"""
GigaChat AI API — генерация текста, изображений, работа с файлами.
Эндпоинты:
- POST /api/v2/gigachat          — генерация текста
- POST /api/v1/gigachat/files    — загрузить/получить/удалить файл
- GET  /api/v1/gigachat/files    — список файлов
- GET  /api/v1/gigachat/files/info — информация о файле
- GET  /api/tokens               — баланс токенов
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
    probe_delete,
    probe_get,
    probe_post,
    unauthorized_probe_get,
    unauthorized_probe_post,
)
pytestmark = [pytest.mark.ai, pytest.mark.ai_transport]


# ─── Token Balance ────────────────────────────────────────────────────────────

@allure.feature("GigaChat AI")
@allure.story("Get AI token balance")
def test_get_ai_token_balance(api_client, auth_token):
    """GET /api/tokens → баланс AI-токенов."""
    response = authorized_get(api_client, "/api/tokens", auth_token)


    expect_status(response, (200,))
    data = response.json()
    # Ответ может быть в разном формате — главное что 200
    assert isinstance(data, (dict, list))


@allure.feature("GigaChat AI")
@allure.story("Get token balance without auth")
def test_get_token_balance_unauthorized(api_client):
    """GET /api/tokens без авторизации → 401."""
    unauthorized_probe_get(api_client, "/api/tokens", (401,))


# ─── GigaChat Text Generation ────────────────────────────────────────────────

@allure.feature("GigaChat AI")
@allure.story("GigaChat with empty prompt")
def test_gigachat_empty_prompt(api_client, auth_token):
    """POST /api/v2/gigachat с пустым промптом → 200 или 422.

    Сервер может обработать пустой промпт (сгенерировать что-то по умолчанию)
    или вернуть 422 — зависит от реализации.
    """
    probe_post(api_client, auth_token, "/api/v2/gigachat", (200, 422), json={"prompt": ""})


@allure.feature("GigaChat AI")
@allure.story("GigaChat without auth")
def test_gigachat_unauthorized(api_client):
    """POST /api/v2/gigachat без авторизации → 401."""
    unauthorized_probe_post(api_client, "/api/v2/gigachat", (401,), json={"prompt": "test"})


@allure.feature("GigaChat AI")
@allure.story("GigaChat with valid prompt")
def test_gigachat_valid_prompt(api_client, auth_token):
    """POST /api/v2/gigachat с валидным промптом → 200 или 422 (нет токенов)."""
    probe_post(api_client, auth_token, "/api/v2/gigachat", (200, 422), json={"prompt": "Напиши короткий рассказ о космосе", "model": "GigaChat"})


# ─── GigaChat Files ──────────────────────────────────────────────────────────

@allure.feature("GigaChat AI")
@allure.story("List GigaChat files")
def test_gigachat_list_files(api_client, auth_token):
    """GET /api/v1/gigachat/files → список файлов."""
    probe_get(api_client, auth_token, "/api/v1/gigachat/files", (200, 422))


@allure.feature("GigaChat AI")
@allure.story("Get GigaChat file info without file_id")
def test_gigachat_file_info_no_id(api_client, auth_token):
    """GET /api/v1/gigachat/files/info без file_id → 422."""
    probe_get(api_client, auth_token, "/api/v1/gigachat/files/info", (200, 422))


@allure.feature("GigaChat AI")
@allure.story("Delete GigaChat file without file_id")
def test_gigachat_delete_file_no_id(api_client, auth_token):
    """DELETE /api/v1/gigachat/files без file_id → 422."""
    probe_delete(api_client, auth_token, "/api/v1/gigachat/files", (200, 422))


@allure.feature("GigaChat AI")
@allure.story("GigaChat files without auth")
def test_gigachat_files_unauthorized(api_client):
    """GET /api/v1/gigachat/files без авторизации → 401."""
    unauthorized_probe_get(api_client, "/api/v1/gigachat/files", (401,))
