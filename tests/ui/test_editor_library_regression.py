"""Permanent narrow regressions for the public Editor library tree."""

from __future__ import annotations

import json
from urllib.parse import urlparse

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)


@allure.feature("Editor media library")
@allure.story("LIB-T03: tree=null converges without library mutation")
def test_library_tree_null_is_empty_recoverable_without_mutation(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    tree_requests: list[str] = []
    library_mutations: list[tuple[str, str]] = []

    def fulfill_null_tree(route) -> None:
        tree_requests.append(urlparse(route.request.url).path)
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {"success": True, "data": {"tree": None, "user_cloud": ""}}
            ),
        )

    def record_request(request) -> None:
        path = urlparse(request.url).path
        if path.startswith("/api/v1/library/") and request.method != "GET":
            library_mutations.append((request.method, path))

    authed_page.route("**/api/v3/library/tree", fulfill_null_tree)
    authed_page.on("request", record_request)
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        media = authed_page.locator('[data-modal-type="media"]')
        expect(media).to_have_count(1)
        expect(media).to_be_visible(timeout=10_000)
        media.click()

        library_entry = authed_page.get_by_text("Библиотека", exact=True)
        expect(library_entry).to_have_count(1, timeout=10_000)
        expect(library_entry).to_be_visible(timeout=10_000)
        library_entry.click()

        explorer = authed_page.locator(".file-explorer")
        null_state = authed_page.get_by_text(
            "Не удалось получить данные библиотеки",
            exact=True,
        )
        expect(null_state).to_have_count(1, timeout=10_000)
        expect(null_state).to_be_visible(timeout=10_000)
        expect(explorer).to_have_count(0)
        expect(authed_page.get_by_text("Загрузка...", exact=True)).to_have_count(0)
        expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=10_000)

        assert tree_requests == ["/api/v3/library/tree"]
        assert library_mutations == []
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-library-regression",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("Editor media library")
@allure.story("LIB-T01: eligible account loads the public v3 library tree")
def test_library_eligible_account_loads_v3_tree_without_mutation(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    library_requests: list[tuple[str, str]] = []
    library_mutations: list[tuple[str, str]] = []
    deleted = 0

    def record_request(request) -> None:
        path = urlparse(request.url).path
        if "/library" not in path:
            return
        library_requests.append((request.method, path))
        if request.method != "GET":
            library_mutations.append((request.method, path))

    authed_page.on("request", record_request)
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        editor_shell = authed_page.locator("#editorLayer")
        expect(editor_shell).to_have_count(1)
        expect(editor_shell).to_be_visible(timeout=20_000)

        media = authed_page.locator('[data-modal-type="media"]')
        expect(media).to_have_count(1)
        expect(media).to_be_visible(timeout=10_000)
        expect(media).to_be_enabled(timeout=10_000)
        media.click(trial=True)
        media.click()

        library_entry = authed_page.get_by_text("Библиотека", exact=True)
        expect(library_entry).to_have_count(1, timeout=10_000)
        expect(library_entry).to_be_visible(timeout=10_000)
        expect(library_entry).to_be_enabled(timeout=10_000)
        library_entry.click(trial=True)
        with authed_page.expect_response(
            lambda response: response.request.method == "GET"
            and urlparse(response.url).path == "/api/v3/library/tree",
            timeout=15_000,
        ) as response_info:
            library_entry.click()

        response = response_info.value
        try:
            payload = response.json()
        except Exception:
            payload = None

        data = payload.get("data") if isinstance(payload, dict) else None
        tree = data.get("tree") if isinstance(data, dict) else None
        safe_response = {
            "status": response.status,
            "envelope_type": type(payload).__name__,
            "envelope_fields": sorted(payload) if isinstance(payload, dict) else [],
            "success_type": type(payload.get("success")).__name__
            if isinstance(payload, dict)
            else "missing",
            "data_type": type(data).__name__,
            "data_fields": sorted(data) if isinstance(data, dict) else [],
            "tree_type": type(tree).__name__,
            "tree_nonnull": tree is not None,
        }

        entitlement_blocked = response.status in {401, 403} or (
            isinstance(payload, dict)
            and (
                payload.get("success") is False
                or data is None
                or (isinstance(data, dict) and tree is None)
            )
        )
        if entitlement_blocked:
            allure.attach(
                json.dumps(safe_response, sort_keys=True),
                name="library-entitlement-safe-response",
                attachment_type=allure.attachment_type.JSON,
            )
            pytest.skip("FIXTURE_ENTITLEMENT_OR_ENV_BLOCKED")

        assert 200 <= response.status < 300
        assert isinstance(payload, dict)
        assert payload.get("success") is True
        assert isinstance(data, dict)
        assert isinstance(tree, dict)

        explorer = authed_page.locator(".file-explorer")
        expect(explorer).to_have_count(1, timeout=10_000)
        expect(explorer).to_be_visible(timeout=10_000)
        expect(authed_page.get_by_text("Загрузка...", exact=True)).to_have_count(0)
        expect(
            authed_page.get_by_text(
                "Не удалось получить данные библиотеки",
                exact=True,
            )
        ).to_have_count(0)
        expect(editor_shell).to_be_visible(timeout=10_000)

        v3_tree_gets = [
            path
            for method, path in library_requests
            if method == "GET" and path == "/api/v3/library/tree"
        ]
        v2_library_gets = [
            path
            for method, path in library_requests
            if method == "GET"
            and path.strip("/").split("/")[:3] == ["api", "v2", "library"]
        ]
        assert v3_tree_gets == ["/api/v3/library/tree"]
        assert v2_library_gets == []
        assert library_mutations == []

        allure.attach(
            json.dumps(
                {
                    "presentation_id": presentation_id,
                    "requests": [
                        {"method": method, "normalized_path": path}
                        for method, path in library_requests
                    ],
                    "v3_tree_gets": len(v3_tree_gets),
                    "v2_library_gets": len(v2_library_gets),
                    "library_mutations": len(library_mutations),
                    "response": safe_response,
                    "file_explorer_visible": 1,
                    "loading_markers": 0,
                    "error_markers": 0,
                    "editor_shell_visible": 1,
                },
                sort_keys=True,
            ),
            name="library-tree-safe-runtime-ledger",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-library-entitlement-regression",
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
