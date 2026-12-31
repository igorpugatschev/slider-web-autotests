# tests/test_pptx_convert_extended.py
import asyncio

import pytest
import allure
from pathlib import Path
from models.pptx import (
    ConvertSuccessResponse,
    ConvertErrorResponse,
    StatusResponse,
    ConfirmSuccessResponse
)
from utils.api_steps import authorized_get_async

PPTX_DIR = Path(__file__).parent.parent / "data" / "pptx_test_files"
PPTX_STATUS_URL = "/pptx_to_web/api/status"
PPTX_CONFIRM_URL = "/pptx_to_web/api/confirm-read"
MISSING_AUTH_UID = "00000000-0000-0000-0000-000000000000"


def _assert_missing_auth_validation_error(response):
    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False
    assert "Authorization" in body["error"]


@allure.feature("PPTX Converter")
@allure.story("Reject non-PPTX content (e.g. .txt, .jpg disguised as .pptx)")
async def test_pptx_convert_fake_file(async_api_client, auth_token):
    file_path = PPTX_DIR / "fake.pptx"
    assert file_path.exists()

    with allure.step("Отправка файла с недопустимым содержимым"):
        headers = {
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "x-title": "fake"
        }
        with open(file_path, "rb") as f:
            response = await async_api_client.post("/pptx_to_web/api/convert", headers=headers, content=f.read())

    # Допустимы: 200 (ошибка в теле), 400/413/429/502 (ошибки на уровне сервера)
    allowed_statuses = (200, 400, 413, 429, 502)
    assert response.status_code in allowed_statuses, f"Unexpected status: {response.status_code}"

    if response.status_code == 200:
        error_resp = ConvertErrorResponse(**response.json())
        assert error_resp.success is False


@allure.feature("PPTX Converter")
@allure.story("Convert PPTX without x-title header (should succeed with auto-generated title)")
async def test_pptx_convert_missing_x_title(async_api_client, auth_token):
    file_path = PPTX_DIR / "small.pptx"
    assert file_path.exists()

    with allure.step("Отправка файла без заголовка x-title"):
        headers = {
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        }
        with open(file_path, "rb") as f:
            response = await async_api_client.post("/pptx_to_web/api/convert", headers=headers, content=f.read())

    # Обработка rate limiting
    if response.status_code == 429:
        pytest.skip("Пропущено: rate limit (429) при запросе к конвертеру")

    # Ожидаем успешный ответ
    assert response.status_code == 200
    parsed = ConvertSuccessResponse(**response.json())
    assert parsed.success is True
    assert parsed.data.uid is not None
    allure.attach(parsed.data.uid, name="Сгенерированный UID", attachment_type=allure.attachment_type.TEXT)


@allure.feature("PPTX Converter")
@allure.story("Reject unauthorized convert request")
async def test_pptx_convert_no_auth(async_api_client):
    file_path = PPTX_DIR / "small.pptx"
    assert file_path.exists()

    with allure.step("Отправка без токена авторизации"):
        headers = {
            "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "x-title": "no-auth"
        }
        with open(file_path, "rb") as f:
            response = await async_api_client.post("/pptx_to_web/api/convert", headers=headers, content=f.read())

    # Достаточно проверить статус 401
    assert response.status_code == 401


@allure.feature("PPTX Converter")
@allure.story("Reject unauthorized status request")
async def test_pptx_status_no_auth(async_api_client):
    with allure.step("Запрос /status с x-upload-uid, но без Authorization"):
        response = await async_api_client.get(PPTX_STATUS_URL, headers={"x-upload-uid": MISSING_AUTH_UID})

    _assert_missing_auth_validation_error(response)


@allure.feature("PPTX Converter")
@allure.story("Reject unauthorized confirm-read request")
async def test_pptx_confirm_no_auth(async_api_client):
    with allure.step("Запрос /confirm-read с x-upload-uid, но без Authorization"):
        response = await async_api_client.post(PPTX_CONFIRM_URL, headers={"x-upload-uid": MISSING_AUTH_UID})

    _assert_missing_auth_validation_error(response)


