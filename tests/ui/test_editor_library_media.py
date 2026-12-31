"""Source-derived vertical для Library image persistence."""

from __future__ import annotations

import time
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page

from tests.ui.drivers.editor_library import (
    LIBRARY_TREE_PATH,
    EditorLibraryDriver,
    load_library_scenarios,
)
from tests.ui.editor_content_helpers import (
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.oracles.editor_persistence import (
    PresentationSnapshot,
    find_inserted_remote_image,
    wait_for_presentation_fingerprint,
)


_CATALOG_PATH = (
    Path(__file__).parent / "catalogs" / "editor_library_media.yaml"
)
_SCENARIO = next(
    scenario
    for scenario in load_library_scenarios(_CATALOG_PATH)
    if scenario.scenario_id == "editor-library-image-persistence"
)


def _capture_library_tree_summary(runtime, page: Page):
    deadline = time.monotonic() + 10.0
    while True:
        try:
            return runtime.capture_library_tree_summary(
                path=LIBRARY_TREE_PATH
            )
        except LookupError:
            if time.monotonic() >= deadline:
                raise
            page.wait_for_timeout(100)


def _wait_for_editor_sourcemap(runtime, page: Page) -> None:
    deadline = time.monotonic() + 10.0
    while True:
        scripts = runtime.source_map_index()
        if any(
            script.url
            and script.source_map_url
            and "/assets/" in script.url
            for script in scripts
        ):
            return
        if time.monotonic() >= deadline:
            raise AssertionError(
                "CDP не подтвердил sourceMapURL editor bundle"
            )
        page.wait_for_timeout(100)


@allure.feature("Editor media library")
@allure.story("Task-neutral Library image persistence vertical")
@pytest.mark.only_browser("chromium")
def test_editor_library_existing_image_persists_through_api_db_and_reload(
    content_presentation_snapshot: PresentationSnapshot,
    content_runtime_intelligence,
    content_authed_page: Page,
    ui_base_url: str,
    content_presentation_id: int,
    api_client,
    content_auth_token,
    db_client,
) -> None:
    """Playwright action → CDP → API → DB fingerprint → reload/read-back."""

    assert _SCENARIO.risk == "P1"
    assert "db-structural-fingerprint" in _SCENARIO.oracles

    driver = EditorLibraryDriver(
        page=content_authed_page,
        api_client=api_client,
        auth_token=content_auth_token,
    )
    before_payload = content_presentation_snapshot.payload
    before_db = wait_for_presentation_fingerprint(
        db_client,
        presentation_id=content_presentation_id,
        predicate=lambda _: True,
    )

    driver.open(
        f"{ui_base_url}/dashboard/edit_pres"
        f"?presentation_id={content_presentation_id}"
    )
    tree_summary = _capture_library_tree_summary(
        content_runtime_intelligence,
        content_authed_page,
    )
    _wait_for_editor_sourcemap(
        content_runtime_intelligence,
        content_authed_page,
    )

    image = driver.existing_image(driver.tree())
    assert tree_summary.selected_identity.file_id == image.file_id
    assert tree_summary.selected_identity.name == image.name
    assert tree_summary.selected_identity.source == image.source
    assert tree_summary.selected_identity.link == image.link
    assert (
        tree_summary.selected_identity.folder_segments
        == image.folder_segments
    )
    driver.insert_image(image)

    def exact_image_was_inserted(payload: dict[str, object]) -> bool:
        try:
            find_inserted_remote_image(
                before_payload,
                payload,
                expected_media=image.presentation_media,
            )
        except AssertionError:
            return False
        return True

    persisted = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        content_presentation_id,
        exact_image_was_inserted,
        description="exact Library image identity сохранена в presentation JSON",
        timeout_ms=30_000,
    )
    inserted = find_inserted_remote_image(
        before_payload,
        persisted,
        expected_media=image.presentation_media,
    )

    after_db = wait_for_presentation_fingerprint(
        db_client,
        presentation_id=content_presentation_id,
        predicate=lambda value: (
            value.content_digest != before_db.content_digest
            and (
                before_db.version is None
                or value.version is None
                or value.version > before_db.version
            )
        ),
        timeout_seconds=15.0,
    )
    assert after_db.content_digest != before_db.content_digest
    if before_db.version is not None and after_db.version is not None:
        assert after_db.version > before_db.version

    driver.reload_and_expect_image(
        item_id=inserted.item_id,
    )
    read_back = get_presentation_json(
        api_client,
        content_auth_token,
        content_presentation_id,
    )
    assert find_inserted_remote_image(
        before_payload,
        read_back,
        expected_media=image.presentation_media,
    ) == inserted
    assert not driver.network_failures
