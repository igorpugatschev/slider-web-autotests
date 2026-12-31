"""Stage-delta контракты task-owned карточек презентаций Dashboard."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
import re
import uuid
from urllib.parse import parse_qs, urlsplit

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import presentation_is_absent
from utils.team_lifecycle import project_user_profile


INVENTORY_PATH = "/api/v1/dashboard/presentation"
RENAME_PATH = "/api/v1/presentation/rename"
DUPLICATE_PATH = "/api/v1/dashboard/presentation/duplicate"
MAX_INVENTORY_PAGES = 100


@pytest.fixture
def dashboard_contract_page(fresh_authenticated_page):
    """Свежая VALID-сессия через актуальный публичный login-контракт."""
    yield fresh_authenticated_page


def _require(condition: bool, message: str) -> None:
    if not condition:
        pytest.fail(message, pytrace=False)


def _opaque(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _headers(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _assert_same_account(
    page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    api_response = api_client.get("/api/v1/user", headers=_headers(auth_token))
    browser_response = page.context.request.get(f"{ui_base_url}/api/v1/user")
    api_profile = project_user_profile(api_response.status_code, api_response.json())
    browser_profile = project_user_profile(browser_response.status, browser_response.json())
    _require(api_profile == browser_profile, "API/UI fixture identity mismatch")
    _require(api_profile.license_class == "Business", "Business fixture required")
    _require(api_profile.role_class == "Администратор", "TEAM_ADMIN fixture required")


@contextmanager
def _owned_presentation(api_client, auth_token, *, owner: str):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        yield presentation_id
    finally:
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


def _setup_title(api_client, auth_token, presentation_id: int, title: str) -> dict:
    response = api_client.post(
        RENAME_PATH,
        headers=_headers(auth_token),
        json={"id_pres": presentation_id, "title": title},
    )
    payload = response.json()
    _require(response.status_code == 200, "setup rename status mismatch")
    _require(isinstance(payload, dict) and payload.get("success") is True, "setup rename failed")
    readback = get_presentation_json(api_client, auth_token, presentation_id)
    _require(readback.get("title") == title, "setup title read-back mismatch")
    return readback


def _open_dashboard(page: Page, ui_base_url: str) -> None:
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
    _require(
        urlsplit(page.url).path == "/dashboard/presentations",
        "dashboard route did not converge",
    )


def _owned_card(page: Page, ui_base_url: str, presentation_id: int, title: str):
    image = page.get_by_role("img", name=title, exact=True)
    heading = page.get_by_role("heading", name=title, exact=True)
    link = page.get_by_role("link").filter(has=image)
    for locator in (image, heading, link):
        expect(locator).to_have_count(1, timeout=15_000)
        expect(locator).to_be_visible()
    expect(link).to_be_enabled()
    expect(link).to_have_attribute(
        "href", f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}"
    )
    return image, heading, link


def _owned_title_editor(page: Page, heading, title: str):
    heading.click(trial=True)
    heading.click()
    matches = [
        candidate
        for candidate in page.get_by_role("textbox").all()
        if candidate.input_value() == title
    ]
    _require(len(matches) == 1, "owned title textbox identity is not unique")
    editor = matches[0]
    expect(editor).to_be_visible()
    expect(editor).to_be_enabled()
    return editor


def _assert_reloaded_card(
    page: Page, ui_base_url: str, presentation_id: int, title: str
) -> None:
    page.reload(wait_until="domcontentloaded")
    _owned_card(page, ui_base_url, presentation_id, title)


def _complete_inventory(api_client, auth_token) -> tuple[frozenset[int], str]:
    headers = _headers(auth_token)
    first = api_client.get(
        INVENTORY_PATH,
        headers=headers,
        params={"page": 1, "limit": 20, "title": "my"},
    )
    payload = first.json()
    pagination = payload.get("pagination") if isinstance(payload, dict) else None
    data = payload.get("data") if isinstance(payload, dict) else None
    _require(first.status_code == 200, "inventory status mismatch")
    _require(isinstance(payload, dict) and payload.get("success") is True, "inventory failed")
    _require(isinstance(pagination, dict) and isinstance(data, list), "inventory schema mismatch")
    total_pages = pagination.get("total_pages")
    total_items = pagination.get("total_items")
    _require(
        isinstance(total_pages, int) and 0 <= total_pages <= MAX_INVENTORY_PAGES,
        "inventory page count invalid",
    )
    _require(isinstance(total_items, int) and total_items >= 0, "inventory count invalid")
    ids: list[int] = []

    def add(items: object) -> None:
        _require(isinstance(items, list), "inventory items invalid")
        for item in items:
            _require(isinstance(item, dict), "inventory item invalid")
            identity = item.get("id")
            _require(isinstance(identity, int) and identity > 0, "inventory identity invalid")
            ids.append(identity)

    add(data)
    for page_number in range(2, total_pages + 1):
        response = api_client.get(
            INVENTORY_PATH,
            headers=headers,
            params={"page": page_number, "limit": 20, "title": "my"},
        )
        continuation = response.json()
        continuation_meta = (
            continuation.get("pagination") if isinstance(continuation, dict) else None
        )
        _require(response.status_code == 200, "inventory continuation status mismatch")
        _require(
            isinstance(continuation, dict) and continuation.get("success") is True,
            "inventory continuation failed",
        )
        _require(isinstance(continuation_meta, dict), "inventory pagination missing")
        _require(
            continuation_meta.get("current_page") == page_number
            and continuation_meta.get("total_pages") == total_pages
            and continuation_meta.get("total_items") == total_items,
            "inventory pagination drift",
        )
        add(continuation.get("data"))
    _require(len(ids) == total_items, "inventory cardinality mismatch")
    _require(len(ids) == len(set(ids)), "inventory identities are not unique")
    frozen = frozenset(ids)
    return frozen, _opaque(sorted(frozen))


def _utf16_units(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _bounded_utf16(value: str, limit: int = 50) -> str:
    output: list[str] = []
    used = 0
    for character in value:
        units = _utf16_units(character)
        if used + units > limit:
            break
        output.append(character)
        used += units
    return "".join(output)


@allure.feature("Dashboard presentations")
@allure.story("DASH-PRES-T10: exact owned card opens exact editor identity")
def test_open_exact_owned_presentation_card(
    dashboard_contract_page, ui_base_url, api_client, auth_token
):
    authed_page = dashboard_contract_page
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="dashboard-contract-open-card"
    ) as presentation_id:
        title = f"qa-open-{uuid.uuid4().hex[:10]}"
        _setup_title(api_client, auth_token, presentation_id, title)
        _open_dashboard(authed_page, ui_base_url)
        _, _, link = _owned_card(
            authed_page, ui_base_url, presentation_id, title
        )
        link.click(trial=True)
        link.click()
        authed_page.wait_for_url(
            re.compile(r".*/dashboard/edit_pres(?:\?.*)?$"), timeout=20_000
        )
        parsed = urlsplit(authed_page.url)
        query = parse_qs(parsed.query)
        _require(parsed.path == "/dashboard/edit_pres", "editor path mismatch")
        _require(set(query) == {"presentation_id"}, "editor query fields mismatch")
        _require(
            query["presentation_id"] == [str(presentation_id)],
            "editor presentation identity mismatch",
        )
        after = get_presentation_json(api_client, auth_token, presentation_id)
        _require(after.get("title") == title, "opened presentation read-back mismatch")


@allure.feature("Dashboard presentations")
@allure.story("DASH-PRES-T12: Escape cancels owned card rename")
def test_escape_cancels_owned_card_rename_without_persistence(
    dashboard_contract_page, ui_base_url, api_client, auth_token
):
    authed_page = dashboard_contract_page
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="dashboard-contract-escape-cancel"
    ) as presentation_id:
        title = f"qa-escape-{uuid.uuid4().hex[:10]}"
        draft = f"qa-draft-{uuid.uuid4().hex[:10]}"
        before = _setup_title(api_client, auth_token, presentation_id, title)
        rename_requests = 0

        def observe(request) -> None:
            nonlocal rename_requests
            if (
                request.method == "POST"
                and urlsplit(request.url).path == RENAME_PATH
            ):
                rename_requests += 1

        authed_page.on("request", observe)
        try:
            _open_dashboard(authed_page, ui_base_url)
            _, heading, _ = _owned_card(
                authed_page, ui_base_url, presentation_id, title
            )
            editor = _owned_title_editor(authed_page, heading, title)
            editor.fill(draft)
            editor.press("Escape")
            expect(authed_page.get_by_role("heading", name=title, exact=True)).to_be_visible()
            expect(authed_page.get_by_role("heading", name=draft, exact=True)).to_have_count(0)
            _require(rename_requests == 0, "Escape emitted rename request")
            after = get_presentation_json(api_client, auth_token, presentation_id)
            _require(_opaque(after) == _opaque(before), "Escape mutated API model")
            _assert_reloaded_card(
                authed_page, ui_base_url, presentation_id, title
            )
        finally:
            authed_page.remove_listener("request", observe)


@allure.feature("Dashboard presentations")
@allure.story("DASH-PRES-T13: whitespace blur restores owned card")
def test_whitespace_blur_restores_owned_card_without_rename(
    dashboard_contract_page, ui_base_url, api_client, auth_token
):
    authed_page = dashboard_contract_page
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="dashboard-contract-whitespace-blur"
    ) as presentation_id:
        title = f"qa-blur-{uuid.uuid4().hex[:10]}"
        before = _setup_title(api_client, auth_token, presentation_id, title)
        rename_requests = 0

        def observe(request) -> None:
            nonlocal rename_requests
            if (
                request.method == "POST"
                and urlsplit(request.url).path == RENAME_PATH
            ):
                rename_requests += 1

        authed_page.on("request", observe)
        try:
            _open_dashboard(authed_page, ui_base_url)
            _, heading, _ = _owned_card(
                authed_page, ui_base_url, presentation_id, title
            )
            editor = _owned_title_editor(authed_page, heading, title)
            editor.fill("   ")
            editor.press("Tab")
            expect(authed_page.get_by_role("heading", name=title, exact=True)).to_be_visible()
            _require(rename_requests == 0, "whitespace blur emitted rename request")
            after = get_presentation_json(api_client, auth_token, presentation_id)
            _require(_opaque(after) == _opaque(before), "whitespace blur mutated API model")
            _assert_reloaded_card(
                authed_page, ui_base_url, presentation_id, title
            )
        finally:
            authed_page.remove_listener("request", observe)


@allure.feature("Dashboard presentations")
@allure.story("DASH-PRES-T14: UTF-16 title boundaries cancel without rename")
def test_utf16_title_boundaries_cancel_without_rename(
    dashboard_contract_page, ui_base_url, api_client, auth_token
):
    authed_page = dashboard_contract_page
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    with _owned_presentation(
        api_client, auth_token, owner="dashboard-contract-utf16-cancel"
    ) as presentation_id:
        title = f"qa-utf16-{uuid.uuid4().hex[:10]}"
        before = _setup_title(api_client, auth_token, presentation_id, title)
        rename_requests = 0

        def observe(request) -> None:
            nonlocal rename_requests
            if (
                request.method == "POST"
                and urlsplit(request.url).path == RENAME_PATH
            ):
                rename_requests += 1

        datasets = (
            "A" * 49,
            "B" * 50,
            "C" * 51,
            "D" * 48 + chr(0x1F600) + "Z",
            "E" * 48 + "e" + chr(0x0301) + "Z",
        )
        authed_page.on("request", observe)
        try:
            _open_dashboard(authed_page, ui_base_url)
            _, heading, _ = _owned_card(
                authed_page, ui_base_url, presentation_id, title
            )
            for candidate in datasets:
                editor = _owned_title_editor(authed_page, heading, title)
                expect(editor).to_have_attribute("maxlength", "50")
                editor.clear()
                editor.press_sequentially(candidate)
                actual = editor.input_value()
                expected = _bounded_utf16(candidate)
                _require(_opaque(actual) == _opaque(expected), "UTF-16 input hash mismatch")
                _require(
                    _utf16_units(actual) == _utf16_units(expected),
                    "UTF-16 input unit mismatch",
                )
                editor.press("Escape")
                expect(heading).to_be_visible()
            _require(rename_requests == 0, "UTF-16 cancel emitted rename request")
            after = get_presentation_json(api_client, auth_token, presentation_id)
            _require(_opaque(after) == _opaque(before), "UTF-16 cycles mutated API model")
            _assert_reloaded_card(
                authed_page, ui_base_url, presentation_id, title
            )
        finally:
            authed_page.remove_listener("request", observe)


@allure.feature("Dashboard presentations")
@allure.story("DASH-PRES-T16: duplicate has exact identity and inventory delta")
def test_owned_presentation_duplicate_has_exact_identity_and_inventory_delta(
    dashboard_contract_page, ui_base_url, api_client, auth_token
):
    authed_page = dashboard_contract_page
    _assert_same_account(authed_page, ui_base_url, api_client, auth_token)
    source_id = create_disposable_presentation(api_client, auth_token)
    cleanup_targets: list[tuple[str, int]] = [("source", source_id)]
    try:
        source_before = get_presentation_json(api_client, auth_token, source_id)
        source_hash = _opaque(source_before)
        pre_one, pre_hash_one = _complete_inventory(api_client, auth_token)
        pre_two, pre_hash_two = _complete_inventory(api_client, auth_token)
        _require(pre_hash_one == pre_hash_two and pre_one == pre_two, "pre-inventory drift")
        _require(source_id in pre_one, "owned source absent from inventory")

        response = api_client.post(
            DUPLICATE_PATH,
            headers=_headers(auth_token),
            json={"id_pres": source_id},
        )
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        duplicate_id = data.get("id") if isinstance(data, dict) else None
        _require(response.status_code == 200, "duplicate status mismatch")
        _require(isinstance(payload, dict) and payload.get("success") is True, "duplicate failed")
        _require(
            isinstance(duplicate_id, int)
            and duplicate_id > 0
            and duplicate_id != source_id,
            "duplicate identity invalid",
        )
        cleanup_targets.insert(0, ("duplicate", duplicate_id))
        get_presentation_json(api_client, auth_token, duplicate_id)
        source_after = get_presentation_json(api_client, auth_token, source_id)
        _require(_opaque(source_after) == source_hash, "duplicate mutated source")

        post_one, post_hash_one = _complete_inventory(api_client, auth_token)
        post_two, post_hash_two = _complete_inventory(api_client, auth_token)
        _require(post_hash_one == post_hash_two and post_one == post_two, "post-inventory drift")
        _require(post_one == pre_one | {duplicate_id}, "duplicate inventory delta is not +1")
        _require(
            source_id in post_one and duplicate_id in post_one,
            "source/duplicate identities are not stable",
        )
    finally:
        cleanup_failures = 0
        for role, identity in cleanup_targets:
            cleanup = delete_presentation(
                api_client,
                auth_token,
                identity,
                owner=f"dashboard-contract-duplicate-{role}",
                raise_on_failure=False,
            )
            absent = presentation_is_absent(api_client, auth_token, identity)
            cleanup_failures += int(cleanup.status != "success" or not absent)
        if cleanup_failures:
            pytest.fail("CLEANUP_FAILED: duplicate lifecycle residual", pytrace=False)
