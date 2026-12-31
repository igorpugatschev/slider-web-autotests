"""Permanent normal-load and cleanup contract for an owned Editor presentation."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import parse_qs, urlparse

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


def _safe_presentation_projection(payload: dict) -> list[dict]:
    slides = payload.get("slides")
    assert isinstance(slides, list)
    projection = []
    for slide in slides:
        assert isinstance(slide, dict)
        items = slide.get("items")
        assert isinstance(items, list)
        item_projection = []
        for item in items:
            assert isinstance(item, dict)
            assert item.get("id") is not None
            assert isinstance(item.get("type"), str)
            item_projection.append(
                {"id": str(item["id"]), "type": item["type"]}
            )
        assert slide.get("id") is not None
        assert isinstance(slide.get("order"), int)
        projection.append(
            {
                "id": str(slide["id"]),
                "order": slide["order"],
                "items": item_projection,
                "item_cardinality": len(item_projection),
            }
        )
    assert len({row["id"] for row in projection}) == len(projection)
    assert len({row["order"] for row in projection}) == len(projection)
    return projection


def _safe_sha256(projection: list[dict]) -> str:
    encoded = json.dumps(
        projection,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _visible_slide_map(page: Page) -> list[dict]:
    rows = []
    for node in page.locator("div[data-id][data-order]").all():
        if not node.is_visible():
            continue
        slide_id = node.get_attribute("data-id")
        order = node.get_attribute("data-order")
        assert slide_id is not None and slide_id.isdigit()
        assert order is not None and order.isdigit()
        rows.append({"id": slide_id, "order": int(order)})
    assert len({row["id"] for row in rows}) == len(rows)
    assert len({row["order"] for row in rows}) == len(rows)
    return sorted(rows, key=lambda row: row["order"])


@allure.feature("Editor recovery load regression")
@allure.story("REC-T01/REC-T40: owned presentation normal load and cleanup")
def test_owned_presentation_loads_exact_identity_and_cleans_up(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    before_payload = get_presentation_json(api_client, auth_token, presentation_id)
    before_projection = _safe_presentation_projection(before_payload)
    before_hash = _safe_sha256(before_projection)
    browser_requests: list[dict] = []
    deleted = 0

    def record_request(request) -> None:
        path = urlparse(request.url).path
        if request.method != "POST" or path != "/api/rest_presentation":
            return
        try:
            payload = request.post_data_json
        except Exception:
            payload = None
        body = payload if isinstance(payload, dict) else {}
        browser_requests.append(
            {
                "method": request.method,
                "normalized_path": path,
                "mode": body.get("mode"),
                "owned_id_match": str(body.get("id_pres"))
                == str(presentation_id),
            }
        )

    authed_page.on("request", record_request)
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)

        parsed_url = urlparse(authed_page.url)
        assert parsed_url.path == "/dashboard/edit_pres"
        assert parse_qs(parsed_url.query) == {
            "presentation_id": [str(presentation_id)]
        }

        editor = authed_page.locator("#editorLayer")
        board = authed_page.locator(
            '#editorLayer #board[data-cur-board="current"]'
        )
        expect(editor).to_have_count(1)
        expect(editor).to_be_visible(timeout=20_000)
        expect(board).to_have_count(1)
        expect(board).to_be_visible(timeout=20_000)

        ui_slides = _visible_slide_map(authed_page)
        api_slides = [
            {"id": row["id"], "order": row["order"]}
            for row in before_projection
        ]
        assert ui_slides == api_slides

        owned_gets = [
            row
            for row in browser_requests
            if row["mode"] == "get" and row["owned_id_match"] is True
        ]
        sets = [row for row in browser_requests if row["mode"] == "set"]
        other_ids = [
            row for row in browser_requests if row["owned_id_match"] is False
        ]
        assert len(owned_gets) == 1
        assert sets == []
        assert other_ids == []
        assert browser_requests == owned_gets

        after_payload = get_presentation_json(api_client, auth_token, presentation_id)
        after_projection = _safe_presentation_projection(after_payload)
        after_hash = _safe_sha256(after_projection)
        assert after_projection == before_projection
        assert after_hash == before_hash

        allure.attach(
            json.dumps(
                {
                    "presentation_id": presentation_id,
                    "normalized_path": parsed_url.path,
                    "browser_requests": browser_requests,
                    "owned_mode_get": len(owned_gets),
                    "mode_set": len(sets),
                    "other_presentation_ids": len(other_ids),
                    "slide_projection": before_projection,
                    "slide_cardinality": len(before_projection),
                    "item_cardinality": sum(
                        row["item_cardinality"] for row in before_projection
                    ),
                    "presentation_sha256_before": before_hash,
                    "presentation_sha256_after": after_hash,
                    "editor_count": 1,
                    "board_count": 1,
                },
                sort_keys=True,
            ),
            name="recovery-load-safe-runtime-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-recovery-load-regression",
        )
        if cleanup.status == "success":
            deleted += 1
        absence_proven = presentation_is_absent(
            api_client, auth_token, presentation_id
        )
        allure.attach(
            json.dumps(
                {
                    "presentation_id": presentation_id,
                    "created": 1,
                    "deleted": deleted,
                    "residual": 0 if absence_proven else 1,
                    "absence_proven": absence_proven,
                },
                sort_keys=True,
            ),
            name="presentation-cleanup-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
        assert cleanup.status == "success"
        assert absence_proven
        assert deleted == 1


@allure.feature("Editor recovery load regression")
@allure.story("REC-T02/REC-T21: absent presentation reaches actionable error terminal")
def test_absent_presentation_reaches_actionable_error_terminal(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    absent_presentation_id = 2147483647
    assert_editor_runtime_identity(authed_page, ui_base_url)
    preflight_absence = presentation_is_absent(
        api_client, auth_token, absent_presentation_id
    )
    assert preflight_absence
    browser_requests: list[dict] = []

    def record_request(request) -> None:
        path = urlparse(request.url).path
        if request.method != "POST" or path != "/api/rest_presentation":
            return
        try:
            payload = request.post_data_json
        except Exception:
            payload = None
        body = payload if isinstance(payload, dict) else {}
        browser_requests.append(
            {
                "method": request.method,
                "normalized_path": path,
                "mode": body.get("mode"),
                "exact_absent_id_match": str(body.get("id_pres"))
                == str(absent_presentation_id),
            }
        )

    authed_page.on("request", record_request)
    try:
        open_owned_editor(authed_page, ui_base_url, absent_presentation_id)

        parsed_url = urlparse(authed_page.url)
        query = parse_qs(parsed_url.query)
        assert parsed_url.path == "/dashboard/edit_pres"
        assert len(query) == 1
        assert list(query) == ["presentation_id"]
        assert query["presentation_id"] == [str(absent_presentation_id)]

        error_id_marker = authed_page.locator("b").filter(
            has_text=re.compile(r"^ID\s+\d+\s*$")
        )
        expect(error_id_marker).to_have_count(1, timeout=20_000)
        expect(error_id_marker).to_be_visible(timeout=20_000)

        for label in ("Написать в поддержку", "Выход"):
            action = authed_page.get_by_role("button", name=label, exact=True)
            expect(action).to_have_count(1)
            expect(action).to_be_visible(timeout=10_000)
            expect(action).to_be_enabled(timeout=10_000)
            action.click(trial=True)

        items = authed_page.locator("#editorLayer #item_parent")
        expect(items).to_have_count(0)

        absent_gets = [
            row
            for row in browser_requests
            if row["mode"] == "get"
            and row["exact_absent_id_match"] is True
        ]
        sets = [row for row in browser_requests if row["mode"] == "set"]
        other_ids = [
            row
            for row in browser_requests
            if row["exact_absent_id_match"] is False
        ]
        retries = max(0, len(absent_gets) - 1)
        assert len(absent_gets) == 1
        assert sets == []
        assert other_ids == []
        assert retries == 0
        assert browser_requests == absent_gets

        allure.attach(
            json.dumps(
                {
                    "classification": "ABSENT_PRESENTATION_ERROR_TERMINAL",
                    "normalized_path": parsed_url.path,
                    "query_cardinality": len(query),
                    "route_absent_id_match": True,
                    "browser_requests": browser_requests,
                    "mode_get": len(absent_gets),
                    "mode_set": len(sets),
                    "other_ids": len(other_ids),
                    "retries": retries,
                    "error_id_marker_count": 1,
                    "support_action_count": 1,
                    "exit_action_count": 1,
                    "editor_item_count": 0,
                },
                sort_keys=True,
            ),
            name="recovery-absent-safe-runtime-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        postflight_absence = presentation_is_absent(
            api_client, auth_token, absent_presentation_id
        )
        allure.attach(
            json.dumps(
                {
                    "preflight_absence": preflight_absence,
                    "postflight_absence": postflight_absence,
                    "created": 0,
                    "deleted": 0,
                    "delete_attempts": 0,
                    "residual": 0,
                },
                sort_keys=True,
            ),
            name="absent-presentation-lifecycle-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
        assert postflight_absence
