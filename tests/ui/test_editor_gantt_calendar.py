"""Requirement-driven Gantt calendar coverage for tasks 27668/27752/27856."""

from __future__ import annotations

import re

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
    wait_for_presentation_json,
)
from utils.test_layer_contracts import ExpectedStageDefect


class GanttCalendarRangePersistenceStageDefect(ExpectedStageDefect):
    """Сохранённый общий период Gantt сбрасывается после reload Editor."""


class GanttExistingTimeRangePersistenceStageDefect(ExpectedStageDefect):
    """Изменённый существующий диапазон Gantt сбрасывается после reload."""


@pytest.fixture(scope="function")
def editor_gantt_calendar_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _has_gantt_chart(payload: dict) -> bool:
    return any(
        item.get("type") == "chart" and item.get("chartType") == "gantt"
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    )


def _click_radial_option_by_tooltip(page: Page, tooltip: str) -> None:
    options = page.locator(
        ".radial-menu_option:visible .menu-option_content:not(.menu-option_content__invisible)"
    )
    assert options.count() > 0, "Контекстное radial menu не содержит действий"
    seen_tooltips: list[str] = []
    for index in range(options.count()):
        option = options.nth(index)
        option.hover()
        visible_tooltip = page.locator(".tippy-content:visible")
        if visible_tooltip.count() == 1:
            actual_tooltip = visible_tooltip.inner_text().strip()
            seen_tooltips.append(actual_tooltip)
            if actual_tooltip == tooltip:
                option.click()
                return
    raise AssertionError(
        f"В radial menu не найдено действие с tooltip {tooltip!r}; "
        f"доступны: {seen_tooltips}"
    )


def _enable_editor_dark_mode(page: Page) -> None:
    debug_button = page.get_by_test_id("debug-menu-button")
    expect(debug_button).to_have_count(1)
    debug_button.click()
    state_page = page.get_by_text("state", exact=True)
    expect(state_page).to_be_visible()
    state_page.click()

    switch_to_dark = page.get_by_role("button", name="Change to dark", exact=True)
    if switch_to_dark.count() == 1:
        switch_to_dark.click()
    expect(page.get_by_role("button", name="Change to light", exact=True)).to_be_visible()
    debug_button.click()


def _create_gantt_and_open_header_calendar(
    page: Page,
    api_client,
    auth_token,
    ui_base_url: str,
    presentation_id: int,
    *,
    dark_mode: bool = False,
):
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    if dark_mode:
        _enable_editor_dark_mode(page)

    click_content_tool(page, "chart")
    gantt_category = page.get_by_text("Гант", exact=True)
    expect(gantt_category).to_have_count(1)
    gantt_category.click()
    gantt_variant = page.get_by_test_id("chart-button")
    expect(gantt_variant).to_have_count(1)
    gantt_variant.click()

    wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        _has_gantt_chart,
        description="диаграмма Ганта создана и сохранена",
    )
    _enter_gantt_edit_mode(page)
    calendar = _open_header_calendar(page)
    return failures, console, calendar


def _enter_gantt_edit_mode(page: Page) -> None:
    chart_item = page.locator("#editorLayer #item_parent[data-type='chart']")
    expect(chart_item).to_have_count(1)
    chart_item.click()
    chart_item.dblclick()
    page.wait_for_function(
        """() => document.querySelectorAll(
            '#editorLayer .sg-task.dragging-enabled .sg-task-content'
        ).length > 0""",
        timeout=10_000,
    )


def _open_header_calendar(page: Page):
    period_header = page.locator("#editorLayer .header-container:visible")
    expect(period_header).to_have_count(1)
    period_header.click()
    period_header.click(button="right")
    _click_radial_option_by_tooltip(page, "Период")
    calendar = page.locator(".slider-calendar-shell:visible")
    expect(calendar).to_have_count(1)
    expect(calendar).to_contain_text("Календарь")
    return calendar


def _open_existing_time_range_calendar(page: Page):
    time_range = page.locator("#editorLayer .sg-time-range:visible")
    expect(time_range).to_have_count(1)
    hit_position = time_range.evaluate(
        """node => {
            const box = node.getBoundingClientRect();
            for (let y = 2; y < box.height; y += 4) {
                for (let x = 2; x < box.width; x += 4) {
                    const hit = document.elementFromPoint(box.left + x, box.top + y);
                    if (hit && node.contains(hit)) return {x, y};
                }
            }
            return null;
        }"""
    )
    assert hit_position is not None, (
        "У существующего диапазона нет доступной для пользовательского клика области"
    )
    time_range.click(position=hit_position, trial=True)
    time_range.click(position=hit_position)
    time_range.click(position=hit_position, button="right")
    _click_radial_option_by_tooltip(page, "Изменить промежуток")
    calendar = page.locator(".slider-calendar-shell:visible")
    expect(calendar).to_have_count(1)
    expect(calendar).to_contain_text("Календарь")
    return calendar


