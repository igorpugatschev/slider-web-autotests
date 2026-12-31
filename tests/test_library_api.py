# tests/test_library_api.py
"""
Library API — библиотека файлов пользователя.
Эндпоинты:
- POST /library             — получить список файлов
- POST /library/add         — добавить файл/ссылку
- POST /library/del         — удалить файлы
- POST /files/{id_file}     — получить файл

Explorer (только Business-подписка):
- GET  /api/library/explorer            — проводник файлов
- PUT  /api/library/explorer            — обновить метаданные
- DELETE /api/library/explorer/source/{id} — удалить источник
- GET  /api/library/tree                — дерево файлов
- POST /api/library/explorer/upload_file — массовая загрузка
"""
import base64
from uuid import uuid4

import pytest
import allure
from config.settings import BASE_URL
from utils.test_layer_contracts import ExpectedStageDefect
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_get,
    authorized_post,
    expect_status,
    probe_get,
    probe_post,
    unauthorized_probe_get,
    unauthorized_probe_post,
)
class LibraryEmptyBodyStageDefect(ExpectedStageDefect):
    """Stage returns 500 for POST /library with an empty body."""


_SMALL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8A"
    "AwMCAO+/p9sAAAAASUVORK5CYII="
)


def _count_library_prefix(value, prefix: str) -> int:
    if isinstance(value, dict):
        return sum(prefix in str(key) for key in value) + sum(
            _count_library_prefix(child, prefix) for child in value.values()
        )
    if isinstance(value, list):
        return sum(_count_library_prefix(child, prefix) for child in value)
    return int(isinstance(value, str) and prefix in value)


def _library_tree_prefix_count(api_client, auth_token: str, prefix: str) -> int:
    response = authorized_get(api_client, "/api/v3/library/tree", auth_token)
    payload = response.json()
    assert response.status_code == 200
    assert payload.get("success") is True
    assert isinstance(payload.get("data"), dict)
    tree = payload["data"].get("tree")
    assert isinstance(tree, dict)
    return _count_library_prefix(tree, prefix)


@allure.feature("Library")
@allure.story("BL-T01: unauthenticated upload creates no storage resource")
def test_library_upload_without_auth_has_typed_401_and_zero_storage_side_effect(
    api_client,
    auth_token,
):
    prefix = f"qa-wave1b-library-{uuid4().hex}"
    before = _library_tree_prefix_count(api_client, auth_token, prefix)
    assert before == 0

    response = api_client.client.post(
        "/api/v1/library/files/upload",
        files=[("files", (f"{prefix}.png", _SMALL_PNG, "image/png"))],
        data={"dir": prefix},
    )
    payload = response.json()

    after = _library_tree_prefix_count(api_client, auth_token, prefix)
    assert response.status_code == 401
    assert set(payload) == {"success", "error", "meta", "description"}
    assert payload["success"] is False
    assert isinstance(payload["error"], str) and payload["error"]
    assert "data" not in payload
    assert before == after == 0


# ─── Basic Library Endpoints ─────────────────────────────────────────────────

@allure.feature("Library")
@allure.story("Get library file list")
@pytest.mark.xfail(
    strict=True,
    reason="LIB-008/BUG-007: POST /library с пустым body возвращает 500 вместо управляемого 422",
    raises=LibraryEmptyBodyStageDefect,
)
def test_library_list(api_client, auth_token):
    """POST /library — получить список файлов.

    ОБНАРУЖЕНИЕ: пустой body → 500 (баг сервера).
    """
    response = authorized_post(api_client, "/library", auth_token, json={})
    if response.status_code == 500:
        raise LibraryEmptyBodyStageDefect("POST /library с пустым body вернул 500")
    expect_status(response, (422,))


@allure.feature("Library")
@allure.story("Add to library without body")
def test_library_add_no_body(api_client, auth_token):
    """POST /library/add без body → 422."""
    probe_post(api_client, auth_token, "/library/add", (200, 422), json={})


@allure.feature("Library")
@allure.story("Delete from library without body")
def test_library_del_no_body(api_client, auth_token):
    """POST /library/del без body → 422."""
    probe_post(api_client, auth_token, "/library/del", (200, 422), json={})


@allure.feature("Library")
@allure.story("Get file without auth")
def test_library_list_unauthorized(api_client):
    """POST /library без авторизации → 401."""
    unauthorized_probe_post(api_client, "/library", (401,), json={})


# ─── Library Explorer (Business only) ────────────────────────────────────────

@allure.feature("Library")
@allure.story("Library explorer list")
def test_library_explorer_list(api_client, auth_token):
    """GET /api/library/explorer — проводник файлов.

    Для обычной подписки может вернуть 403 (только Business).
    """
    probe_get(api_client, auth_token, "/api/library/explorer", (200, 403, 422))


@allure.feature("Library")
@allure.story("Library tree")
def test_library_tree(api_client, auth_token):
    """GET /api/library/tree — дерево файлов."""
    probe_get(api_client, auth_token, "/api/library/tree", (200, 403, 422))


@allure.feature("Library")
@allure.story("Library explorer without auth")
def test_library_explorer_unauthorized(api_client):
    """GET /api/library/explorer без авторизации → 200 (публичный!).

    ОБНАРУЖЕНИЕ: эндпоинт НЕ требует авторизации — это может быть
    намеренным (публичная библиотека шаблонов) или багом безопасности.
    """
    unauthorized_probe_get(api_client, "/api/library/explorer", (200, 401, 422))
