"""Контракт визуального наблюдения: потеря значка не маскируется кликабельностью."""

import pytest
from playwright.sync_api import sync_playwright

from tests.ui.test_editor_palette_color_addition import _capture_add_control


@pytest.mark.parametrize(
    ("fill", "background", "size", "accepted"),
    (("rgb(0, 0, 0)", "rgb(255, 255, 255)", 17, True),
     ("rgb(255, 255, 255)", "rgb(26, 26, 27)", 17, True),
     ("rgb(0, 0, 0)", "rgb(26, 26, 27)", 17, False),
     ("rgb(255, 255, 255)", "rgb(255, 255, 255)", 17, False),
     ("rgb(0, 0, 0)", "rgb(255, 255, 255)", 8, False)),
)
def test_add_control_observation_rejects_invisible_or_tiny_icon(tmp_path, fill, background, size, accepted):
    # Helper preflight намеренно отключает autoload pytest-плагинов.
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        try:
            page = browser.new_page()
            page.set_content(f"""
                <button aria-label="Добавить цвет" style="background:{background};width:32px;height:32px">
                  <svg width="{size}" height="{size}" viewBox="0 0 17 17">
                    <path fill="{fill}" d="M8 0h1v17H8zM0 8h17v1H0z"></path>
                  </svg>
                </button>
            """)
            button = page.get_by_role("button", name="Добавить цвет", exact=True)
            if accepted:
                _capture_add_control(button, tmp_path, "visible")
                assert (tmp_path / "visible.png").is_file()
            else:
                with pytest.raises(AssertionError):
                    _capture_add_control(button, tmp_path, "invalid")
        finally:
            browser.close()
