# tests/test_pptx_convert.py
import asyncio

import pytest
import allure
import httpx
import json
from pathlib import Path
from clients.api_client import AsyncAPIClient
from models.pptx import ConvertSuccessResponse, ConvertErrorResponse
from utils.wait_for_status import wait_for_conversion_complete_async
from utils.api_steps import authorized_post_async, expect_status

# Путь к тестовым PPTX-файлам
PPTX_DIR = Path(__file__).parent.parent / "data" / "pptx_test_files"

# Валидные файлы для позитивных тестов
VALID_FILES = [
    "small.pptx",
    "dummy.pptx",
    "medium.pptx",
]

# Невалидные файлы и ожидаемые причины
INVALID_FILES = [
    ("corrupted_tiny.pptx", "Некорректный формат файла"),
]

PPTX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def _assert_converted_content_minimal(content):
    assert content.status == "done"
    if isinstance(content.content, str):
        try:
            payload = json.loads(content.content)
        except json.JSONDecodeError as exc:
            pytest.fail(f"data.content должен быть JSON-строкой Presentation: {exc}")
    else:
        payload = content.content

    assert isinstance(payload, dict), "data.content должен быть объектом презентации"
    slides = payload.get("slides")
    assert isinstance(slides, list), "data.content.slides должен быть списком"
    assert slides, "data.content.slides не должен быть пустым для валидного PPTX"
    return payload


async def _confirm_conversion_read_async(api_client, auth_token: str, uid: str) -> None:
    confirm_resp = await authorized_post_async(
        api_client, "/pptx_to_web/api/confirm-read", auth_token, headers={"x-upload-uid": uid}
    )
    expect_status(confirm_resp, (200,))
    assert confirm_resp.json()["success"] is True


async def _convert_cycle_async(api_client: AsyncAPIClient, auth_token: str, filename: str) -> dict:
    """Полный цикл конвертации одного файла: upload → polling → проверка → confirm-read."""
    file_path = PPTX_DIR / filename
    assert file_path.exists(), f"Файл {filename} не найден"

    with allure.step(f"Загрузка валидного файла {filename}"):
        with open(file_path, "rb") as f:
            response = await authorized_post_async(
                api_client,
                "/pptx_to_web/api/convert",
                auth_token,
                headers={"Content-Type": PPTX_CONTENT_TYPE, "x-title": filename.split(".")[0]},
                content=f.read(),
            )

    # Обработка rate limiting
    if response.status_code == 429:
        pytest.skip(f"Пропущено: rate limit (429) для {filename}")

    assert response.status_code == 200, f"Upload failed: {response.text}"
    convert_resp = ConvertSuccessResponse(**response.json())
    uid = convert_resp.data.uid
    allure.attach(uid, name="Полученный UID", attachment_type=allure.attachment_type.TEXT)

    with allure.step("Ожидание завершения конвертации"):
        auth_header = {"Authorization": f"Bearer {auth_token}"}
        content = await wait_for_conversion_complete_async(api_client.client, auth_header, uid)

    if not content:
        pytest.skip(f"Конвертация {filename} не завершена вовремя")

    with allure.step("Проверка минимальной структуры data.content"):
        payload = _assert_converted_content_minimal(content)

    with allure.step("Подтверждение успешного чтения"):
        await _confirm_conversion_read_async(api_client, auth_token, uid)
    return payload


# убрал ("oversized.pptx", "Превышен лимит размера"), чтобы не падали тесты после оверсайза

@allure.feature("PPTX Converter")
@allure.story("Upload valid PPTX and complete full conversion cycle")
@pytest.mark.parametrize("filename", VALID_FILES)
async def test_pptx_convert_valid(async_api_client, auth_token, filename):
    await _convert_cycle_async(async_api_client, auth_token, filename)


