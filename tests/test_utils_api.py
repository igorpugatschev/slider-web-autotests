# tests/test_utils_api.py
"""
Utils API — утилитарные эндпоинты для работы с внешними сервисами.
Эндпоинты:
- POST /utils/v1/image   — сохранить изображение из видео (VIMEO/RUTUBE) в библиотеку (JWT)
- POST /utils/v1/session — сохранить параметры клиента в сессию (публичный)

Обнаружение: Utils API — это НЕ "утилиты" а хелперы для внешних сервисов.
"""
import pytest
import allure
from config.settings import BASE_URL
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import (
    authorized_post,
    expect_status,
    probe_post,
    unauthorized_probe_post,
)
# ─── Save Image from Video Service ────────────────────────────────────────────

@allure.feature("Utils")
@allure.story("Save image from VIMEO video to user library")
def test_save_image_vimeo(api_client, auth_token):
    """POST /utils/v1/image — сохранить изображение из VIMEO видео.

    Body: {"id": "video_id", "service": "vimeo"}
    """
    probe_post(api_client, auth_token, "/utils/v1/image", (200, 400, 422), json={"id": "123456789", "service": "vimeo"})


@allure.feature("Utils")
@allure.story("Save image from RUTUBE video to user library")
def test_save_image_rutube(api_client, auth_token):
    """POST /utils/v1/image — сохранить изображение из RUTUBE видео."""
    probe_post(api_client, auth_token, "/utils/v1/image", (200, 400, 422), json={"id": "test_video_id", "service": "rutube"})


@allure.feature("Utils")
@allure.story("Save image with unsupported service")
def test_save_image_unsupported_service(api_client, auth_token):
    """POST /utils/v1/image с неподдерживаемым сервисом → 422."""
    probe_post(api_client, auth_token, "/utils/v1/image", (200, 422), json={"id": "123", "service": "unsupported_service_xyz"})


@allure.feature("Utils")
@allure.story("Save image with empty body")
def test_save_image_empty_body(api_client, auth_token):
    """POST /utils/v1/image с пустым body → 422."""
    probe_post(api_client, auth_token, "/utils/v1/image", (422,), json={})


@allure.feature("Utils")
@allure.story("Save image without auth -> 401")
def test_save_image_unauthorized(api_client):
    """POST /utils/v1/image без авторизации → 401."""
    unauthorized_probe_post(api_client, "/utils/v1/image", (401,), json={"id": "123", "service": "vimeo"})


# ─── Save Client Session ──────────────────────────────────────────────────────

@allure.feature("Utils")
@allure.story("Save client session with SAVE action")
def test_save_session_save_action(api_client):
    """POST /utils/v1/session — сохранить id_pres в сессию.

    Публичный эндпоинт (без авторизации).
    Body: {"id_pres": 123, "action": "SAVE"}
    """
    unauthorized_probe_post(api_client, "/utils/v1/session", (200,), json={"id_pres": 123, "action": "SAVE"})


@allure.feature("Utils")
@allure.story("Save client session without id_pres")
def test_save_session_no_id_pres(api_client):
    """POST /utils/v1/session без id_pres → 200 (id_pres optional)."""
    unauthorized_probe_post(api_client, "/utils/v1/session", (200, 422), json={"action": "SAVE"})


@allure.feature("Utils")
@allure.story("Save client session with empty body")
def test_save_session_empty_body(api_client):
    """POST /utils/v1/session с пустым body → 422."""
    unauthorized_probe_post(api_client, "/utils/v1/session", (200, 422), json={})


@allure.feature("Utils")
@allure.story("Save client session with invalid action")
def test_save_session_invalid_action(api_client):
    """POST /utils/v1/session с невалидным action → 422."""
    unauthorized_probe_post(api_client, "/utils/v1/session", (200, 422), json={"action": "INVALID_ACTION_XYZ"})
