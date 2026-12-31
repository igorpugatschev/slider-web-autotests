"""Public no-mutation contract for the Editor table picker."""

from __future__ import annotations

import json
import math
from urllib.parse import urlparse

import allure
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)
from tests.ui.editor_tables_helpers import TABLE_PICKER_CELL_SELECTOR


TABLE_ITEM_SELECTOR = '#editorLayer #item_parent[data-type="table"]'


def _slide_item_projection(payload: dict) -> tuple[tuple, ...]:
    projection = []
    for slide in payload.get("slides", []):
        if not isinstance(slide, dict):
            continue
        items = tuple(
            (
                str(item.get("id")),
                item.get("type"),
                item.get("order"),
                str(item.get("parentId")) if item.get("parentId") is not None else None,
            )
            for item in slide.get("items", [])
            if isinstance(item, dict)
        )
        projection.append((str(slide.get("id")), slide.get("order"), items))
    return tuple(
        sorted(projection, key=lambda row: (row[1] is None, row[1], row[0]))
    )


def _table_item_count(payload: dict) -> int:
    return sum(
        1
        for slide in payload.get("slides", [])
        if isinstance(slide, dict)
        for item in slide.get("items", [])
        if isinstance(item, dict) and item.get("type") == "table"
    )


def _picker_grid_shape(cell_nodes: list) -> tuple[int, int]:
    x_positions: set[float] = set()
    y_positions: set[float] = set()
    for cell in cell_nodes:
        expect(cell).to_be_visible(timeout=10_000)
        box = cell.bounding_box()
        assert box is not None
        assert all(
            math.isfinite(box[key]) for key in ("x", "y", "width", "height")
        )
        assert box["width"] > 0 and box["height"] > 0
        x_positions.add(round(box["x"], 2))
        y_positions.add(round(box["y"], 2))
    return len(y_positions), len(x_positions)


@allure.feature("Editor table picker contract")
@allure.story("TBL-T01: public table action opens one picker without mutation")
def test_table_content_action_opens_one_picker_without_mutation(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    allure.attach(
        str(presentation_id),
        name="owned-presentation-id",
        attachment_type=allure.attachment_type.TEXT,
    )
    set_requests: list[str] = []
    deleted = 0

    def record_request(request) -> None:
        if request.method != "POST":
            return
        if not urlparse(request.url).path.endswith("rest_presentation"):
            return
        try:
            payload = request.post_data_json
        except Exception:
            return
        if isinstance(payload, dict) and payload.get("mode") == "set":
            set_requests.append("set")

    authed_page.on("request", record_request)
    try:
        before_payload = get_presentation_json(api_client, auth_token, presentation_id)
        before_projection = _slide_item_projection(before_payload)
        assert before_projection
        assert _table_item_count(before_payload) == 0

        open_owned_editor(authed_page, ui_base_url, presentation_id)
        board = authed_page.locator("#editorLayer #board")
        tables = authed_page.locator(TABLE_ITEM_SELECTOR)
        expect(board).to_have_count(1)
        expect(board).to_be_visible(timeout=20_000)
        expect(board).to_be_enabled(timeout=10_000)
        expect(tables).to_have_count(0)

        trigger = authed_page.locator('[data-modal-type="table"]')
        expect(trigger).to_have_count(1)
        expect(trigger).to_be_visible(timeout=10_000)
        expect(trigger).to_be_enabled(timeout=10_000)
        trigger.click(trial=True)
        trigger.click()

        picker_cells = authed_page.locator(TABLE_PICKER_CELL_SELECTOR)
        expect(picker_cells).to_have_count(100, timeout=10_000)
        cell_nodes = picker_cells.all()
        assert len(cell_nodes) == 100
        assert _picker_grid_shape(cell_nodes) == (10, 10)
        expect(board).to_be_visible(timeout=10_000)
        expect(tables).to_have_count(0)
        assert set_requests == []

        board.click(trial=True)
        board.click()
        for cell in cell_nodes:
            expect(cell).to_be_hidden(timeout=10_000)
        expect(board).to_be_visible(timeout=10_000)
        expect(tables).to_have_count(0)

        after_payload = get_presentation_json(api_client, auth_token, presentation_id)
        assert _slide_item_projection(after_payload) == before_projection
        assert _table_item_count(after_payload) == 0
        assert set_requests == []
        allure.attach(
            json.dumps(
                {
                    "picker_cells": 100,
                    "picker_rows": 10,
                    "picker_columns": 10,
                    "table_items": 0,
                    "rest_presentation_set": 0,
                },
                sort_keys=True,
            ),
            name="table-picker-evidence-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-table-picker-contract",
        )
        assert cleanup.status == "success"
        deleted += 1
        absence_proven = presentation_is_absent(
            api_client, auth_token, presentation_id
        )
        assert absence_proven
        assert deleted == 1
        allure.attach(
            json.dumps(
                {
                    "presentation_id": presentation_id,
                    "created": 1,
                    "deleted": deleted,
                    "residual": 0,
                    "absence_proven": absence_proven,
                },
                sort_keys=True,
            ),
            name="presentation-cleanup-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
