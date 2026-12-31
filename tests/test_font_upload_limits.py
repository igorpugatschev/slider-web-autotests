"""Предел размера файла шрифта: >100 MB должен отклоняться сервером (413)."""

from __future__ import annotations

import allure
import pytest

from tests.ui.test_editor_user_fonts import _font_catalog
from utils.api_steps import authorized_post

MAX_CONTENT_BYTES = 100 * 1024 * 1024


def _oversize_font(tmp_path) -> "object":
    path = tmp_path / "qa-oversize.ttf"
    with path.open("wb") as handle:
        handle.write(b"\x00\x01\x00\x00")  # TTF magic
        handle.seek(MAX_CONTENT_BYTES + 1024 * 1024 - 1)
        handle.write(b"\x00")
    return path


@allure.feature("Editor user fonts")
@allure.story("Файл шрифта больше лимита отклоняется без следа в каталоге")
def test_oversized_font_upload_is_rejected_with_413(api_client, auth_token, tmp_path) -> None:
    before = _font_catalog(api_client, auth_token)
    path = _oversize_font(tmp_path)
    assert path.stat().st_size > MAX_CONTENT_BYTES

    with path.open("rb") as handle:
        response = authorized_post(api_client, "/api/v1/fonts", auth_token, data={"name": "qa-oversize"}, files={"file_content": (path.name, handle, "application/octet-stream")})

    allure.attach(
        f"status={response.status_code}; body={response.text[:200]!r}",
        name="oversize-upload",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert response.status_code == 413, (
        f"файл больше {MAX_CONTENT_BYTES} Б должен отклоняться с 413, "
        f"получено {response.status_code}: {response.text[:200]}"
    )
    after = _font_catalog(api_client, auth_token)
    assert set(after) == set(before), (
        f"отклонённый oversize-файл изменил каталог: {sorted(set(after) - set(before))}"
    )