@allure.feature("Editor Gantt calendar")
@allure.label("source_task", "27856")
@allure.story("calendar overlay follows the dark Figma gradient")
def test_editor_gantt_calendar_uses_dark_gradient_overlay(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_gantt_calendar_presentation,
) -> None:
    failures, console, calendar = _create_gantt_and_open_header_calendar(
        authed_page,
        api_client,
        auth_token,
        ui_base_url,
        editor_gantt_calendar_presentation,
        dark_mode=True,
    )

    overlay = authed_page.locator("body > div[style*='z-index: 9998']:visible")
    expect(overlay).to_have_count(1)
    background = overlay.evaluate("node => getComputedStyle(node).backgroundImage")
    assert "linear-gradient" in background
    assert "55, 55, 61" in background
    assert "88, 88, 94" in background
    assert background.count("0.8") >= 2
    assert "0, 0, 0" not in background

    authed_page.keyboard.press("Escape")
    expect(calendar).to_be_hidden()
    expect(overlay).to_be_hidden()

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor Gantt calendar")
@allure.label("source_task", "27856")
@allure.story("right panel, dropdowns, year navigation and resize")
def test_editor_gantt_calendar_controls_remain_interactive(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_gantt_calendar_presentation,
) -> None:
    failures, console, calendar = _create_gantt_and_open_header_calendar(
        authed_page,
        api_client,
        auth_token,
        ui_base_url,
        editor_gantt_calendar_presentation,
    )
    panel = calendar.locator(".slider-calendar-right-panel")
    expect(panel).to_be_visible()
    panel.click(position={"x": 20, "y": 20})
    expect(calendar).to_be_visible()

    month_trigger = panel.locator(".input-month-trigger").first
    month_trigger.click()
    expect(month_trigger).to_have_class(re.compile(r"\bis-open\b"))
    calendar.locator(".vc-embed-info__title").click()
    expect(month_trigger).not_to_have_class(re.compile(r"\bis-open\b"))
    expect(calendar).to_be_visible()

    year_header = calendar.locator(".vc-header__current-year")
    before_year = year_header.inner_text().strip()
    year_header.click()
    year_picker = calendar.locator(".slider-calendar-year-picker")
    expect(year_picker).to_have_class(re.compile(r"\bis-open\b"))
    active_year = year_picker.locator(".slider-calendar-year-picker__item.is-active")
    alternative_year = year_picker.locator(
        ".slider-calendar-year-picker__item:not(.is-active)"
    ).filter(has_text=str(int(before_year) + 1))
    expect(alternative_year).to_have_count(1)
    alternative_year.click()
    expect(year_picker).not_to_have_class(re.compile(r"\bis-open\b"))
    expect(year_header).to_contain_text(str(int(before_year) + 1))

    authed_page.set_viewport_size({"width": 1280, "height": 720})
    expect(calendar).to_be_visible()
    expect(panel).to_be_visible()
    shell_box = calendar.bounding_box()
    assert shell_box is not None and shell_box["height"] <= 720

    scroll_pane = calendar.locator(".slider-calendar-scroll-pane")
    expect(scroll_pane).to_have_count(1)
    scroll_pane.evaluate("node => { node.scrollTop = 100; node.dispatchEvent(new Event('scroll')) }")
    expect(scroll_pane).to_have_class(re.compile(r"\bis-scrolling\b"))
    authed_page.wait_for_timeout(850)
    expect(scroll_pane).not_to_have_class(re.compile(r"\bis-scrolling\b"))

    calendar.locator(".close").click()
    expect(calendar).to_be_hidden()
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor Gantt calendar")
@allure.label("source_task", "27856")
@allure.story("invalid and incomplete dates cannot be saved")
@pytest.mark.parametrize("invalid_day", ["", "0", "32"])
def test_editor_gantt_calendar_rejects_invalid_day_boundaries(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_gantt_calendar_presentation,
    invalid_day: str,
) -> None:
    failures, console, calendar = _create_gantt_and_open_header_calendar(
        authed_page,
        api_client,
        auth_token,
        ui_base_url,
        editor_gantt_calendar_presentation,
    )
    start_day = calendar.locator(".slider-calendar-right-panel .input-day").first
    start_day.fill(invalid_day)
    start_day.press("Tab")
    if invalid_day:
        expect(start_day).to_have_class(re.compile(r"\bis-invalid\b"))
    else:
        expect(start_day).not_to_have_class(re.compile(r"\bis-invalid\b"))
    save = calendar.get_by_role("button", name="Сохранить", exact=True)
    expect(save).to_be_disabled()
    expect(calendar).to_be_visible()

    start_day.fill("1")
    start_day.press("Tab")
    expect(start_day).not_to_have_class(re.compile(r"\bis-invalid\b"))
    expect(save).to_be_enabled()
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor Gantt calendar")
@allure.label("source_task", "27856")
@allure.story("range selection has endpoints, ribbon and save-only semantics")
@pytest.mark.xfail(
    strict=True,
    reason=(
        "BUG-27856-GANTT-HEADER-RANGE-NOT-PERSISTED: сохранённый период "
        "шапки сбрасывается после reload"
    ),
    raises=GanttCalendarRangePersistenceStageDefect,
)
def test_editor_gantt_calendar_range_preview_and_save_only(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_gantt_calendar_presentation,
) -> None:
    failures, console, calendar = _create_gantt_and_open_header_calendar(
        authed_page,
        api_client,
        auth_token,
        ui_base_url,
        editor_gantt_calendar_presentation,
    )
    original_period = calendar.locator(".period").inner_text().strip()
    current_days = calendar.locator(
        '[data-vc-date-month="current"] [data-vc-date-btn]:visible'
    )
    assert current_days.count() >= 4
    current_days.nth(1).click()
    current_days.nth(3).hover()
    preview = calendar.locator('[data-vc-date-range-tooltip]:not([data-vc-date-range-tooltip="hidden"])')
    assert preview.count() <= 1
    current_days.nth(3).click()

    selected = calendar.locator("[data-vc-date-selected]")
    assert selected.count() >= 3
    expect(calendar.locator('[data-vc-date-selected="first"]')).to_have_count(1)
    expect(calendar.locator('[data-vc-date-selected="last"]')).to_have_count(1)
    expect(calendar.locator('[data-vc-date-selected="middle"]')).not_to_have_count(0)
    changed_period = calendar.locator(".period").inner_text().strip()
    assert changed_period != original_period

    authed_page.keyboard.press("Escape")
    expect(calendar).to_be_hidden()

    # Reopen the supported header flow: an unsaved draft must not be applied.
    _enter_gantt_edit_mode(authed_page)
    reopened = _open_header_calendar(authed_page)
    expect(reopened.locator(".period")).to_have_text(original_period)

    days = reopened.locator('[data-vc-date-month="current"] [data-vc-date-btn]:visible')
    days.nth(1).click()
    days.nth(3).click()
    saved_period_label = reopened.locator(".period")
    expect(saved_period_label).not_to_have_text(original_period)
    expect(saved_period_label).not_to_have_text("Не выбран")
    saved_period = saved_period_label.inner_text().strip()
    reopened.get_by_role("button", name="Сохранить", exact=True).click()
    expect(reopened).to_be_hidden()
    authed_page.keyboard.press("Escape")
    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)

    _enter_gantt_edit_mode(authed_page)
    _open_header_calendar(authed_page)
    restored_period = authed_page.locator(
        ".slider-calendar-shell:visible .period"
    ).inner_text().strip()
    if restored_period != saved_period:
        raise GanttCalendarRangePersistenceStageDefect(
            f"После reload ожидался период {saved_period}, получен {restored_period}"
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor Gantt calendar")
@allure.label("source_task", "27856")
@allure.story("an edited existing time range persists after reload")
@pytest.mark.xfail(
    strict=True,
    reason=(
        "BUG-27856-GANTT-EXISTING-RANGE-NOT-PERSISTED: изменённый через "
        "«Изменить промежуток» диапазон сбрасывается после reload"
    ),
    raises=GanttExistingTimeRangePersistenceStageDefect,
)
def test_editor_gantt_existing_time_range_persists_after_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_gantt_calendar_presentation,
) -> None:
    failures, console, _ = _create_gantt_and_open_header_calendar(
        authed_page,
        api_client,
        auth_token,
        ui_base_url,
        editor_gantt_calendar_presentation,
    )
    authed_page.keyboard.press("Escape")
    expect(authed_page.locator(".slider-calendar-shell:visible")).to_have_count(0)

    calendar = _open_existing_time_range_calendar(authed_page)
    original_period = calendar.locator(".period").inner_text().strip()
    current_days = calendar.locator(
        '[data-vc-date-month="current"] [data-vc-date-btn]:visible'
    )
    assert current_days.count() >= 4
    current_days.nth(1).click()
    current_days.nth(3).click()
    saved_period = calendar.locator(".period").inner_text().strip()
    assert saved_period != original_period
    calendar.get_by_role("button", name="Сохранить", exact=True).click()
    expect(calendar).to_be_hidden()

    authed_page.keyboard.press("Escape")
    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    _enter_gantt_edit_mode(authed_page)
    restored = _open_existing_time_range_calendar(authed_page)
    restored_period = restored.locator(".period").inner_text().strip()
    if restored_period != saved_period:
        raise GanttExistingTimeRangePersistenceStageDefect(
            f"После reload ожидался диапазон {saved_period}, получен {restored_period}"
        )
    assert_editor_health(authed_page, failures, console)
