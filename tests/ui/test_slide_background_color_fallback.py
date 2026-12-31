"""Фон слайда: меню не подменяет пустой backgroundColor на белый; рендер уважает bgMode.

Oracle: задача 28732.
- Симптом 1 (меню): при bgMode=color и пустом backgroundColor сайд-меню
  «Фон слайда» показывает цвет темы background, а не '#fff'.
  Фикс ветки t_28732 (bd3f0077fa): SlideColorOption использует getColorValue(
  slide.backgroundColor || 'background').
- Симптом 2 (рендер): useSlide.getSlideColor возвращает градиент из
  newGradientConfig ДО проверки bgMode — при bgMode='color' слайд красится
  градиентом. На ветке этот код не менялся; проба фиксирует фактическое
  поведение как evidence для вердикта.
"""

from __future__ import annotations

import json

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    get_presentation_json,
    open_editor,
    set_presentation_json,
)

pytestmark = pytest.mark.concurrent_safe("owned")



def _wait_for_background(page: Page, timeout_ms: int = 20_000) -> None:
    """Дождаться, пока #board получит вычисленный фон (презентение грузится асинхронно)."""
    page.wait_for_function(
        """() => {
          const board = document.querySelector('#board[data-cur-board="current"]')
            || document.querySelector('#board');
          if (!board) return false;
          const c = getComputedStyle(board);
          const bg = (c.backgroundImage && c.backgroundImage !== 'none')
            ? c.backgroundImage : c.backgroundColor;
          return Boolean(bg && bg !== 'none' && bg !== 'rgba(0, 0, 0, 0)');
        }""",
        timeout=timeout_ms,
    )


def _slide_state(page: Page) -> dict:
    return page.evaluate(
        """() => {
          // Board.tsx накладывает фон на #board (data-cur-board='current').
          const board = document.querySelector('#board[data-cur-board="current"]')
            || document.querySelector('#board');
          if (!board) return {boardFound: false, background: null, carriers: []};
          const computed = getComputedStyle(board);
          const bg = (computed.backgroundImage && computed.backgroundImage !== 'none')
            ? computed.backgroundImage
            : computed.backgroundColor;
          const carriers = [];
          document.querySelectorAll('*').forEach(el => {
            const inline = el.style && (el.style.background || el.style.backgroundImage ||
              el.style.backgroundColor);
            if (!inline) return;
            const c = getComputedStyle(el);
            const b = (c.backgroundImage && c.backgroundImage !== 'none')
              ? c.backgroundImage : c.backgroundColor;
            if (!b || b === 'none' || b === 'rgba(0, 0, 0, 0)') return;
            const rect = el.getBoundingClientRect();
            if (rect.width < 200 || rect.height < 200) return;
            carriers.push({
              cls: (el.className || '').toString().slice(0, 80),
              id: el.id || null,
              bg: b.slice(0, 160),
              w: Math.round(rect.width),
              h: Math.round(rect.height),
            });
          });
          carriers.sort((a, b) => (b.w * b.h) - (a.w * a.h));
          return {
            boardFound: true,
            background: (bg && bg !== 'none' && bg !== 'rgba(0, 0, 0, 0)') ? bg : null,
            inlineStyle: board.getAttribute('style'),
            carriers: carriers.slice(0, 5),
          };
        }"""
    )


def _open_slide_background_menu(page: Page) -> None:
    board = page.locator('#editorLayer [data-cur-board="current"]')
    board.click(button="right")
    menu_item = page.get_by_text("Редактировать слайд").first
    expect(menu_item).to_be_visible(timeout=10_000)
    menu_item.click()
    hex_input = page.locator("input").filter(has_text="").first
    # заголовок сайд-меню
    expect(page.get_by_text("Фон слайда").first).to_be_visible(timeout=10_000)


def _read_menu_hex(page: Page) -> str:
    return page.evaluate(
        """() => {
          const inputs = [...document.querySelectorAll('input')];
          const value = inputs.map(i => i.value).find(v => /^#?[0-9a-fA-F]{3,8}$/.test(v || ''));
          return value || null;
        }"""
    )


