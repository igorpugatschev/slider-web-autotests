"""29300: выдача ссылки только после сохранения презентации."""

import json
import os
import re
from pathlib import Path
from time import monotonic
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.conftest import SECOND_ACCOUNT, THIRD_ACCOUNT, build_role_auth_storage_state
from tests.ui.editor_content_helpers import wait_for_presentation_json
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_layers import _duplicate_slide_via_context_menu
from tests.ui.test_editor_pdf_export_settings import _open_export_menu
from tests.ui.test_editor_release_candidate_features import (
    _close_branding_numeration, _enable_global_numeration, _open_branding_numeration,
)
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text


def _verify_public_copy(page, response, pid, original):
    """Сравнить реально вставленный адрес и все слайды в новом анонимном сеансе."""
    data = response.json()["data"]
    assert data["url"] and data["link"]
    assert urlsplit(data["url"]).hostname == urlsplit(page.url).hostname
    guest = page.context.browser.new_context()
    try:
        reader = guest.new_page()
        reader.set_content("<textarea autofocus></textarea>")
        reader.bring_to_front()
        field = reader.locator("textarea")
        field.click()
        reader.keyboard.press("ControlOrMeta+v")
        assert field.input_value() == data["url"], "В буфере нет выданной ссылки"
        reader.goto(field.input_value(), wait_until="domcontentloaded")
        expect(reader.locator("iframe.PresentationFrame__iframe")).to_be_visible(timeout=30_000)
        public = guest.request.get(
            f"{urlsplit(page.url).scheme}://{urlsplit(page.url).netloc}/api/v2/link-{data['link']}",
            timeout=90_000,
        )
        assert public.ok
        payload = public.json()
        assert int(payload["presentation_id"]) == pid
        api = payload["api"]
        if isinstance(api, str):
            api = json.loads(api)
        assert original["slides"] and api["slides"] == original["slides"]
        print("Гостевой просмотр: совпало слайдов", len(api["slides"]))
    finally:
        guest.close()


def _check_reader(reader, role, marker, artifact_dir):
    reader.bring_to_front()
    frame = reader.frame_locator("iframe.PresentationFrame__iframe")
    board = frame.locator("#parent #board")
    expect(board).to_be_visible(timeout=90_000)
    for number in ("1", "2"):
        expect(board.locator("[data-branding-numeration]")).to_contain_text(number, timeout=30_000)
        expect(board).to_contain_text(marker)
        if role != "owner":
            for root in (reader, frame):
                expect(root.locator("#editorLayer:visible, [contenteditable=true]:visible")).to_have_count(0)
                expect(root.get_by_role("button", name=re.compile("Редактировать"))).to_have_count(0)
                expect(root.locator('a[href*="/dashboard/edit_pres"]:visible')).to_have_count(0)
        reader.screenshot(path=artifact_dir / f"{role}-{number}.png")
        if number == "1":
            frame.locator('button:has(svg[style*="scaleX(-1)"])').click()
    print("Просмотр: слайды 1 → 2, текст совпал", role, flush=True)


def _check_share_roles(owner, url, marker, artifact_dir, browser_name, tmp_path_factory, primary_ui_role):
    browser = owner.context.browser
    _check_reader(owner, "owner", marker, artifact_dir)
    other = next(spec for spec in (SECOND_ACCOUNT, THIRD_ACCOUNT)
                 if os.environ[spec.email_variable].casefold() != os.environ[primary_ui_role.email_variable].casefold())
    state = build_role_auth_storage_state(browser, browser_name, tmp_path_factory,
                                         role_spec=other, directory_name="share_reader")
    try:
        for role, storage in (("guest", None), ("registered", state)):
            context = browser.new_context(storage_state=storage)
            try:
                reader = context.new_page()
                reader.goto(url, wait_until="domcontentloaded", timeout=90_000)
                _check_reader(reader, role, marker, artifact_dir)
            finally:
                context.close()
    finally:
        Path(state).unlink(missing_ok=True)


