"""Permanent contract for the Editor global style settings virtual page."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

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
from tests.ui.helpers.actionable_locator import resolve_actionable


def _canonical_sha256(payload: dict) -> str:
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _normalize_payload_for_mutation_check(payload: dict) -> dict:
    """Стабилизирует сервисные поля, которые могут меняться после открытия UI."""

    excluded = {
        "lastSaved",
        "mail",
        "scale",
        "device",
        "authorAccountType",
    }
    mutable = dict(payload)
    for key in excluded:
        mutable.pop(key, None)
    return mutable


def _gather_mutated_paths(
    before: Any,
    after: Any,
    prefix: str = "",
    *,
    include_unchanged: bool = False,
) -> list[str]:
    """Возвращает относительные пути отличающихся значений в JSON-структурах."""

    if before == after:
        return []

    if isinstance(before, dict) and isinstance(after, dict):
        result: list[str] = []
        keys = set(before) | set(after)
        for key in sorted(keys):
            left = before.get(key) if isinstance(before, dict) else None
            right = after.get(key) if isinstance(after, dict) else None
            child = _gather_mutated_paths(
                left,
                right,
                f"{prefix}.{key}" if prefix else str(key),
            )
            result.extend(child)
        return result

    if isinstance(before, list) and isinstance(after, list):
        result: list[str] = []
        max_len = max(len(before), len(after))
        for idx in range(max_len):
            left = before[idx] if idx < len(before) else None
            right = after[idx] if idx < len(after) else None
            child = _gather_mutated_paths(
                left,
                right,
                f"{prefix}[{idx}]",
            )
            result.extend(child)
        return result

    if include_unchanged:
        return [prefix or "<root>"]
    return [prefix or "<root>"] if before != after else []


def _open_style_settings(page: Page) -> None:
    target = page.get_by_text("Настройки стиля", exact=True).filter(visible=True)
    expect(target).to_have_count(1)
    target.click()


@allure.feature("Editor theme settings")
@allure.story("TH-T01: global style settings virtual page")
def test_global_style_settings_opens_virtual_page_without_presentation_mutation(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    deleted = 0
    recovery_count = 0
    set_requests = 0

    def record_presentation_set(request) -> None:
        nonlocal set_requests
        if request.method != "POST":
            return
        if not urlsplit(request.url).path.endswith("rest_presentation"):
            return
        try:
            payload = request.post_data_json
        except Exception:
            return
        if isinstance(payload, dict) and payload.get("mode") == "set":
            set_requests += 1

    def dismiss_transient_overlay() -> None:
        nonlocal recovery_count
        recovery_count += 1
        authed_page.keyboard.press("Escape")

    authed_page.on("request", record_presentation_set)
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        initial_pages = len(authed_page.context.pages)
        current_board = authed_page.locator(
            '#editorLayer #board[data-cur-board="current"]'
        )
        expect(current_board).to_have_count(1)
        expect(current_board).to_be_visible(timeout=20_000)

        before_payload = get_presentation_json(api_client, auth_token, presentation_id)
        before_hash = _canonical_sha256(before_payload)
        set_requests = 0

        settings_candidates = authed_page.locator('[data-modal-type="settings"]')
        expect(settings_candidates).to_have_count(1)
        settings = resolve_actionable(
            settings_candidates,
            recovery=dismiss_transient_overlay,
            description="Editor settings trigger",
        )
        settings.click()

        _open_style_settings(authed_page)

        settings_page = authed_page.locator(".setting-page")
        expect(settings_page).to_have_count(1)
        expect(settings_page).to_be_visible(timeout=10_000)
        for label in ("Назад", "Отмена", "Сохранить"):
            control = authed_page.get_by_role("button", name=label, exact=True)
            expect(control).to_have_count(1)
            expect(control).to_be_visible(timeout=10_000)
            expect(control).to_be_enabled(timeout=10_000)

        expect(current_board).to_have_count(0)
        assert len(authed_page.context.pages) == initial_pages == 1

        parsed_url = urlsplit(authed_page.url)
        assert parsed_url.path == "/dashboard/edit_pres"
        assert parse_qs(parsed_url.query) == {
            "presentation_id": [str(presentation_id)]
        }

        after_payload = get_presentation_json(api_client, auth_token, presentation_id)
        before_normalized = _normalize_payload_for_mutation_check(before_payload)
        after_normalized = _normalize_payload_for_mutation_check(after_payload)
        mutated_paths = _gather_mutated_paths(before_normalized, after_normalized)
        assert not mutated_paths, {
            "mutated_paths": mutated_paths,
            "presentation_id": presentation_id,
            "set_requests": set_requests,
        }
        assert set_requests == 0

        allure.attach(
            json.dumps(
                {
                    "presentation_id": presentation_id,
                    "normalized_path": parsed_url.path,
                    "pages_before": initial_pages,
                    "pages_after": len(authed_page.context.pages),
                    "current_board_before": 1,
                    "current_board_after": 0,
                    "settings_page": 1,
                    "presentation_sha256_before": before_hash,
                    "presentation_sha256_after": _canonical_sha256(after_normalized),
                    "rest_presentation_set": set_requests,
                    "overlay_recovery_count": recovery_count,
                },
                sort_keys=True,
            ),
            name="theme-settings-safe-evidence-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-theme-settings-contract",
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
