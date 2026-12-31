"""28746: серверная матрица типов пользовательских шрифтов."""

from pathlib import Path

import pytest

from tests.ui.test_editor_custom_fonts import _user_font_ids
from utils.api_steps import authorized_post


TTF = Path("data/fonts/positive/SourceSerif4-Regular.ttf").read_bytes()
OTF = Path("data/fonts/positive/SourceSerif4-Regular.otf").read_bytes()
WOFF = Path("data/fonts/positive/Manrope-Regular.woff").read_bytes()
WOFF2 = Path("data/fonts/positive/Manrope-Regular.woff2").read_bytes()
FOT_TTF = Path("data/fonts/negative/mismatch-ttf-content-as-otf.otf").read_bytes()
ROBOTO_FLEX = Path("data/fonts/positive/RobotoFlex.ttf").read_bytes()
NOTO_ARABIC = Path("data/fonts/positive/NotoSansArabic.ttf").read_bytes()


@pytest.mark.parametrize(
    ("filename", "content", "accepted"),
    [
        ("qa-valid.ttf", TTF, True),
        ("qa-valid.otf", OTF, True),
        ("qa-valid.woff", WOFF, True),
        ("qa-valid.woff2", WOFF2, True),
        ("qa-fot-carat.ttf", FOT_TTF, True),
        ("qa-roboto-flex.ttf", ROBOTO_FLEX, True),
        ("qa-noto-arabic.ttf", NOTO_ARABIC, True),
        ("qa-invalid.txt", TTF, False),
        ("qa-invalid.ttf", b"not a font", False),
        ("qa-mismatch.ttf", OTF, False),
        ("qa-mismatch.otf", TTF, False),
        ("qa-no-extension", TTF, False),
    ],
    ids=["ttf", "otf", "woff", "woff2", "fot-ttf-content", "variable-multiaxis", "variable-arabic", "unsupported-extension", "invalid-content", "ttf-mismatch", "otf-mismatch", "missing-extension"],
)
def test_font_file_type_api(api_client, auth_token, filename, content, accepted):
    """Расширение и magic bytes проверяются независимо, отказ не создаёт запись."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    before = _user_font_ids(api_client, auth_token)
    try:
        response = authorized_post(api_client, "/api/v1/fonts", auth_token, data={"name": f"qa-28746-{filename}"}, files={"file_content": (filename, content, "application/octet-stream")})
        assert response.status_code < 500, f"серверная ошибка для {filename}"
        payload = response.json()
        after = _user_font_ids(api_client, auth_token)
        if accepted:
            assert response.status_code == 200 and payload.get("success") is True, payload
            assert after - before, f"принятый {filename} не добавлен в v2-список"
        else:
            assert response.status_code >= 400 or payload.get("success") is False, payload
            assert after == before, f"отклонённый {filename} создал запись"
    finally:
        created = _user_font_ids(api_client, auth_token) - before
        if created:
            api_client._request(
                "DELETE", "/api/v1/fonts/user",
                json={"ids": sorted(created)}, headers=headers,
            )