@allure.feature("PPTX Converter")
@allure.story("Status request with non-existent UID")
async def test_pptx_status_nonexistent_uid(async_api_client, auth_token):
    with allure.step("Запрос /status с несуществующим UID"):
        headers = {
            "Authorization": f"Bearer {auth_token}",
            "x-upload-uid": "00000000-0000-0000-0000-000000000000"
        }
        response = await async_api_client.get(PPTX_STATUS_URL, headers=headers)

    # Допустимы оба варианта:
    # - 200 + {"data": {"status": "not-found"}}
    # - 404 (если сервер не хранит UID)
    if response.status_code == 200:
        parsed = StatusResponse(**response.json())
        assert parsed.data and parsed.data.status == "not-found"
    elif response.status_code == 404:
        pass  # тело может быть пустым — принимаем
    else:
        pytest.fail(f"Unexpected status for non-existent UID: {response.status_code}")


@allure.feature("PPTX Converter")
@allure.story("Status request without x-upload-uid")
async def test_pptx_status_missing_uid(async_api_client, auth_token):
    with allure.step("Запрос /status без заголовка x-upload-uid"):
        response = await authorized_get_async(async_api_client, PPTX_STATUS_URL, auth_token)

    # Ожидаем ошибку валидации
    assert response.status_code in (400, 422)


@allure.feature("PPTX Converter")
@allure.story("Status request with another user's UID (isolation check)")
async def test_pptx_status_other_user_uid(async_api_client, auth_token):
    with allure.step("Попытка получить статус чужого UID"):
        headers = {
            "Authorization": f"Bearer {auth_token}",
            "x-upload-uid": "123e4567-e89b-12d3-a456-426614174000"  # заведомо несуществующий/чужой
        }
        response = await async_api_client.get(PPTX_STATUS_URL, headers=headers)

    # Должно быть 403, 404 или 200 с status != "done"
    if response.status_code == 200:
        parsed = StatusResponse(**response.json())
        assert not (parsed.data and parsed.data.status == "done")
    else:
        assert response.status_code in (403, 404)


@allure.feature("PPTX Converter")
@allure.story("Confirm-read for non-existent UID")
async def test_pptx_confirm_nonexistent_uid(async_api_client, auth_token):
    with allure.step("Подтверждение несуществующего UID"):
        headers = {
            "Authorization": f"Bearer {auth_token}",
            "x-upload-uid": "00000000-0000-0000-0000-000000000000"
        }
        response = await async_api_client.post(PPTX_CONFIRM_URL, headers=headers)

    # Допустимы 200 (идемпотентность) или 404
    if response.status_code == 200:
        parsed = ConfirmSuccessResponse(**response.json())
        assert parsed.success is True
    elif response.status_code == 404:
        pass
    else:
        pytest.fail(f"Unexpected confirm-read status for non-existent UID: {response.status_code}")


@allure.feature("PPTX Converter")
@allure.story("Idempotency: upload same file twice concurrently → different UIDs")
async def test_pptx_upload_same_file_twice(async_api_client, auth_token):
    file_path = PPTX_DIR / "small.pptx"
    assert file_path.exists()

    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "x-title": "idempotency-test"
    }
    content = file_path.read_bytes()

    with allure.step("Две конкурентные загрузки одного файла"):
        resp1, resp2 = await asyncio.gather(
            async_api_client.post("/pptx_to_web/api/convert", headers=headers, content=content),
            async_api_client.post("/pptx_to_web/api/convert", headers=headers, content=content),
        )
        for resp in (resp1, resp2):
            if resp.status_code == 429:
                pytest.skip("Пропущено: rate limit (429) при множественных запросах")
            assert resp.status_code == 200
        uid1 = resp1.json()["data"]["uid"]
        uid2 = resp2.json()["data"]["uid"]

    with allure.step("Проверка уникальности UID"):
        assert uid1 != uid2, "Каждая загрузка должна получать уникальный UID"