@pytest.mark.parametrize("case", ["http", "readers"])
def test_save_before_sharing(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir,
                             case, browser_name, tmp_path_factory, primary_ui_role):
    """Сбой снимка не должен выдать ссылку на устаревшие данные или потерять правку."""
    page = authed_page
    page.set_viewport_size({"width": 1366, "height": 768})
    doc = create_ui_document(page, ui_base_url, api_client, auth_token)
    qa_owned_resources.created("presentation", doc.id)
    links, saves, errors, pending, popups, responses = [], [], [], [], [], []
    page.on("popup", lambda popup: popups.append(popup))
    page.on("response", lambda r: responses.append(r) if urlsplit(r.url).path == "/api/v1/presentation/link" else None)
    marker = "QA-share-" + uuid4().hex
    error_text = "Не удалось создать ссылку. Повторите позже"

    def observe(request):
        path = urlsplit(request.url).path
        if path in ("/api/rest_presentation", "/api/v1/presentation/group_operation") and request.method == "POST":
            print("Сохранение", path, request.post_data_json.get("mode"), round(monotonic(), 2), flush=True)
        if path == "/api/v1/presentation/link":
            links.append(int(parse_qs(urlsplit(request.url).query)["id"][0]))
        if path == "/api/v1/error" and request.method == "POST":
            body = request.post_data_json
            if body.get("path") == "GetLinkButton":
                errors.append(json.loads(body["description"]))
                print("Этап отказа", {k: errors[-1].get(k) for k in (
                    "code", "stage", "slideOrder", "durationMs", "httpStatus", "completedSaves", "expectedSaves"
                )}, flush=True)

    def intercept(route):
        body = route.request.post_data_json
        print("Операция", body.get("action"), body.get("SlideNumber"), body.get("id_pres"), flush=True)
        if body.get("action") not in ("add", "save") or int(body["id_pres"]) != doc.id:
            route.continue_()
            return
        saves.append((body["SlideNumber"], len(body["cover_slide"]), monotonic()))
        if body["SlideNumber"] == 2 and not any(s[0] == 2 for s in saves[:-1]):
            pending.append(route)
        else:
            route.continue_()

    def save_result(response):
        if urlsplit(response.url).path != "/api/slider_web/export":
            return
        body = response.request.post_data_json
        print("Ответ снимка", body.get("SlideNumber"), response.status, round(monotonic(), 2), flush=True)

    page.on("request", observe)
    page.on("response", save_result)
    page.route("**/api/slider_web/export", intercept)
    try:
        if case == "readers":
            menu = _open_export_menu(page)
            page.mouse.move(20, 300)
            with page.expect_popup(timeout=65_000) as popup:
                menu.get_by_text("Ссылка", exact=True).click(position={"x": 46, "y": 20})
            expect(popup.value.locator("iframe.PresentationFrame__iframe")).to_be_visible(timeout=30_000)
            popup.value.close()
            assert links == [doc.id]
            _verify_public_copy(page, responses[0], doc.id, doc.read())
            links.clear()
            responses.clear()
            popups.clear()
        text_id = _create_text_block(page, "Основной текст", "main")
        _type_and_save_text(page, text_id, marker)
        # Пока сохраняется обложка (слайд 1), пункт недоступен. Проверяем очередь другого слайда.
        wait_for_presentation_json(page, api_client, auth_token, doc.id,
            lambda p: marker in str(p["slides"][0]), description="Автосохранение обложки", timeout_ms=90_000)
        first = page.locator('[role="button"][data-order="1"][data-id]')
        _duplicate_slide_via_context_menu(page, int(first.get_attribute("data-id")), 1)
        page.locator('[role="button"][data-order="2"][data-id]').click()
        # Дублирование само по себе может сохранить только JSON. Нумерация обновляет снимки всех слайдов.
        _open_branding_numeration(page)
        _enable_global_numeration(page)
        _close_branding_numeration(page)
        menu = _open_export_menu(page)
        button = menu.get_by_text("Ссылка", exact=True)
        page.mouse.move(20, 300)
        expect(page.get_by_text("Экспорт", exact=True).first).to_be_hidden(timeout=5000)
        expect(menu).to_be_in_viewport(ratio=1)
        menu.screenshot(path=qa_artifact_dir / "menu.png")
        print("Пункт перед кликом", button.evaluate("""el => {
            const r = el.getBoundingClientRect();
            return [el.className, getComputedStyle(el).pointerEvents,
                document.elementFromPoint(r.x+r.width/2, r.y+r.height/2)?.className]
        }"""), flush=True)
        # Подсказка «Экспорт» может перекрыть центр строки. Кликаем по началу надписи.
        expect(button).to_have_css("pointer-events", "auto", timeout=120_000)
        button.click(position={"x": 46, "y": 20})
        success = page.get_by_text("Ссылка скопирована в буфер обмена!", exact=True)
        loading = menu.get_by_text("Загрузка...", exact=True)
        expect(loading).to_be_visible()
        deadline = monotonic() + 60
        while not pending and not links and not errors and monotonic() < deadline:
            page.wait_for_timeout(100)
        assert pending, "Не достигнуто сохранение снимка перед получением ссылки"
        assert not links
        expect(loading).to_be_in_viewport(ratio=1)
        menu.screenshot(path=qa_artifact_dir / "loading.png")
        if case == "readers":
            pending.pop().continue_()
        else:
            with page.expect_response("**/api/v1/error", timeout=65_000) as logged:
                pending.pop().fulfill(status=500, json={"success": False})
            message = page.get_by_text(error_text, exact=True)
            expect(message).to_be_visible(timeout=65_000)
            expect(success).to_be_hidden()
            assert logged.value.ok and logged.value.json()["success"]
            error_id = int(logged.value.json()["data"]["id"])
            expect(page.locator("b").filter(has_text=re.compile(rf"ID\s*{error_id}\b"))).to_be_visible(timeout=15_000)
            page.screenshot(path=qa_artifact_dir / "error.png")
            assert not links and len(errors) == 1
            assert errors[0]["presentationId"] == doc.id and errors[0]["httpStatus"] == 500
            page.locator('[class*="button_close_box"]:visible').click()
            expect(message).to_be_hidden()
            if not menu.is_visible():
                menu = _open_export_menu(page)
            page.mouse.move(20, 300)
            menu.get_by_text(re.compile("^(Ошибка|Ссылка)$")).click(position={"x": 46, "y": 20})
        failure = page.get_by_text(error_text, exact=True)
        expect(success.or_(failure).first).to_be_visible(timeout=65_000)
        expect(success).to_be_visible()
        assert links == [doc.id]
        expect(menu.get_by_text("Скопировано", exact=True)).to_be_visible()
        page.screenshot(path=qa_artifact_dir / "success.png")
        if not popups:
            page.wait_for_event("popup", timeout=10_000)
        assert len(popups) == len(responses) == 1
        viewer = popups[0].frame_locator("iframe.PresentationFrame__iframe")
        expect(viewer.locator("body")).to_contain_text(marker, timeout=90_000)
        assert marker in str(doc.read()["slides"][-1])
        assert links == [doc.id]
        if case == "readers":
            _check_share_roles(popups[0], responses[0].json()["data"]["url"], marker, qa_artifact_dir,
                               browser_name, tmp_path_factory, primary_ui_role)
        popups[0].close()
        _verify_public_copy(page, responses[0], doc.id, doc.read())
    finally:
        page.remove_listener("request", observe)
        page.remove_listener("response", save_result)
        page.unroute("**/api/slider_web/export", intercept)
        print(case, "снимки", saves, "запросы ссылки", links)
        dispose_ui_document(doc)
