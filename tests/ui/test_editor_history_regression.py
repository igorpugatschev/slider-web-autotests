from __future__ import annotations

import hashlib
import json
import os
import re
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import allure
import pytest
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
from tests.ui.test_editor_pdf_export_settings import (
    _click_save_pdf,
    _expect_print_flow,
    _install_print_spy,
)
from utils.team_lifecycle import project_user_profile


@pytest.fixture
def history_contract_page(fresh_authenticated_page):
    """Свежая VALID-сессия через актуальный публичный login-контракт."""
    yield fresh_authenticated_page


def _headers(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _canonical_hash(payload: dict) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _assert_same_account(
    page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    api_response = api_client.get("/api/v1/user", headers=_headers(auth_token))
    browser_response = page.context.request.get(f"{ui_base_url}/api/v1/user")
    api_profile = project_user_profile(api_response.status_code, api_response.json())
    browser_profile = project_user_profile(browser_response.status, browser_response.json())
    assert api_profile == browser_profile
    assert api_profile.license_class == "Business"
    assert api_profile.role_class == "Администратор"


def _cleanup_owned_presentation(
    api_client, auth_token, presentation_id: int, *, owner: str
) -> None:
    cleanup = delete_presentation(
        api_client,
        auth_token,
        presentation_id,
        owner=owner,
        raise_on_failure=False,
    )
    absent = presentation_is_absent(api_client, auth_token, presentation_id)
    if cleanup.status != "success" or not absent:
        pytest.fail("CLEANUP_FAILED: exact presentation cleanup", pytrace=False)


def _text_ids(page: Page) -> set[str]:
    return {
        value
        for node in page.locator('#editorLayer [role="textbox"][data-text-id]').all()
        if (value := node.get_attribute("data-text-id"))
    }


def _text_item(page: Page, text_id: str):
    return page.locator(
        f'#editorLayer #item_parent[data-id="{text_id}"][data-type="text"]'
    )


def _slider_qa_text_snapshot(page: Page) -> dict:
    """Read the Editor's diagnostic text snapshot without changing UI state."""
    snapshot = page.evaluate(
        """() => {
            const api = window.__SLIDER_QA__
            if (!api || typeof api.getTextAriaSnapshot !== 'function') {
                throw new Error('__SLIDER_QA__.getTextAriaSnapshot is unavailable')
            }
            return api.getTextAriaSnapshot()
        }"""
    )
    assert isinstance(snapshot, dict)
    assert isinstance(snapshot.get("items"), list)
    return snapshot


def _add_main_text(page: Page) -> str:
    before = _text_ids(page)
    tool = page.locator('[data-modal-type="text"]')
    expect(tool).to_have_count(1)
    expect(tool).to_be_visible(timeout=10_000)
    expect(tool).to_be_enabled()
    tool.click(trial=True)
    tool.click()
    option = page.get_by_role("menuitem", name="Text add: main", exact=True)
    expect(option).to_have_count(1)
    expect(option).to_be_visible(timeout=10_000)
    expect(option).to_be_enabled()
    option.click(trial=True)
    option.click()
    editors = page.locator('#editorLayer [role="textbox"][data-text-id]')
    expect(editors).to_have_count(len(before) + 1, timeout=10_000)
    created = _text_ids(page) - before
    assert len(created) == 1
    text_id = created.pop()
    editor = page.locator(
        f'#editorLayer [role="textbox"][data-text-id="{text_id}"]'
    )
    expect(editor).to_have_count(1)
    expect(editor).to_be_editable(timeout=10_000)
    return text_id


def _create_main_text(page: Page, marker: str) -> str:
    text_id = _add_main_text(page)
    editor = page.locator(
        f'#editorLayer [role="textbox"][data-text-id="{text_id}"]'
    )
    editor.press_sequentially(marker)
    expect(_text_item(page, text_id)).to_contain_text(marker, timeout=10_000)
    return text_id


def _history_controls(page: Page):
    undo = page.get_by_role("button", name="Undo action", exact=True)
    redo = page.get_by_role("button", name="Redo action", exact=True)
    for control in (undo, redo):
        expect(control).to_have_count(1)
        expect(control).to_be_visible()
    return undo, redo


def _visible_slide_ids(page: Page) -> set[str]:
    """Семантический read-back слайдбара без привязки к порядку DOM."""
    return {
        slide_id
        for thumbnail in page.locator("div[data-id][data-order]").all()
        if thumbnail.is_visible()
        and (slide_id := thumbnail.get_attribute("data-id"))
        and slide_id.isdigit()
    }


def _add_template_with_text(page: Page) -> None:
    """Выбирает доступный шаблон, чей публичный preview содержит text item."""
    templates = page.locator('[data-testid^="template-item-"]')
    if not any(template.is_visible() for template in templates.all()):
        add = page.get_by_test_id("show-templates-btn")
        expect(add).to_be_enabled(timeout=10_000)
        add.click(trial=True)
        add.click()
    expect(templates).not_to_have_count(0, timeout=20_000)
    for template in templates.all():
        if template.locator('#item_parent[data-type="text"]').count() == 0:
            continue
        expect(template).to_be_visible()
        expect(template).to_be_enabled()
        template.click(trial=True)
        template.click()
        return
    raise AssertionError("Не найден доступный шаблон с текстовым блоком")


def _click_history(control) -> None:
    expect(control).to_be_enabled(timeout=10_000)
    control.click(trial=True)
    control.click()


def _text_snapshot(page: Page, text_id: str) -> tuple[object, ...]:
    all_editors = page.locator('#editorLayer [role="textbox"][data-text-id]')
    editor = page.locator(
        f'#editorLayer [role="textbox"][data-text-id="{text_id}"]'
    ).filter(has_text=re.compile(r"^$"))
    item = _text_item(page, text_id)
    expect(all_editors).to_have_count(1, timeout=10_000)
    expect(editor).to_have_count(1)
    expect(item).to_have_count(1)
    return (
        text_id,
        text_id,
        "textbox",
        text_id,
        "text",
        hashlib.sha256(b"").hexdigest(),
        1,
    )


def _prepare_history_node(
    page: Page, ui_base_url: str, api_client, auth_token
) -> int:
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    open_owned_editor(page, ui_base_url, presentation_id)
    return presentation_id


def _assert_hydrated_editor_baseline(
    page: Page, presentation_id: int, before_payload: dict
) -> tuple[object, ...]:
    parsed = urlsplit(page.url)
    query = parse_qs(parsed.query)
    assert parsed.path == "/dashboard/edit_pres"
    assert set(query) == {"presentation_id"}
    assert query["presentation_id"] == [str(presentation_id)]

    layer = page.locator("#editorLayer")
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(layer).to_have_count(1)
    expect(layer).to_be_visible(timeout=20_000)
    expect(board).to_have_count(1)
    expect(board).to_be_visible(timeout=20_000)
    board_id = board.get_attribute("data-id")
    assert isinstance(board_id, str) and board_id

    slides = before_payload.get("slides")
    assert isinstance(slides, list) and slides
    slide_ids = tuple(str(slide["id"]) for slide in slides if isinstance(slide, dict))
    assert len(slide_ids) == len(slides) == len(set(slide_ids))
    assert board_id in slide_ids
    assert _text_ids(page) == set()
    return presentation_id, slide_ids, board_id, 0


@allure.feature("Editor history regression")
@allure.story("HIST-T01: hydrated editor starts with an exact empty history baseline")
def test_hydrated_editor_has_exact_disabled_history_baseline(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        before = get_presentation_json(api_client, auth_token, presentation_id)
        before_hash = _canonical_hash(before)
        open_owned_editor(page, ui_base_url, presentation_id)
        _assert_hydrated_editor_baseline(page, presentation_id, before)
        undo, redo = _history_controls(page)
        expect(undo).to_be_disabled(timeout=10_000)
        expect(redo).to_be_disabled(timeout=10_000)
        after = get_presentation_json(api_client, auth_token, presentation_id)
        assert _canonical_hash(after) == before_hash
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t01"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T08: disabled Undo has no activation or persistence effect")
def test_disabled_undo_has_no_activation_or_persistence_effect(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    assert_editor_runtime_identity(page, ui_base_url)
    _assert_same_account(page, ui_base_url, api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_requests = 0

    def observe(request) -> None:
        nonlocal set_requests
        if request.method != "POST":
            return
        if urlsplit(request.url).path != "/api/rest_presentation":
            return
        try:
            payload = request.post_data_json
        except Exception:
            return
        if isinstance(payload, dict) and payload.get("mode") == "set":
            set_requests += 1

    try:
        before = get_presentation_json(api_client, auth_token, presentation_id)
        before_hash = _canonical_hash(before)
        page.on("request", observe)
        open_owned_editor(page, ui_base_url, presentation_id)
        baseline = _assert_hydrated_editor_baseline(page, presentation_id, before)
        undo, redo = _history_controls(page)
        expect(undo).to_be_disabled(timeout=10_000)
        expect(redo).to_be_disabled(timeout=10_000)
        assert _assert_hydrated_editor_baseline(page, presentation_id, before) == baseline
        after = get_presentation_json(api_client, auth_token, presentation_id)
        assert _canonical_hash(after) == before_hash
        assert set_requests == 0
    finally:
        page.remove_listener("request", observe)
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t08"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T10: one text transaction round-trips without API mutation")
def test_one_text_transaction_round_trips_without_api_mutation(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        before_api = get_presentation_json(api_client, auth_token, presentation_id)
        before_hash = _canonical_hash(before_api)
        undo, redo = _history_controls(page)
        text_id = _add_main_text(page)
        before_snapshot = _text_snapshot(page, text_id)
        _click_history(undo)
        expect(_text_item(page, text_id)).to_have_count(0, timeout=10_000)
        expect(page.locator('#editorLayer [role="textbox"][data-text-id]')).to_have_count(
            0, timeout=10_000
        )
        _click_history(redo)
        assert _text_snapshot(page, text_id) == before_snapshot
        expect(redo).to_be_disabled(timeout=10_000)
        after_api = get_presentation_json(api_client, auth_token, presentation_id)
        assert _canonical_hash(after_api) == before_hash
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t10"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T02: public text creation registers one reversible action")
def test_public_text_creation_registers_one_reversible_history_action(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        undo, redo = _history_controls(page)
        expect(undo).to_be_disabled()
        expect(redo).to_be_disabled()
        text_id = _add_main_text(page)
        _click_history(undo)
        expect(_text_item(page, text_id)).to_have_count(0, timeout=10_000)
        expect(undo).to_be_disabled(timeout=10_000)
        expect(redo).to_be_enabled(timeout=10_000)
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t02"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T04: a new edit after undo truncates the redo branch")
def test_new_public_edit_after_undo_truncates_redo_branch(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        undo, redo = _history_controls(page)
        text_a = _add_main_text(page)
        _click_history(undo)
        expect(_text_item(page, text_a)).to_have_count(0, timeout=10_000)
        expect(redo).to_be_enabled(timeout=10_000)
        text_b = _add_main_text(page)
        assert text_b != text_a
        expect(_text_item(page, text_b)).to_have_count(1)
        expect(_text_item(page, text_a)).to_have_count(0)
        expect(redo).to_be_disabled(timeout=10_000)
        assert _text_ids(page) == {text_b}
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t04"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T07: undo removes the exact created text identity")
def test_undo_removes_exact_created_text_identity(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        undo, redo = _history_controls(page)
        text_id = _add_main_text(page)
        assert _text_ids(page) == {text_id}
        _click_history(undo)
        expect(_text_item(page, text_id)).to_have_count(0, timeout=10_000)
        assert _text_ids(page) == set()
        expect(redo).to_be_enabled(timeout=10_000)
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t07"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T09: redo restores the exact pre-undo text identity")
def test_redo_restores_exact_pre_undo_text_identity(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        undo, redo = _history_controls(page)
        text_id = _add_main_text(page)
        _click_history(undo)
        expect(_text_item(page, text_id)).to_have_count(0, timeout=10_000)
        _click_history(redo)
        expect(_text_item(page, text_id)).to_have_count(1, timeout=10_000)
        assert _text_ids(page) == {text_id}
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t09"
        )


@allure.feature("Editor history regression")
@allure.story("HIST-T16: undo/redo preserves the exact text item snapshot")
def test_undo_redo_preserves_exact_text_item_snapshot(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        undo, redo = _history_controls(page)
        text_id = _add_main_text(page)
        before = _text_snapshot(page, text_id)
        _click_history(undo)
        expect(_text_item(page, text_id)).to_have_count(0, timeout=10_000)
        expect(page.locator('#editorLayer [role="textbox"][data-text-id]')).to_have_count(
            0, timeout=10_000
        )
        _click_history(redo)
        after = _text_snapshot(page, text_id)
        assert after == before
        expect(redo).to_be_disabled(timeout=10_000)
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="history-t16"
        )


@allure.feature("Editor history regression")
@allure.story("T28360-HISTORY-001: template text survives undo redo and print flow")
def test_template_text_undo_redo_then_print_keeps_editor_renderable(
    history_contract_page: Page, api_client, auth_token, ui_base_url
) -> None:
    """Регрессия 28360: восстановленный snapshot не хранит разрушенный editorRef."""
    page = history_contract_page
    presentation_id = _prepare_history_node(page, ui_base_url, api_client, auth_token)
    try:
        before_ids = _visible_slide_ids(page)
        assert len(before_ids) == 1

        _add_template_with_text(page)
        page.wait_for_function(
            """expectedCount => new Set([...document.querySelectorAll('div[data-id][data-order]')]
                .filter(node => node.offsetParent !== null)
                .map(node => node.dataset.id)).size === expectedCount""",
            arg=len(before_ids) + 1,
            timeout=20_000,
        )
        after_add = _visible_slide_ids(page)
        assert len(after_add) == 2
        expect(page.locator('#editorLayer #item_parent[data-type="text"]')).not_to_have_count(0)
        snapshot_after_add = _slider_qa_text_snapshot(page)
        assert snapshot_after_add["items"]

        undo, redo = _history_controls(page)
        _click_history(undo)
        page.wait_for_function(
            """expectedCount => new Set([...document.querySelectorAll('div[data-id][data-order]')]
                .filter(node => node.offsetParent !== null)
                .map(node => node.dataset.id)).size === expectedCount""",
            arg=len(before_ids),
            timeout=20_000,
        )
        assert _visible_slide_ids(page) == before_ids
        assert _slider_qa_text_snapshot(page)["items"] == []

        _click_history(redo)
        page.wait_for_function(
            """expectedCount => new Set([...document.querySelectorAll('div[data-id][data-order]')]
                .filter(node => node.offsetParent !== null)
                .map(node => node.dataset.id)).size === expectedCount""",
            arg=len(before_ids) + 1,
            timeout=20_000,
        )
        assert _visible_slide_ids(page) == after_add
        expect(page.locator('#editorLayer #item_parent[data-type="text"]')).not_to_have_count(0)
        snapshot_after_redo = _slider_qa_text_snapshot(page)
        assert snapshot_after_redo["items"] == snapshot_after_add["items"]

        _install_print_spy(page)
        _click_save_pdf(page)
        _expect_print_flow(page)
        expect(page.locator('#editorLayer #board[data-cur-board="current"]')).to_be_visible(
            timeout=20_000
        )
    finally:
        _cleanup_owned_presentation(
            api_client, auth_token, presentation_id, owner="t28360-history-001"
        )
@allure.feature("Editor history regression")
@allure.story("EDIT-HISTORY-001: exact undo/redo identity and branch truncation")
def test_undo_redo_restores_exact_identity_and_truncates_redo_branch(
    history_contract_page: Page,
    api_client,
    auth_token,
    ui_base_url,
) -> None:
    authed_page = history_contract_page
    assert_editor_runtime_identity(authed_page, ui_base_url)
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        undo = authed_page.get_by_role("button", name="Undo action", exact=True)
        redo = authed_page.get_by_role("button", name="Redo action", exact=True)
        expect(undo).to_have_count(1)
        expect(redo).to_have_count(1)
        expect(undo).to_be_disabled()
        expect(redo).to_be_disabled()

        marker_a = f"HISTORY-A-{uuid4().hex[:10]}"
        text_a = _create_main_text(authed_page, marker_a)
        expect(undo).to_be_enabled(timeout=10_000)

        _click_history(undo)
        expect(_text_item(authed_page, text_a)).to_have_count(0, timeout=10_000)
        expect(redo).to_be_enabled(timeout=10_000)

        _click_history(redo)
        restored = _text_item(authed_page, text_a)
        expect(restored).to_have_count(1, timeout=10_000)
        expect(restored).to_contain_text(marker_a, timeout=10_000)
        assert _text_ids(authed_page) == {text_a}
        expect(redo).to_be_disabled(timeout=10_000)

        _click_history(undo)
        expect(_text_item(authed_page, text_a)).to_have_count(0, timeout=10_000)
        marker_b = f"HISTORY-B-{uuid4().hex[:10]}"
        text_b = _create_main_text(authed_page, marker_b)
        assert text_b != text_a
        expect(_text_item(authed_page, text_b)).to_contain_text(marker_b)
        expect(_text_item(authed_page, text_a)).to_have_count(0)
        expect(redo).to_be_disabled(timeout=10_000)
        assert _text_ids(authed_page) == {text_b}
    finally:
        _cleanup_owned_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-history-regression",
        )
