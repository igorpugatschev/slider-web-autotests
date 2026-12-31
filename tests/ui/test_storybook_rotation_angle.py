"""29228: состояния поля «Угол» в Storybook UI-kit, Figma 15769:396240."""
import os

import pytest
from playwright.sync_api import Page, expect


@pytest.mark.parametrize(
    ("state", "background"),
    [
        ("default", "rgba(0, 0, 0, 0)"),
        ("hover", "rgba(26, 26, 27, 0.04)"),
        ("active", "rgba(0, 91, 255, 0.07)"),
        ("disabled", "rgba(0, 0, 0, 0)"),
    ],
)
def test_angle_story_matches_design(page: Page, state: str, background: str) -> None:
    base = os.getenv("STORYBOOK_URL", "").rstrip("/")
    if not base:
        pytest.skip("Укажите STORYBOOK_URL для проверки UI-kit")
    response = page.goto(f"{base}/iframe.html?id=input-group-number-angle--{state}&viewMode=story")
    assert response is not None and response.ok
    group = page.locator('#storybook-root [data-slot="input-number-group"]')
    field = group.locator("input")
    expect(field).to_be_visible()
    expect(group).to_have_css("background-color", background)
    expect(group).to_have_css("height", "32px")
    expect(group).to_have_css("border-radius", "100px")
    expect(group).to_have_css("gap", "4px")
    controls = group.locator("input, button")
    expect(controls).to_have_count(3)
    for control in controls.all():
        if state == "disabled":
            expect(control).to_be_disabled()
        else:
            expect(control).to_be_enabled()
    color = "rgba(26, 26, 27, 0.24)" if state == "disabled" else "rgb(26, 26, 27)"
    expect(field).to_have_css("color", color)
    expect(field).to_have_css("font-size", "12px")
    # Начертание задаёт панель редактора; его проверяем на самой панели.
