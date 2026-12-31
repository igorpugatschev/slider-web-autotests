from __future__ import annotations

import io
import hashlib
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from tests.ui import test_editor_chart_ui_visual_conformance as chart_ui


class FakeLocator:
    @property
    def first(self):
        return self

    def click(self):
        return None

    def filter(self, **_kwargs):
        return self

    def wait_for(self, **_kwargs):
        return None


class FakePage:
    def evaluate(self, _expression):
        return None

    def get_by_text(self, _text, **_kwargs):
        return FakeLocator()

    def locator(self, _selector):
        return FakeLocator()

    def wait_for_timeout(self, _timeout):
        return None


class FakeScreenshotLocator:
    def __init__(self, content):
        self.content = content
        self.page = FakePage()

    def screenshot(self, **_kwargs):
        return self.content


class FakeContext:
    def __init__(self):
        self.closed = False
        self.page = FakePage()

    def close(self):
        self.closed = True

    def new_page(self):
        return self.page


class FakeBrowser:
    def __init__(self):
        self.context = FakeContext()

    def new_context(self, **_kwargs):
        return self.context


class FakeExpectation:
    def to_have_count(self, count):
        assert count == 1

    def to_be_visible(self):
        return None


def test_chart_fixture_prepares_and_cleans_ui_owned_document(monkeypatch):
    browser = FakeBrowser()
    document = SimpleNamespace(id=42, page=browser.context.page)
    disposed = []
    monkeypatch.setattr(chart_ui, "create_ui_document", lambda *_args: document)
    monkeypatch.setattr(chart_ui, "dispose_ui_document", disposed.append)
    monkeypatch.setattr(chart_ui, "open_editor", lambda *_args: ([], []))
    monkeypatch.setattr(chart_ui, "click_content_tool", lambda *_args: None)
    monkeypatch.setattr(chart_ui, "click_first_chart_variant", lambda *_args: None)
    monkeypatch.setattr(chart_ui, "place_pending_item_on_board", lambda *_args: None)
    monkeypatch.setattr(chart_ui, "assert_editor_health", lambda *_args: None)
    monkeypatch.setattr(chart_ui, "expect", lambda _locator: FakeExpectation())

    fixture = chart_ui.chart_29062_page.__wrapped__(
        browser,
        {},
        "storage-state.json",
        "http://127.0.0.1:8000",
        object(),
        "fake-token",
    )
    assert next(fixture) is browser.context.page
    with pytest.raises(StopIteration):
        next(fixture)

    assert browser.context.closed is True
    assert disposed == [document]


def test_open_type_dialog_uses_user_button_and_waits_for_content(monkeypatch):
    page = FakePage()
    monkeypatch.setattr(chart_ui, "expect", lambda _locator: FakeExpectation())

    chart_ui._open_type_dialog(page)


def test_visual_baseline_helpers_enforce_browser_and_detect_pixel_drift(monkeypatch, tmp_path):
    monkeypatch.setattr(chart_ui.os, "getenv", lambda _name: None)
    chart_ui._require_visual_chromium("chromium")
    with pytest.raises(pytest.skip.Exception):
        chart_ui._require_visual_chromium("firefox")

    expected = Image.new("RGB", (2, 2), "white")
    same = Image.open(io.BytesIO(_png_bytes(expected)))
    assert chart_ui._image_diff_metrics(expected, same) == (0.0, 0.0)

    changed = Image.new("RGB", (2, 2), "black")
    ratio, mean = chart_ui._image_diff_metrics(expected, changed)
    assert ratio == 1.0
    assert mean == 255.0
    narrow = Image.new("RGB", (1, 2), "white")
    assert chart_ui._image_diff_metrics(expected, narrow) == (0.0, 0.0)
    with pytest.raises(AssertionError, match="Размер screenshot изменился"):
        chart_ui._image_diff_metrics(expected, Image.new("RGB", (5, 2), "white"))

    monkeypatch.setattr(chart_ui, "BASELINE_DIR", tmp_path)
    monkeypatch.setattr(chart_ui, "UPDATE_BASELINES", True)
    locator = FakeScreenshotLocator(_png_bytes(expected))
    chart_ui._assert_visual_baseline(locator, "component")
    monkeypatch.setattr(chart_ui, "UPDATE_BASELINES", False)
    chart_ui._assert_visual_baseline(locator, "component")


def test_chart_visual_manifest_pins_reviewed_files_and_provenance():
    manifest_path = chart_ui.BASELINE_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["schema_version"] == 1
    assert manifest["review_status"] == "REVIEWED"
    assert manifest["candidate"] == {
        "frontend_sha": "9bd48cce228aef1bd74caecdcea98c81ca9820e7",
        "backend_sha": "2ce33ce6d52d1269fad3a6073773b60f0744c3a1",
        "build_id": "01a22ac3-faa3-729f-a690-9ac515e8c02f",
    }
    assert manifest["figma"] == {
        "file_key": "example-figma-file-key",
        "channel": "figma-rest-api",
        "image_evidence": True,
    }

    rows = manifest["baselines"]
    declared_files = {row["file"] for row in rows}
    actual_files = {path.name for path in chart_ui.BASELINE_DIR.glob("*.png")}
    assert declared_files == actual_files
    assert {row["pool"] for row in rows} == {1, 2, 3, 4}

    for row in rows:
        path = chart_ui.BASELINE_DIR / row["file"]
        assert row["figma_node_ids"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]
        with Image.open(path) as image:
            assert image.size == (row["width"], row["height"])


def _png_bytes(image):
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
