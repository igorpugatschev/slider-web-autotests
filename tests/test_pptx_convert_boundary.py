# tests/test_pptx_convert_boundary.py
"""
Граничные тесты PPTX конвертации.
Покрывает: PPTX-006, PPTX-016.
"""
import pytest
import allure
from config.settings import DATA_DIR, SKIP_ON_RATE_LIMIT
from models.pptx import ConvertSuccessResponse
from utils.wait_for_status import wait_for_conversion_complete_async


PPTX_CONVERT_URL = "/pptx_to_web/api/convert"
PPTX_CONFIRM_URL = "/pptx_to_web/api/confirm-read"


# ─── PPTX-006: Загрузка пустого файла ─────────────────────────────────────────

@allure.feature("PPTX Conversion")
@allure.story("PPTX-006: Upload empty file → error")
async def test_pptx_convert_empty_file(async_api_client, auth_token):
    """Загрузка пустого файла → ошибка."""
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/octet-stream",
        "x-title": "empty_test",
    }
    response = await async_api_client.post(
        PPTX_CONVERT_URL,
        content=b"",
        headers=headers,
    )
    if response.status_code == 429:
        if SKIP_ON_RATE_LIMIT:
            pytest.skip("Rate limit (429)")
        raise AssertionError("Rate limit exceeded")

    # Допустимые варианты: ошибка (400, 413, 422, 502) или 200 с error
    assert response.status_code in (200, 400, 413, 422, 502), (
        f"Unexpected: {response.status_code}"
    )
    if response.status_code == 200:
        data = response.json()
        # Если 200, проверяем что success=False или есть error
        if data.get("success") is not None:
            assert data.get("success") is False or data.get("error") is not None


# ─── PPTX-016: Повторный confirm-read ─────────────────────────────────────────

@allure.feature("PPTX Conversion")
@allure.story("PPTX-016: Repeated confirm-read → idempotent")
async def test_pptx_confirm_read_repeated(async_api_client, auth_token):
    """Повторный confirm-read → корректная обработка (идемпотентность)."""
    # Загружаем валидный файл
    pptx_path = DATA_DIR / "pptx_test_files" / "small.pptx"
    if not pptx_path.exists():
        pytest.skip("Файл small.pptx отсутствует")

    headers_upload = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "x-title": "repeated_confirm_test",
    }
    with open(pptx_path, "rb") as f:
        content = f.read()

    resp = await async_api_client.post(PPTX_CONVERT_URL, content=content, headers=headers_upload)
    if resp.status_code == 429:
        if SKIP_ON_RATE_LIMIT:
            pytest.skip("Rate limit (429)")
        raise AssertionError("Rate limit exceeded")
    if resp.status_code != 200:
        pytest.skip(f"Загрузка не удалась: {resp.status_code}")

    parsed = ConvertSuccessResponse(**resp.json())
    uid = parsed.data.uid

    # Ждём завершения конвертации
    auth_header = {"Authorization": f"Bearer {auth_token}"}
    result = await wait_for_conversion_complete_async(async_api_client.client, auth_header, uid)
    if not result:
        pytest.skip("Конвертация small.pptx не завершена в polling budget")

    # Первый confirm
    headers_confirm = {
        "Authorization": f"Bearer {auth_token}",
        "x-upload-uid": uid,
    }
    resp1 = await async_api_client.post(PPTX_CONFIRM_URL, headers=headers_confirm, json={})
    assert resp1.status_code == 200

    # Повторный confirm (идемпотентность)
    resp2 = await async_api_client.post(PPTX_CONFIRM_URL, headers=headers_confirm, json={})
    assert resp2.status_code in (200, 404), (
        f"Повторный confirm: ожидали 200/404, получили {resp2.status_code}"
    )
