"""Editor-export-only regression; converter/reimport are explicitly out of scope."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4
import zipfile

import allure
from playwright.sync_api import Page, expect
from pptx import Presentation

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
    walk_dicts,
)


def _text_ids(page: Page) -> set[str]:
    return {
        value
        for node in page.locator('#editorLayer [role="textbox"][data-text-id]').all()
        if (value := node.get_attribute("data-text-id"))
    }


def _create_marker_text(page: Page, marker: str) -> str:
    before = _text_ids(page)
    tool = page.locator('[data-modal-type="text"]')
    expect(tool).to_have_count(1)
    tool.click()
    option = page.get_by_role("menuitem", name="Text add: main", exact=True)
    expect(option).to_have_count(1)
    option.click()
    editors = page.locator('#editorLayer [role="textbox"][data-text-id]')
    expect(editors).to_have_count(len(before) + 1, timeout=10_000)
    created = _text_ids(page) - before
    assert len(created) == 1
    text_id = created.pop()
    editor = page.locator(
        f'#editorLayer [role="textbox"][data-text-id="{text_id}"]'
    )
    expect(editor).to_be_editable(timeout=10_000)
    editor.press_sequentially(marker)
    expect(editor).to_contain_text(marker, timeout=10_000)
    page.keyboard.press("Tab")
    return text_id


def _wait_persisted_text(
    api_client,
    auth_token: str,
    presentation_id: int,
    text_id: str,
    marker: str,
) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        matches = [
            item
            for item in walk_dicts(payload)
            if item.get("type") == "text" and str(item.get("id")) == text_id
        ]
        if len(matches) == 1:
            marker_nodes = [
                node
                for node in walk_dicts(matches[0].get("value"))
                if node.get("type") == "text" and node.get("text") == marker
            ]
            if len(marker_nodes) == 1:
                return matches[0]
        time.sleep(0.5)
    raise AssertionError("Marker text не сохранился в independent read-back")


def _package_inventory(path: Path, marker: str) -> dict:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert path.stat().st_size > 0
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert "[Content_Types].xml" in names
        assert "ppt/presentation.xml" in names
        slide_parts = [
            name
            for name in names
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        ]
        relationship_parts = [name for name in names if name.endswith(".rels")]
        assert slide_parts
        assert relationship_parts
    presentation = Presentation(str(path))
    texts = [
        shape.text
        for slide in presentation.slides
        for shape in slide.shapes
        if hasattr(shape, "text_frame")
    ]
    marker_occurrences = sum(text.count(marker) for text in texts)
    assert marker_occurrences == 1
    assert len(presentation.slides) == len(slide_parts)
    assert presentation.slide_width > 0
    assert presentation.slide_height > 0
    return {
        "sha256": digest,
        "size_bytes": path.stat().st_size,
        "slide_count": len(presentation.slides),
        "slide_part_count": len(slide_parts),
        "relationship_part_count": len(relationship_parts),
        "marker_occurrences": marker_occurrences,
        "slide_width_emu": presentation.slide_width,
        "slide_height_emu": presentation.slide_height,
    }


@allure.feature("Editor export-only regression")
@allure.story("EDIT-ROUNDTRIP-001: save/reload/export/package cleanup")
def test_editor_export_only_preserves_marker_structure_and_editability(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    tmp_path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    package = tmp_path / "editor-export-only.pptx"
    try:
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        marker = f"EXPORT-MARKER-{uuid4().hex[:12]}"
        text_id = _create_marker_text(authed_page, marker)
        persisted = _wait_persisted_text(
            api_client, auth_token, presentation_id, text_id, marker
        )
        assert persisted["width"] > 0 and persisted["height"] > 0

        authed_page.reload(wait_until="domcontentloaded")
        reloaded = authed_page.locator(
            f'#editorLayer [role="textbox"][data-text-id="{text_id}"]'
        )
        expect(reloaded).to_have_count(1, timeout=20_000)
        expect(reloaded).to_contain_text(marker, timeout=20_000)
        expect(reloaded).to_be_editable(timeout=10_000)

        export_button = authed_page.get_by_test_id("export-btn")
        expect(export_button).to_have_count(1)
        expect(export_button).to_be_enabled(timeout=10_000)
        export_button.click()
        action = authed_page.get_by_text("Сохранить PPTX", exact=True)
        expect(action).to_have_count(1)
        expect(action).to_be_visible(timeout=10_000)
        with authed_page.expect_download(timeout=60_000) as download_info:
            action.click()
        download_info.value.save_as(package)
        inventory = _package_inventory(package, marker)
        assert len(inventory["sha256"]) == 64
        allure.attach(
            json.dumps(inventory, ensure_ascii=False, indent=2),
            name="editor-export-package-inventory",
            attachment_type=allure.attachment_type.JSON,
        )
    finally:
        if package.exists():
            package.unlink()
        assert not package.exists()
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-export-only-regression",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)
