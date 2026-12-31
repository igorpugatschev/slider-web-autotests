"""28746: согласованность выбора файла, ответа API и уведомления редактора."""

from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.ui.test_editor_custom_fonts import (
    FONT_ADDED,
    SLOW,
    STYLE_MAIN,
    _open_style_settings,
    _select_style,
    _user_font_ids,
    custom_font_presentation,
)


@pytest.mark.ui
@pytest.mark.parametrize("extension", ["woff", "woff2"])
def test_supported_web_font_file_ui(
    authed_page: Page, ui_base_url: str, api_client, auth_token,
    custom_font_presentation: int, extension: str,
) -> None:
    before = _user_font_ids(api_client, auth_token)
    _open_style_settings(authed_page, ui_base_url, custom_font_presentation)
    _select_style(authed_page, STYLE_MAIN)
    font_file = Path(f"data/fonts/positive/Manrope-Regular.{extension}")
    with authed_page.expect_response(
        lambda response: "/api/v1/fonts" in response.url and response.request.method == "POST",
        timeout=SLOW,
    ) as upload:
        authed_page.locator("#loadFont").set_input_files({
            "name": f"qa-28746-{extension}.{extension}",
            "mimeType": "application/octet-stream",
            "buffer": font_file.read_bytes(),
        })
    assert upload.value.status == 200 and upload.value.json().get("success") is True
    expect(authed_page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)
    assert _user_font_ids(api_client, auth_token) - before


@pytest.mark.ui
@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("invalid.txt", b"not a font"),
        ("invalid.ttf", b"not a font"),
        ("mismatch.ttf", Path("data/fonts/positive/SourceSerif4-Regular.otf").read_bytes()),
    ],
    ids=["unsupported-extension", "invalid-content", "format-mismatch"],
)
def test_font_file_type_ui_matches_backend(
    authed_page: Page, ui_base_url: str, api_client, auth_token,
    custom_font_presentation: int, filename: str, content: bytes,
) -> None:
    before = _user_font_ids(api_client, auth_token)
    _open_style_settings(authed_page, ui_base_url, custom_font_presentation)
    _select_style(authed_page, STYLE_MAIN)
    accepted_types = {
        item.strip() for item in authed_page.locator("#loadFont").get_attribute("accept").split(",")
    }
    assert accepted_types == {".ttf", ".otf", ".woff", ".woff2"}

    # Прямое назначение файла обходит системный picker и проверяет обработку
    # отказа API независимо от того, позволяет ли picker выбрать этот файл.
    with authed_page.expect_response(
        lambda response: "/api/v1/fonts" in response.url and response.request.method == "POST",
        timeout=SLOW,
    ) as upload:
        authed_page.locator("#loadFont").set_input_files({
            "name": filename,
            "mimeType": "application/octet-stream",
            "buffer": content,
        })
    response = upload.value
    payload = response.json()
    assert response.status >= 400 or payload.get("success") is False
    toast = authed_page.locator('body > div[class^="toast-"]:not(.toast-container)')
    expect(toast).to_be_visible(timeout=SLOW)
    toast_text = toast.inner_text()
    assert toast_text and toast_text != FONT_ADDED, f"{filename}: неверное уведомление {toast_text!r}"
    if response.status == 200:
        # При semantic failure фронтенд должен показать точную причину API.
        error_message = payload.get("error")
        assert isinstance(error_message, str) and error_message
        assert toast_text == error_message, (toast_text, error_message)
    else:
        # HTTP-ошибки могут приходить без пригодного текста backend error.
        # UI всё равно обязан показать отказ, а не сообщение об успехе.
        assert response.status >= 400
    assert _user_font_ids(api_client, auth_token) == before
