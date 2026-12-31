"""Пользовательский импорт PowerPoint, сохранение и экспорт; Bitrix 28928/28990."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import allure
import pytest
from playwright.sync_api import expect
from pptx.oxml.ns import nsmap

from tests.ui.editor_content_helpers import delete_presentation, get_presentation_json
from tests.ui.editor_regression_helpers import presentation_is_absent
from tests.ui.test_editor_pptx_text_fidelity import (
    _assert_exported_list, _download_pptx, _presentation_id,
)

pytestmark = [pytest.mark.stage_delta, allure.story("Импорт и экспорт PowerPoint"), allure.label("source_task", "28990")]
DATA = Path(__file__).resolve().parents[2] / "data" / "pptx"


@pytest.mark.concurrent_safe("owned")
def test_original_pptx_upload_through_dashboard(authed_page, api_client, auth_token, ui_base_url, tmp_path, qa_owned_resources):
    """TC-PPTX-NATIVE-IMPORT: конвертация, сохранение текста и трёх пунктов списка.

    Bitrix 28928: convert/status/confirm-read наблюдаются в настоящем UI-пути.
    Интервал после абзаца не является приёмочным критерием.
    """
    source = DATA / "powerpoint-native-list.pptx"
    provenance = json.loads((DATA / "powerpoint-native-list.json").read_text())
    assert provenance["source_authoring"] == "Microsoft PowerPoint UI"
    assert provenance["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    page = authed_page
    page.set_viewport_size({"width": 1920, "height": 1080})
    identifier = None

    try:
        with page.expect_response(lambda response: "/api/v1/dashboard/presentation" in response.url and response.request.method == "GET"):
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
        page.get_by_role("button", name="Импорт презентации Загрузить pptx файл", exact=True).click()
        page.get_by_role("dialog").locator('input[type="file"]').set_input_files(source)
        page.wait_for_url(lambda url: _presentation_id(url) > 0, timeout=120_000)
        identifier = _presentation_id(page.url)
        qa_owned_resources.created("presentation", identifier)
        board = page.locator('[data-cur-board="current"]').filter(visible=True)
        texts = provenance["expected_texts"]
        for text in texts:
            expect(board).to_contain_text(text, timeout=90_000)
        page.reload(wait_until="domcontentloaded")
        for text in texts:
            expect(board).to_contain_text(text, timeout=90_000)
        output = Path(tmp_path) / "import-roundtrip.pptx"
        _download_pptx(page, output)
        # В нативном исходнике маркирован также заголовок: четыре маркера всего.
        _assert_exported_list(output, texts, 4)
    finally:
        if identifier is not None:
            qa_owned_resources.require_owned("presentation", identifier)
            delete_presentation(api_client, auth_token, identifier, owner="native-pptx-import")
            assert presentation_is_absent(api_client, auth_token, identifier)


def test_powerpoint_text_margins_are_shown_in_centimeters_and_persisted(
    authed_page, api_client, auth_token, ui_base_url
):
    """TC-PPTX-TEXT-MARGINS: PowerPoint-поля видны в см без сдвига геометрии.

    Bitrix 28990: UI показывает PowerPoint-значения, а повторное сохранение того
    же значения не меняет положение импортированного текстового блока.
    """
    source = DATA / "powerpoint-text-margins.pptx"
    provenance = json.loads((DATA / "powerpoint-text-margins.json").read_text())
    assert provenance["source_authoring"] == "Microsoft PowerPoint UI"
    assert provenance["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    page = authed_page
    page.set_viewport_size({"width": 1920, "height": 1080})
    identifier = None

    try:
        with page.expect_response(
            lambda response: "/api/v1/dashboard/presentation" in response.url
            and response.request.method == "GET"
        ):
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
        page.get_by_role(
            "button", name="Импорт презентации Загрузить pptx файл", exact=True
        ).click()
        page.get_by_role("dialog").locator('input[type="file"]').set_input_files(source)
        page.wait_for_url(lambda url: _presentation_id(url) > 0, timeout=120_000)
        identifier = _presentation_id(page.url)
        expect(page.locator("#editorLayer")).to_be_visible(timeout=90_000)

        for case in provenance["cases"]:
            preview = page.locator(
                f'[data-order="{case["slide"]}"] [class*="slidePreview"]'
            )
            expect(preview).to_be_visible(timeout=30_000)
            preview.click()
            board = page.locator('#board[data-cur-board="current"]')
            expect(board).to_contain_text(case["marker"], timeout=30_000)
            item = board.locator('#item_parent[data-type]').filter(
                has_text=case["marker"]
            ).last
            expect(item).to_be_visible(timeout=30_000)
            item.click()
            toolbar = page.locator('#editContent[role="toolbar"]:visible').first
            expect(toolbar).to_be_visible(timeout=10_000)
            if not page.locator('[title="Левое поле"] input:visible').count():
                toolbar.locator('[class*="right_button"]').click()
            if not page.locator('[title="Левое поле"] input:visible').count():
                extra_options = page.locator('div[class*="dropdown_header"]').filter(
                    has_text="Дополнительные опции"
                )
                expect(extra_options).to_have_count(1)
                extra_options.get_by_role("button").click()

            for label, expected in case["margins"].items():
                control = page.locator(f'[title="{label}"] input:visible')
                expect(control).to_have_count(1)
                expect(control).to_have_value(expected)

        # Границы и защита ввода проверяются на пользовательской границе.
        left = page.locator('[title="Левое поле"] input:visible')
        for boundary in ("0", "0,01", "55,87"):
            left.fill(boundary)
            left.press("Tab")
            expect(left).to_have_value(f"{float(boundary.replace(',', '.')):.2f}".replace(".", ","))
        left.fill("55,88")
        left.press("Tab")
        expect(left).to_have_value("55,88")
        left.fill("999")
        expect(left).to_have_value("55,88")
        left.fill("-1")
        expect(left).to_have_value("55,88")
        left.fill("<script>")
        expect(left).to_have_value("55,88")
        left.fill("1,00")
        left.press("Tab")
        expect(left).to_have_value("1,00")

        page.reload(wait_until="domcontentloaded")
        expect(page.locator("#editorLayer")).to_be_visible(timeout=90_000)
        preview = page.locator('[data-order="2"] [class*="slidePreview"]')
        preview.click()
        board = page.locator('#board[data-cur-board="current"]')
        item = board.locator('#item_parent[data-type]').filter(
            has_text="1 1 1 1"
        ).last
        expect(item).to_be_visible(timeout=30_000)
        item.click()
        toolbar = page.locator('#editContent[role="toolbar"]:visible').first
        expect(toolbar).to_be_visible(timeout=10_000)
        toolbar.locator('[class*="right_button"]').click()
        extra_options = page.locator('div[class*="dropdown_header"]').filter(
            has_text="Дополнительные опции"
        )
        if not page.locator('[title="Левое поле"] input:visible').count():
            extra_options.get_by_role("button").click()
        expect(page.locator('[title="Левое поле"] input:visible')).to_have_value("1,00")
    finally:
        if identifier is not None:
            delete_presentation(api_client, auth_token, identifier, owner="pptx-text-margins")
            assert presentation_is_absent(api_client, auth_token, identifier)


def test_powerpoint_text_margin_geometry_survives_first_reopen(
    authed_page, api_client, auth_token, ui_base_url, tmp_path
):
    """TC-PPTX-TEXT-MARGIN-GEOMETRY: reopen и экспорт сохраняют геометрию."""
    source = DATA / "powerpoint-text-margins.pptx"
    provenance = json.loads((DATA / "powerpoint-text-margins.json").read_text())
    assert provenance["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    page = authed_page
    page.set_viewport_size({"width": 1920, "height": 1080})
    identifier = None

    def exported_insets(path: Path) -> dict[str, tuple[int, int, int, int]]:
        namespaces = {"a": nsmap("a")["a"], "p": nsmap("p")["p"]}
        result = {}
        with ZipFile(path) as archive:
            slides = sorted(
                name
                for name in archive.namelist()
                if name.startswith("ppt/slides/slide") and name.endswith(".xml")
            )
            for slide_name in slides:
                root = ET.fromstring(archive.read(slide_name))
                for shape in root.findall(".//p:sp", namespaces):
                    text = "".join(node.text or "" for node in shape.findall(".//a:t", namespaces))
                    body = shape.find(".//a:bodyPr", namespaces)
                    if body is None:
                        continue
                    for case in provenance["cases"]:
                        if case["marker"] == text.strip():
                            result[case["marker"]] = tuple(
                                int(body.get(key, "0"))
                                for key in ("lIns", "rIns", "tIns", "bIns")
                            )
        return result

    def persisted_geometry() -> dict[str, dict]:
        payload = get_presentation_json(api_client, auth_token, identifier)
        result = {}
        for case in provenance["cases"]:
            pending = list(payload["slides"][case["slide"] - 1]["items"])
            matches = []
            while pending:
                item = pending.pop()
                pending.extend(item.get("shape_container") or [])
                if case["marker"] in json.dumps(item.get("value", ""), ensure_ascii=False):
                    matches.append(item)
            assert len(matches) == 1
            item = matches[0]
            result[case["marker"]] = {
                key: item.get(key) for key in ("x", "y", "width", "height", "rotate")
            } | {"marginData": item["marginData"]}
        return result

    try:
        with page.expect_response(
            lambda response: "/api/v1/dashboard/presentation" in response.url
            and response.request.method == "GET"
        ):
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
        page.get_by_role(
            "button", name="Импорт презентации Загрузить pptx файл", exact=True
        ).click()
        page.get_by_role("dialog").locator('input[type="file"]').set_input_files(source)
        page.wait_for_url(lambda url: _presentation_id(url) > 0, timeout=120_000)
        identifier = _presentation_id(page.url)
        expect(page.locator("#editorLayer")).to_be_visible(timeout=90_000)
        imported = persisted_geometry()

        page.reload(wait_until="domcontentloaded")
        expect(page.locator("#editorLayer")).to_be_visible(timeout=90_000)
        reopened = persisted_geometry()
        for marker, expected in imported.items():
            actual = reopened[marker]
            assert actual["marginData"] == expected["marginData"], marker
            assert actual["rotate"] == expected["rotate"], marker
            for key in ("x", "y", "width", "height"):
                assert actual[key] == pytest.approx(expected[key], abs=0.5), (
                    marker,
                    key,
                    expected[key],
                    actual[key],
                )
        exported = Path(tmp_path) / "text-margins-roundtrip.pptx"
        _download_pptx(page, exported)
        source_insets = exported_insets(source)
        roundtrip_insets = exported_insets(exported)
        assert roundtrip_insets.keys() == source_insets.keys()
        for marker, expected in source_insets.items():
            assert roundtrip_insets[marker] == pytest.approx(expected, abs=10), marker
    finally:
        if identifier is not None:
            delete_presentation(
                api_client, auth_token, identifier, owner="pptx-text-margin-geometry"
            )
            assert presentation_is_absent(api_client, auth_token, identifier)
