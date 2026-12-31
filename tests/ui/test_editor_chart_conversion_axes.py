"""Oracle: смена типа диаграммы не скрывает оси координат (задача 26714).

Требование карточки: «WEB. Диаграммы. При смене типа скрываются оси».
Пользователь меняет тип диаграммы через панель редактирования, и координатные
оси cartesian-типов остаются видимыми; подписи категорий не теряются.

UI-путь: `ChartEditMenu` -> `ChartPopover` -> `ChartEditorsStore.getEditor(id).convert(type,
{direction, useScales: true})`. При явном `useScales` библиотека выставляет
`chartOptions.scales.<axis>.display = true` (src/packages/chart/slider-chart-editor.js),
поэтому скрытые оси после конверсии означают регресс.

Отдельный сценарий (xfail) фиксирует потерю подписей категорий при конверсии
туда-обратно через круговую диаграмму: это другой дефект того же UI-пути.
"""

from __future__ import annotations

import json
from typing import Any

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    click_first_chart_variant,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    place_pending_item_on_board,
    wait_for_presentation_json,
)

CHART_TYPE_CHANGE_ICON = "button:has(svg[viewBox='0 0 18 17'])"  # иконка chart-change
CHART_VARIANT = "[data-testid='chart-button']:visible"


class ChartCategoryLabelsLost(AssertionError):
    """Дефект: конверсия типа очищает подписи категорий диаграммы."""


class ChartConversionNotApplied(AssertionError):
    """Дефект: модалка смены типа закрывается, но тип диаграммы не меняется."""


def _chart_item(payload: dict[str, Any]) -> dict[str, Any] | None:
    for slide in payload.get("slides") or []:
        for item in slide.get("items") or []:
            if item.get("type") == "chart":
                return item
    return None


def _chart_data(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("chartData")
    if isinstance(data, str):
        data = json.loads(data)
    assert isinstance(data, dict), f"chartData имеет тип {type(data).__name__}"
    return data


def _chart_type(payload: dict[str, Any]) -> str | None:
    item = _chart_item(payload)
    return None if item is None else _chart_data(item).get("chartType")


def _wait_chart(
    page: Page,
    api_client,
    auth_token: str,
    presentation_id: int,
    expected_type: str,
) -> dict[str, Any]:
    payload = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda current: _chart_type(current) == expected_type,
        description=f"chartType={expected_type}",
    )
    item = _chart_item(payload)
    assert item is not None, "В сохранённой презентации нет диаграммы"
    data = _chart_data(item)
    allure.attach(
        json.dumps(data, ensure_ascii=False, indent=2),
        name=f"chartData.{expected_type}",
        attachment_type=allure.attachment_type.JSON,
    )
    return data


def _select_chart(page: Page) -> None:
    """Диаграмма — единственный объект презентации, её центр совпадает с центром области."""
    editor = page.locator("[class*='editor']").first
    box = editor.bounding_box()
    assert box, "Не удалось определить рабочую область редактора"
    page.mouse.click(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
    page.wait_for_timeout(1_000)


def _convert_chart_type(page: Page, category: str) -> None:
    """Сменить тип через модалку «Смена типа диаграммы» и дождаться применения."""
    _select_chart(page)
    page.locator(CHART_TYPE_CHANGE_ICON).first.click()
    modal_title = page.get_by_text("Смена типа диаграммы", exact=False).first
    expect(modal_title).to_be_visible(timeout=15_000)

    page.get_by_role("button", name=category, exact=True).click()
    # Правая панель перерисовывается асинхронно: без паузы клик попадает
    # в плитки предыдущей категории, которые остаются в DOM.
    page.wait_for_timeout(3_500)

    page.locator(CHART_VARIANT).first.click()
    expect(modal_title).to_be_hidden(timeout=15_000)
    page.wait_for_timeout(1_000)


def _convert_back_to_histogram(
    page: Page,
    api_client,
    auth_token: str,
    presentation_id: int,
) -> dict[str, Any]:
    """Вернуть гистограмму из круговой; первая попытка иногда не применяется."""
    for attempt in range(1, 4):
        _convert_chart_type(page, "Гистограммы")
        try:
            return _wait_chart(page, api_client, auth_token, presentation_id, "bar")
        except AssertionError:
            if attempt == 3:
                raise ChartConversionNotApplied(
                    "Конверсия pie->bar не применилась за 3 попытки: "
                    "модалка закрывается, тип остаётся pie"
                ) from None
    raise ChartConversionNotApplied("Конверсия pie->bar не применилась")


def _add_chart(page: Page) -> None:
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    place_pending_item_on_board(page)
    page.wait_for_timeout(2_000)


@allure.feature("Editor. Диаграммы")
@allure.story("смена типа диаграммы сохраняет оси координат")
@pytest.mark.ui
def test_chart_type_conversion_keeps_axes(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        failures, console = open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        _add_chart(authed_page)
        _wait_chart(authed_page, api_client, auth_token, presentation_id, "bar")

        _convert_chart_type(authed_page, "Линейная")
        data = _wait_chart(authed_page, api_client, auth_token, presentation_id, "line")

        scales = data["chartOptions"]["scales"]
        assert scales["x"]["display"] is True, f"Ось X скрыта после конверсии: {scales}"
        assert scales["y"]["display"] is True, f"Ось Y скрыта после конверсии: {scales}"
        labels = [label for label in data.get("dataLabels") or []]
        assert len(labels) == 7 and all(str(label).strip() for label in labels), (
            f"Подписи категорий потеряны при конверсии: {labels}"
        )

        # Тип и оси сохраняются после повторного открытия презентации.
        open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        reopened = get_presentation_json(api_client, auth_token, presentation_id)
        assert _chart_type(reopened) == "line", "Тип диаграммы не сохранился после reopen"

        assert_editor_health(authed_page, failures, console)
    finally:
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Editor. Диаграммы")
@allure.story("конверсия через круговую не теряет подписи категорий")
@pytest.mark.ui
@pytest.mark.xfail(
    strict=True,
    raises=(ChartCategoryLabelsLost, ChartConversionNotApplied),
    reason=(
        "BUG-26714-2: путь bar->pie->bar ломает диаграмму — обратная конверсия "
        "в «Гистограммы» не применяется (модалка закрывается, тип остаётся pie), "
        "а когда применяется, подписи категорий пусты и ось X показывает 0..6 "
        "(olddev 1e56658b0)"
    ),
)
def test_chart_conversion_roundtrip_keeps_category_labels(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        failures, console = open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        _add_chart(authed_page)
        _wait_chart(authed_page, api_client, auth_token, presentation_id, "bar")

        _convert_chart_type(authed_page, "Круговая")
        _wait_chart(authed_page, api_client, auth_token, presentation_id, "pie")

        data = _convert_back_to_histogram(
            authed_page, api_client, auth_token, presentation_id
        )

        labels = [str(label).strip() for label in data.get("dataLabels") or []]
        if len(labels) != 7 or not all(labels):
            raise ChartCategoryLabelsLost(
                "После конверсии pie->bar подписи категорий пусты: "
                f"{labels}; ось X теряет «Метка 1..7»"
            )

        assert_editor_health(authed_page, failures, console)
    finally:
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
