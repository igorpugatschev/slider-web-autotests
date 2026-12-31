"""Пустой запрос не должен запускать генерацию или менять сохранённый документ."""
import os
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import _dashboard_presentation_ids, delete_presentation, wait_for_presentation_json
from tests.ui.helpers.editor_entry import open_presentation
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_generation_mvp import _strings


def test_blank_slide_request_preserves_document(authed_page, ui_base_url, api_client,
                                                auth_token, qa_artifact_dir):
    page = authed_page
    source = os.getenv("QA_LAYOUT_SOURCE")
    doc = create_ui_document(page, ui_base_url, api_client, auth_token,
                             personal_source=int(source) if source else None)
    try:
        original = doc.read()["slides"]
        page.locator('button#guide-create-presentation[data-modal-type="ai"]').click()
        page.locator("#choose_file_type").get_by_text("Слайд", exact=True).click()
        field = page.locator("textarea#editContent")
        button = page.locator("#guide-create-presentation-btn")
        expect(field).to_be_visible()
        expect(button).to_be_disabled()
        field.fill("   ")
        if button.is_enabled():
            button.click()
            page.screenshot(path=qa_artifact_dir / "blank-request.png")
            expect(field).to_be_visible()
            expect(page.locator("#slide-list-container [data-order]")).to_have_count(len(original))
        literal = 'Пример записи: «цена < 500», "A & B", <пример>.'
        field.fill(literal)
        expect(field).to_have_value(literal)
        expect(button).to_be_enabled()
        field.clear()
        expect(button).to_be_disabled()
        assert doc.read()["slides"] == original
    finally:
        dispose_ui_document(doc)


@pytest.mark.parametrize("entry", ["dashboard", "editor", "verbatim"])
def test_two_sections_without_images(authed_page, ui_base_url, api_client, auth_token,
                                     qa_artifact_dir, entry):
    """Оба входа сохраняют два раздела; дословный режим сохраняет предложения."""
    page = authed_page
    source_id = int(os.environ["QA_LAYOUT_SOURCE"])
    before = set(_dashboard_presentation_ids(api_client, auth_token, "my", 0))
    doc = None
    created = None
    sentences = ["Ирина отправила 16 коробок.", "Олег принял 27 упаковок."]
    prompt = "Создай ровно два слайда. Слайд 1: Отправка. " + sentences[0] + " Слайд 2: Приёмка. " + sentences[1]
    try:
        if entry == "dashboard":
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
            page.get_by_role("button", name="Создать с ИИ Создать презентацию с помощью ИИ", exact=True).click()
            dialog = page.get_by_role("dialog").filter(has_text="Выберите шаблон")
            tab = dialog.get_by_role("radio", name="Мои шаблоны", exact=True)
            if tab.get_attribute("aria-checked") != "true":
                tab.click()
            expect(dialog.locator('img[class*="templateCardImage"]').first).to_be_visible(timeout=30000)
            page.screenshot(path=qa_artifact_dir / "personal-picker.png")
            dialog.get_by_text("Продолжить с этим шаблоном", exact=True).click()
            iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
            expect(iframe).to_be_visible()
            selected = parse_qs(urlsplit(iframe.get_attribute("src")).query)
            assert selected["template_presentation_id"] == [str(source_id)]
            form = iframe.content_frame
        else:
            doc = create_ui_document(page, ui_base_url, api_client, auth_token, personal_source=source_id)
            original = list(_strings(doc.read()["slides"][0]))
            assert len(original) == 1 and original[0].startswith("QA-owned-")
            page.get_by_role("button", name="Создать", exact=True).click()
            page.get_by_text("Презентацию", exact=True).click()
            form = page
        field = form.locator("textarea#editContent:visible")
        expect(field).to_be_visible(timeout=30000)
        if entry == "verbatim":
            content = f"Слайд 1. Отправка\n{sentences[0]}\n\nСлайд 2. Приёмка\n{sentences[1]}"
            form.locator("#fileInput").set_input_files(
                {"name": "поставка.txt", "mimeType": "text/plain", "buffer": content.encode()})
            form.get_by_text("Добавить текст из документа дословно", exact=True).click()
            prompt = "Создай два слайда по документу. Сохрани текст дословно."
        field.fill(prompt)
        form.locator("#guide-create-presentation-picture").get_by_text("Нет", exact=True).click()
        form.locator("#guide-create-presentation-btn").click()
        final = form.locator("#guide-create-presentation-final-btn")
        expect(final).to_be_enabled(timeout=180000)
        expect(form.locator('[class*="cardNumber"]')).to_have_count(2)
        final.click()
        if doc:
            doc_id = doc.id
        else:
            page.wait_for_url(lambda url: "/edit_pres" in url and
                              parse_qs(urlsplit(url).query).get("presentation_id", [""])[0]
                              not in ("", "0", str(source_id)), timeout=240000)
            doc_id = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
            assert doc_id > 0 and doc_id not in before and doc_id != source_id
            assert doc_id in _dashboard_presentation_ids(api_client, auth_token, "my", doc_id)
            created = doc_id
        expect(page.locator("#guide-create-presentation")).to_be_enabled(timeout=240000)
        page.screenshot(path=qa_artifact_dir / "after-generation.png")
        offset = int(doc is not None)
        result = wait_for_presentation_json(page, api_client, auth_token, doc_id,
            lambda d: len(d["slides"]) == 2 + offset and all(list(_strings(s)) for s in d["slides"]),
            description="Два содержательных слайда сохранены", timeout_ms=60000)
        if doc:
            assert list(_strings(result["slides"][0])) == original
        open_presentation(page, ui_base_url, doc_id)
        for i, slide in enumerate(result["slides"][offset:]):
            page.locator(f'#slide-list-container [data-order="{i+1+offset}"] [class*="slidePreview"]').first.click()
            board = page.locator('#editorLayer #board[data-cur-board="current"]')
            text = " ".join(_strings(slide))
            for term in ([sentences[i]] if entry == "verbatim" else [["Ирин", "16"], ["Олег", "27"]][i]):
                assert term in text
                expect(board).to_contain_text(term)
            board.screenshot(path=qa_artifact_dir / f"{entry}-{i+1}.png")
    finally:
        if doc:
            dispose_ui_document(doc)
        if created:
            delete_presentation(api_client, auth_token, created, owner="29472", raise_on_failure=True)