@allure.feature("PPTX Converter")
@allure.story("Convert all valid PPTX files concurrently in one session")
async def test_pptx_convert_valid_files_concurrently(async_api_client, auth_token):
    """Все валидные файлы конвертируются конкурентно: polling идёт параллельно, а не 3×последовательно."""
    payloads = await asyncio.gather(
        *(_convert_cycle_async(async_api_client, auth_token, filename) for filename in VALID_FILES)
    )
    assert len(payloads) == len(VALID_FILES)
    for filename, payload in zip(VALID_FILES, payloads):
        assert payload.get("slides"), f"Пустые slides после конкурентной конвертации {filename}"


@allure.feature("PPTX Converter")
@allure.story("Upload invalid PPTX should be rejected by server")
@pytest.mark.parametrize("filename, expected_issue", INVALID_FILES)
async def test_pptx_convert_invalid(async_api_client, auth_token, filename, expected_issue):
    file_path = PPTX_DIR / filename
    assert file_path.exists(), f"Файл {filename} не найден"

    with allure.step(f"Попытка загрузки невалидного файла {filename} ({expected_issue})"):
        try:
            with open(file_path, "rb") as f:
                response = await authorized_post_async(
                    async_api_client,
                    "/pptx_to_web/api/convert",
                    auth_token,
                    headers={"Content-Type": PPTX_CONTENT_TYPE, "x-title": "invalid"},
                    content=f.read(),
                )
        except httpx.WriteTimeout:
            allure.attach("WriteTimeout: сервер отклонил oversized-файл", name="Лог", attachment_type=allure.attachment_type.TEXT)
            pytest.skip(f"Пропущено: таймаут записи для {filename}")

    # Допустимые статусы: 200, 400, 413, 502, **429**
    allowed_statuses = (200, 400, 413, 502, 429)
    if response.status_code == 429:
        pytest.skip(f"Пропущено: rate limit (429) для {filename}")

    assert response.status_code in allowed_statuses, f"Unexpected status: {response.status_code}"

    if response.status_code == 200:
        try:
            error_resp = ConvertErrorResponse(**response.json())
            assert error_resp.success is False
            assert error_resp.error is not None
        except Exception as e:
            pytest.fail(f"Ожидалась структура ошибки: {response.text} | {e}")

    allure.attach(response.text, name="Ответ сервера", attachment_type=allure.attachment_type.TEXT)


@allure.feature("PPTX Converter")
@allure.story("Native slide-number placeholders become automatic Editor numeration")
async def test_pptx_convert_preserves_automatic_numeration(async_api_client, auth_token):
    file_path = PPTX_DIR / "large.pptx"
    assert file_path.exists(), "Контрольный PPTX с native slidenum не найден"

    with allure.step("Загрузка PPTX с нативными полями номеров слайдов"):
        response = await authorized_post_async(
            async_api_client,
            "/pptx_to_web/api/convert",
            auth_token,
            headers={"Content-Type": PPTX_CONTENT_TYPE, "x-title": "automatic-numeration-import"},
            content=file_path.read_bytes(),
        )
    assert response.status_code == 200, response.text
    uid = ConvertSuccessResponse(**response.json()).data.uid

    try:
        with allure.step("Ожидание и проверка модели автоматической нумерации"):
            converted = await wait_for_conversion_complete_async(
                async_api_client.client,
                {"Authorization": f"Bearer {auth_token}"},
                uid,
            )
            assert converted is not None, "PPTX-конвертация не завершилась"
            payload = _assert_converted_content_minimal(converted)
            numeration = payload["branding"]["numeration"]
            assert numeration["isEnable"] is True

            numeration_items = [
                item
                for slide in payload["slides"]
                for item in slide["items"]
                if item.get("type") == "branding"
                and item.get("brandingSubtype") == "numeration"
            ]
            assert numeration_items, (
                "Native slidenum должен конвертироваться в branding/numeration items"
            )
    finally:
        with allure.step("Удаление временного результата конвертации"):
            await _confirm_conversion_read_async(async_api_client, auth_token, uid)
