"""Regular regression coverage for local video border radius and controls."""

from __future__ import annotations

import os
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect
from playwright.sync_api import Locator

from tests.ui.editor_content_helpers import (
    _filter_critical,
    click_content_tool,
    click_menu_item_by_text,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)


_KNOWN_VIDEO_RADIUS_CONSOLE_NOISE = (
    "Presentation not screenshots or presentation not user",
    "<path> attribute d: Expected number",
    "<svg> attribute viewBox: Expected number",
)

_DEFAULT_MACOS_VIDEO_FIXTURES = (
    Path(
        "/System/Library/PrivateFrameworks/SetupAssistantSupportUI.framework/"
        "Versions/A/Resources/newFeaturesVideo-en~mac.mp4"
    ),
    Path(
        "/System/Library/PrivateFrameworks/SiriUI.framework/"
        "Versions/A/Resources/Siri Is Ready - 480 x 250.mp4"
    ),
)


@pytest.fixture(scope="function")
def editor_video_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _resolve_video_fixture() -> Path:
    configured = os.getenv("UI_VIDEO_FIXTURE_PATH")
    candidates = [Path(configured)] if configured else []
    candidates.extend(_DEFAULT_MACOS_VIDEO_FIXTURES)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    pytest.skip(
        "Для EDITOR-VIDEO-RADIUS-CONTROLS-001 нужен настоящий локальный MP4 fixture: "
        "задайте UI_VIDEO_FIXTURE_PATH "
        "или запустите на macOS с системными video resources"
    )


def _upload_local_video_file(page: Page, video_path: Path) -> None:
    click_content_tool(page, "media")
    click_menu_item_by_text(page, "Видео")
    file_input = page.locator('input[type="file"][name="media_img"]')
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(video_path))


def _main_video_box(page: Page) -> dict:
    box = page.evaluate(
        """() => {
            const containers = [...document.querySelectorAll("#videoContainer")];
            const visible = containers
                .map((element) => {
                    const rect = element.getBoundingClientRect();
                    const style = window.getComputedStyle(element);
                    return {
                        x: rect.x,
                        y: rect.y,
                        width: rect.width,
                        height: rect.height,
                        area: rect.width * rect.height,
                        borderRadius: style.borderRadius,
                        overflow: style.overflow,
                    };
                })
                .filter((item) => item.width > 20 && item.height > 20)
                .sort((a, b) => b.area - a.area);
            return visible[0] || null;
        }"""
    )
    assert box, "Видео-контейнер не найден на рабочей области редактора"
    return box


def _click_main_video(page: Page) -> None:
    box = _main_video_box(page)
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _hover_main_video(page: Page) -> dict:
    box = _main_video_box(page)
    page.mouse.move(box["x"] + box["width"] / 2, max(1, box["y"] - 24))
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.86)
    page.evaluate(
        """() => {
            const emitMove = (element, rect) => {
                for (const type of ["pointermove", "mousemove", "mouseover"]) {
                    const event = type.startsWith("pointer")
                        ? new PointerEvent(type, {
                            bubbles: true,
                            composed: true,
                            clientX: rect.x + rect.width / 2,
                            clientY: rect.y + rect.height * 0.86,
                            pointerType: "mouse",
                        })
                        : new MouseEvent(type, {
                            bubbles: true,
                            composed: true,
                            view: window,
                            clientX: rect.x + rect.width / 2,
                            clientY: rect.y + rect.height * 0.86,
                        });
                    element.dispatchEvent(event);
                }
            };
            const containers = [...document.querySelectorAll("#videoContainer")];
            const visible = containers
                .map((element) => {
                    const rect = element.getBoundingClientRect();
                    return { element, rect, area: rect.width * rect.height };
                })
                .filter((item) => item.rect.width > 20 && item.rect.height > 20)
                .sort((a, b) => b.area - a.area);
            const largest = visible[0];
            if (!largest) {
                throw new Error("Video container was not found for mousemove");
            }
            for (const item of visible) {
                emitMove(item.element, item.rect);
            }
            const topElement = document.elementFromPoint(
                largest.rect.x + largest.rect.width / 2,
                largest.rect.y + largest.rect.height * 0.86,
            );
            if (topElement) {
                emitMove(topElement, largest.rect);
            }
        }"""
    )
    return box


