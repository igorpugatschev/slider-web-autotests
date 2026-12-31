"""Пользовательское создание списка и экспорт текста; Bitrix 28990."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import allure
import pytest
from playwright.sync_api import expect
from pptx.oxml.ns import nsmap

from tests.ui.editor_content_helpers import delete_presentation
from tests.ui.editor_regression_helpers import presentation_is_absent
from tests.ui.helpers.ui_owned_document import close_templates_panel

pytestmark = [pytest.mark.stage_delta, allure.story("Экспорт текста и списков"), allure.label("source_task", "28990")]
NS = nsmap("a")


def _presentation_id(url):
    return int(parse_qs(urlsplit(str(url)).query).get("presentation_id", ["0"])[0])


def _assert_exported_list(path, texts, marker_count, families=None):
    """OOXML только читается: данные создаёт пользовательский интерфейс."""
    with ZipFile(path) as archive:
        slides = [name for name in archive.namelist()
                  if name.startswith("ppt/slides/slide") and name.endswith(".xml")]
        assert len(slides) == 1
        slide = ET.fromstring(archive.read(slides[0]))
    actual = " ".join(node.text or "" for node in slide.findall(".//a:t", NS))
    assert all(text in actual for text in texts), "Экспорт потерял пользовательский текст"
    assert len(slide.findall(".//a:buChar", NS)) == marker_count, "Экспорт потерял пункты списка"
    for text, family in zip(texts, families or (), strict=False):
        runs = [run for run in slide.findall(".//a:r", NS) if run.findtext("a:t", namespaces=NS) == text]
        assert len(runs) == 1, f"Не найден однозначный текстовый фрагмент: {text}"
        props = runs[0].find("a:rPr", NS)
        assert props is not None and props.get("b") == "1" and props.get("i") == "1", text
        latin = props.find("a:latin", NS)
        assert latin is not None and latin.get("typeface") == family, text


def _download_pptx(page, destination):
    page.locator('button[data-modal-type="export"]').click()
    with page.expect_download(timeout=120_000) as pending:
        page.get_by_text("Сохранить PPTX", exact=True).click()
    download = pending.value
    assert download.failure() is None
    download.save_as(destination)


@pytest.mark.concurrent_safe("owned")
def test_editor_created_text_styles_export_without_import_dependency(
    authed_page, api_client, auth_token, ui_base_url, tmp_path, qa_owned_resources,
):
    """TC-PPTX-EDITOR-LIST: текст и три маркера сохраняются после UI-создания и экспорта.

    Точность веса шрифта и размера маркера этим сценарием не утверждается.
    """
    page = authed_page
    page.set_viewport_size({"width": 1920, "height": 1080})
    identifier = None
    try:
        with page.expect_response(lambda response: "/api/v1/dashboard/presentation" in response.url and response.request.method == "GET"):
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
        page.get_by_role("button", name="Выбрать шаблон Создать презентацию из шаблона", exact=True).click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_text("Готовые шаблоны", exact=True).click()
        dialog.get_by_text("Создать презентацию", exact=True).click()
        expect(page.locator("#editorLayer")).to_be_visible(timeout=90_000)
        template_id = _presentation_id(page.url)
        expect(page.locator("#guide-templates")).to_be_visible(timeout=60_000)
        close_templates_panel(page)
        page.get_by_text("Текст", exact=True).click()
        page.get_by_text("Маркированый список", exact=True).click()
        edit = page.locator('[contenteditable="true"]')
        expect(edit).to_have_count(1)
        texts = ["Stage smoke: первый пункт", "Stage smoke: второй пункт", "Stage smoke: третий пункт"]
        edit.fill(texts[0])
        edit.press("End")
        for text in texts[1:]:
            edit.press("Enter")
            edit.press_sequentially(text)
        edit.press("ControlOrMeta+A")
        edit.press("ControlOrMeta+B")
        edit.press("ControlOrMeta+I")
        page.get_by_role("button", name="Добавить слайд", exact=True).focus()
        page.keyboard.press("Escape")
        page.wait_for_url(lambda url: _presentation_id(url) not in (0, template_id), timeout=90_000)
        identifier = _presentation_id(page.url)
        qa_owned_resources.created("presentation", identifier)
        page.reload(wait_until="domcontentloaded")
        board = page.locator('[data-cur-board="current"]').filter(visible=True)
        families = []
        for text in texts:
            rendered = board.get_by_text(text, exact=True)
            expect(rendered).to_be_visible(timeout=90_000)
            family = rendered.evaluate("el => getComputedStyle(el).fontFamily.split(',')[0]")
            families.append(family.strip().strip("\"'"))
        output = Path(tmp_path) / "editor-list.pptx"
        _download_pptx(page, output)
        _assert_exported_list(output, texts, 3, families)
    finally:
        if identifier is not None:
            qa_owned_resources.require_owned("presentation", identifier)
            delete_presentation(api_client, auth_token, identifier, owner="editor-list-export")
            assert presentation_is_absent(api_client, auth_token, identifier)
