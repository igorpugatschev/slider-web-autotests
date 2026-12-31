"""Действия на холсте и сравнение свойств фигуры после снятия заливки."""

from io import BytesIO

from PIL import Image
from playwright.sync_api import expect


def assert_properties(before, after):
    for key in ("stroke", "borderGradient", "width", "height", "left", "top", "shadow", "opacity"):
        assert after.get(key) == before.get(key), key


def open_panel(page, width):
    panel = page.locator(".dropdown-side-menu:visible")
    if not panel.is_visible():
        page.locator('#editorLayer [class*="right_button"]:visible').click()
    expect(panel.locator('[title="Толщина"] input')).to_have_value(str(width))
    return panel


def move_and_resize(page, node):
    def drag(target, dx, dy):
        rect = target.bounding_box()
        x = rect["x"] + rect["width"] / 2
        y = rect["y"] + rect["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=10)
        page.mouse.up()

    drag(node, 48, 24)
    drag(page.locator('#resizer[class*="resize_bottom_right"]:visible'), 32, 24)


def assert_invisible(page, rect):
    # Включить и область за краем фигуры, иначе однородная заливка даст ложный успех.
    clip = {k: v + (8 if k in ("width", "height") else -4) for k, v in rect.items()}
    with Image.open(BytesIO(page.screenshot(clip=clip))) as image:
        extrema = image.convert("RGB").getextrema()
    assert all(high - low <= 1 for low, high in extrema), extrema
    return extrema


def set_effects(page, border, palette, panel):
    border.click()
    palette.locator(".slider-track").click()
    page.keyboard.press("Escape")
    panel.get_by_text("Мягкая", exact=True).click()
    panel.locator('[title="Прозрачность"] .slider-track').click()


def check_panel_history(page, panel, saved, filled):
    panel.locator('[title="Заливка"] .color_bubble_big').click()
    page.get_by_label("Без цвета", exact=True).click()
    page.keyboard.press("Escape")
    for step, action, expected in (
        ("panel", None, "transparent"),
        ("undo", "Undo action", "accent2"),
        ("redo", "Redo action", "transparent"),
    ):
        if action:
            page.get_by_role("button", name=action, exact=True).click(timeout=60000)
        item = saved(step, lambda i: i.get("backgroundColor") == expected)
        assert_properties(filled, item)


def check_gradient(page, border, palette, fill, color, saved, shot):
    border.click()
    palette.get_by_role("button", name="Градиент", exact=True).click()
    page.keyboard.press("Escape")
    gradient = saved("gradient", lambda i: i["borderGradient"]["isGradient"]
                     and i.get("backgroundColor") == "accent1")
    color(fill, "Без цвета")
    removed = saved("gradient_removed", lambda i: i.get("backgroundColor") == "transparent")
    assert_properties(gradient, removed)
    shot("gradient_removed")
    return removed