def _set_video_radius(page: Page, value: str = "70") -> None:
    _click_main_video(page)
    settings_button = page.locator('[class*="right_button"]').first
    expect(settings_button).to_be_visible(timeout=10_000)
    settings_button.click()

    option = page.locator('[class*="side_menu_option"]').filter(has_text="Радиус углов").first
    expect(option).to_be_visible(timeout=10_000)
    radius_input = option.locator('input[type="number"]').first
    expect(radius_input).to_be_visible(timeout=10_000)
    radius_input.fill(value)
    radius_input.press("Enter")
    radius_input.dispatch_event("change")
    radius_input.dispatch_event("blur")

    page.wait_for_function(
        """() => {
            const containers = [...document.querySelectorAll("#videoContainer")];
            const largest = containers
                .map((element) => {
                    const rect = element.getBoundingClientRect();
                    return { element, area: rect.width * rect.height };
                })
                .sort((a, b) => b.area - a.area)[0]?.element;
            return largest && parseFloat(window.getComputedStyle(largest).borderRadius) > 0;
        }""",
        timeout=10_000,
    )


def _assert_video_did_not_move(before: dict, after: dict) -> None:
    for key in ("x", "y", "width", "height"):
        assert abs(before[key] - after[key]) < 1.5, (
            f"Drag по controls изменил {key}: до={before[key]}, после={after[key]}"
        )


def _largest_visible_locator(page: Page, selector: str) -> Locator:
    locators = page.locator(selector)
    best_index: int | None = None
    best_area = -1.0
    for index in range(locators.count()):
        candidate = locators.nth(index)
        box = candidate.bounding_box()
        if not box:
            continue
        area = box["width"] * box["height"]
        if area > best_area:
            best_index = index
            best_area = area
    assert best_index is not None, f"Не найден видимый locator {selector}"
    return locators.nth(best_index)


def _drag_visible_control(page: Page, control_root: Locator, selector: str) -> None:
    control = control_root.locator(selector).first
    expect(control).to_be_visible(timeout=10_000)
    box = control.bounding_box()
    assert box, f"Не удалось получить bounding box для {selector}"
    page.mouse.move(box["x"] + box["width"] * 0.35, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.65, box["y"] + box["height"] / 2, steps=4)
    page.mouse.up()


def _critical_console_errors(console: list[str]) -> list[str]:
    return [
        error
        for error in _filter_critical(console)
        if not any(noise in error for noise in _KNOWN_VIDEO_RADIUS_CONSOLE_NOISE)
    ]


@allure.feature("Editor video")
@allure.story("EDITOR-VIDEO-RADIUS-CONTROLS-001: local video border radius keeps player controls usable")
def test_editor_video_radius_keeps_controls_usable(
    authed_page: Page, ui_base_url, editor_video_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_video_presentation}",
    )

    _upload_local_video_file(authed_page, _resolve_video_fixture())

    expect(authed_page.locator("#videoContainer").first).to_be_visible(timeout=30_000)
    initial_box = _main_video_box(authed_page)
    assert initial_box["overflow"] == "hidden"

    _set_video_radius(authed_page)
    rounded_box = _main_video_box(authed_page)
    assert float(rounded_box["borderRadius"].replace("px", "")) > 0
    assert rounded_box["overflow"] == "hidden"

    authed_page.keyboard.press("Escape")
    _hover_main_video(authed_page)
    controls = _largest_visible_locator(authed_page, ".controls-container")
    expect(controls).to_be_visible(timeout=10_000)

    play_button = controls.locator("button").first
    expect(play_button).to_be_visible(timeout=10_000)
    play_button.click()
    authed_page.wait_for_function(
        """() => {
            const videos = [...document.querySelectorAll("#videoContainer video")];
            const largest = videos
                .map((video) => {
                    const rect = video.getBoundingClientRect();
                    return { video, area: rect.width * rect.height };
                })
                .sort((a, b) => b.area - a.area)[0]?.video;
            return largest && !largest.paused;
        }""",
        timeout=10_000,
    )

    before_progress_drag = _main_video_box(authed_page)
    _drag_visible_control(authed_page, controls, ".progress-bar")
    _assert_video_did_not_move(before_progress_drag, _main_video_box(authed_page))

    before_volume_drag = _main_video_box(authed_page)
    _drag_visible_control(authed_page, controls, ".volume-slider")
    _assert_video_did_not_move(before_volume_drag, _main_video_box(authed_page))

    fullscreen_button = controls.locator("button").last
    expect(fullscreen_button).to_be_visible(timeout=10_000)
    fullscreen_button.click()
    authed_page.wait_for_function(
        "() => document.fullscreenElement && document.fullscreenElement.tagName === 'VIDEO'",
        timeout=10_000,
    )
    authed_page.evaluate("() => document.fullscreenElement && document.exitFullscreen()")
    authed_page.wait_for_function("() => !document.fullscreenElement", timeout=10_000)

    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=10_000)
    assert not failures, f"5xx в редакторе: {failures}"
    assert not _critical_console_errors(console), (
        "Неотфильтрованные console.error в сценарии EDITOR-VIDEO-RADIUS-CONTROLS-001: "
        f"{_critical_console_errors(console)}"
    )