@allure.label("source_task", "28732")
@pytest.mark.ui
def test_slide_background_menu_fallback_and_render_bgmode(
    authed_page: Page, api_client, auth_token, ui_base_url: str, owned_presentation_factory, qa_artifact_dir
) -> None:
    presentation_id = owned_presentation_factory.create()
    try:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        evidence: dict = {"presentation_id": presentation_id, "top_keys": sorted(payload.keys())}

        # --- Симптом 1: пустой backgroundColor, bgMode=color ---
        # Тема фона делается различимой, чтобы фолбэк на colors.background
        # был наблюдаем (иначе тема по умолчанию белая и фикс неотличим).
        slide = payload["slides"][0]
        original = json.loads(json.dumps(payload))
        payload["colors"]["background"] = "#3366CC"
        slide["bgMode"] = "color"
        slide["backgroundColor"] = None
        slide.pop("newGradientConfig", None)
        slide.pop("gradientStart", None)
        slide.pop("gradientEnd", None)
        set_presentation_json(api_client, auth_token, presentation_id, payload)

        open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        _wait_for_background(authed_page)
        rendered = _slide_state(authed_page)
        _open_slide_background_menu(authed_page)
        menu_hex = _read_menu_hex(authed_page)
        authed_page.screenshot(path=str(qa_artifact_dir / "28732-menu-fallback.png"))
        evidence["symptom1"] = {
            "rendered_background": rendered,
            "menu_hex": menu_hex,
        }
        # меню не должно показывать белый по умолчанию, если рендер не белый
        rendered_bg = (rendered.get("background") or "").strip().lower()
        menu_normalized = (menu_hex or "").replace("#", "").upper()
        assert menu_hex, "меню «Фон слайда» не показало ни одного hex-значения"
        assert menu_normalized == "3366CC", (
            f"28732 симптом 1: меню не показывает цвет темы background при пустом "
            f"backgroundColor (ожидалось 3366CC, меню={menu_hex}, рендер={rendered_bg})"
        )

        # --- Симптом 2: bgMode=color + leftover newGradientConfig ---
        authed_page.keyboard.press("Escape")
        payload2 = get_presentation_json(api_client, auth_token, presentation_id)
        slide2 = payload2["slides"][0]
        slide2["bgMode"] = "color"
        slide2["backgroundColor"] = "text2"
        slide2["newGradientConfig"] = {
            "type": "gradient-linear",
            "angle": 90,
            "gradientStops": [
                {"color": {"r": 1, "g": 0.6, "b": 0, "a": 1}, "position": 0},
                {"color": {"r": 1, "g": 0, "b": 0, "a": 1}, "position": 1},
            ],
            "gradientHandlePositions": [
                {"x": 0.5, "y": 0.0},
                {"x": 0.5, "y": 1.0},
                {"x": 1.0, "y": 0.5},
            ],
        }
        set_presentation_json(api_client, auth_token, presentation_id, payload2)
        authed_page.reload(wait_until="domcontentloaded")
        _wait_for_background(authed_page)
        rendered2 = _slide_state(authed_page)
        authed_page.screenshot(path=str(qa_artifact_dir / "28732-render-bgmode.png"))
        is_gradient = "gradient" in (rendered2.get("background") or "")
        evidence["symptom2"] = {"rendered_background": rendered2, "is_gradient": is_gradient}
        (qa_artifact_dir / "28732-evidence.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        assert rendered2.get("background"), (
            "28732 симптом 2: не удалось найти носитель фона слайда в DOM — "
            "проба рендера не детектирует элемент с background"
        )
        assert is_gradient is False, (
            "28732 симптом 2 НЕ исправлен: bgMode=color рендерится градиентом "
            f"({rendered2}) — newGradientConfig проверяется раньше bgMode в useSlide.getSlideColor"
        )
        set_presentation_json(api_client, auth_token, presentation_id, original)
    finally:
        owned_presentation_factory.delete(presentation_id)
