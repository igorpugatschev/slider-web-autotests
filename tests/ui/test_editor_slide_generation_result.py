"""29472: генерация презентации, создание слайда и заполнение существующего."""
import json
import os
from contextlib import suppress
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_text_blocks import _select_text_frame
from tests.ui.helpers.editor_entry import open_presentation
from tests.ui.helpers.ui_owned_document import close_templates_panel, create_ui_document, dispose_ui_document
from tests.ui.test_editor_generation_mvp import _strings
from utils.ai_quality.invariants import evaluate_invariants
from utils.api_steps import authorized_get


def test_designer_deck(authed_page, ui_base_url, api_client, auth_token, qa_artifact_dir):
    """Собственный пустой документ с исходными макетами, без слайдов примера."""
    prompt = os.getenv("QA_DESIGN_PROMPT")
    if not prompt:
        pytest.skip("Нужны текст дизайнеров и доступная автору копия макетов")
    source_id = int(os.environ["QA_LAYOUT_SOURCE"])
    source = get_presentation_json(api_client, auth_token, source_id)
    layouts = source["templateList"]
    assert len(layouts) == int(os.environ["QA_LAYOUT_COUNT"])
    page = authed_page
    doc = create_ui_document(page, ui_base_url, api_client, auth_token, personal_source=source_id)
    assert doc.id != source_id
    facts = {"source": source_id, "document": doc.id, "layouts": len(layouts), "errors": []}
    try:
        blank = doc.read()
        assert len(blank["slides"]) == 1
        actual = blank["templateList"]
        if isinstance(actual, str):
            actual = json.loads(actual)
        assert [t["id"] for t in actual] == [t["id"] for t in layouts]
        _select_text_frame(page, doc.text_id)
        page.keyboard.press("Delete")
        wait_for_presentation_json(page, api_client, auth_token, doc.id,
                                   lambda d: not d["slides"][0]["items"],
                                   description="Маркер удалён с рабочей копии через UI")
        facts["clean"] = True
        page.on("response", lambda r: facts["errors"].append([r.status, urlsplit(r.url).path[:100]])
                if r.status >= 400 else None)
        page.goto(f"{ui_base_url.rstrip('/')}/dashboard/edit_pres?presentation_id={doc.id}",
                  wait_until="domcontentloaded", timeout=90000)
        page.locator("#editorLayer").wait_for(timeout=90000)
        page.locator("#initial-loader").wait_for(state="hidden", timeout=90000)
        close_templates_panel(page)
        expect(page.locator('#editorLayer #board[data-cur-board="current"] [data-item-id]')).to_have_count(0)
        assert not doc.read()["slides"][0]["items"]
        page.screenshot(path=qa_artifact_dir / "clean.png")
        page.get_by_role("button", name="Создать", exact=True).click()
        page.get_by_text("Презентацию", exact=True).click()
        field = page.locator("textarea#editContent:visible")
        unavailable = page.get_by_text("Шаблоны не найдены", exact=True)
        expect(field.or_(unavailable).first).to_be_visible(timeout=30000)
        assert not unavailable.is_visible(), "В наборе нет подходящих макетов для генерации"
        field.fill(prompt, timeout=30000)
        assert field.input_value() == prompt.replace("\r\n", "\n")
        page.locator("#guide-create-presentation-picture").get_by_text("Библиотека", exact=True).click()
        page.get_by_text("Использовать все изображения", exact=True).click()
        page.screenshot(path=qa_artifact_dir / "request.png")
        page.locator("#guide-create-presentation-btn").click()
        final = page.locator("#guide-create-presentation-final-btn")
        expect(final).to_be_enabled(timeout=300000)
        facts["cards"] = page.locator('[class*="cardNumber"]').count()
        (qa_artifact_dir / "prepared.json").write_text(json.dumps(facts))
        page.screenshot(path=qa_artifact_dir / "structure.png")
        final.click()
        expect(final).to_be_hidden(timeout=30000)
        expect(page.locator("#guide-create-presentation")).to_be_enabled(timeout=900000)
        (qa_artifact_dir / "before.json").write_text(json.dumps(doc.read()["slides"], ensure_ascii=False))
        page.screenshot(path=qa_artifact_dir / "generated.png")
        partial = page.get_by_text("Презентация создана частично", exact=True)
        if partial.is_visible():
            facts["partial"] = page.get_by_text("Не удалось завершить слайды:", exact=False).first.inner_text()
            page.get_by_role("button", name="Понятно").click(timeout=90000)
            expect(partial).to_be_hidden(timeout=30000)
        facts["ui_count"] = page.locator("#slide-list-container [data-order]").count()
        back = page.get_by_role("button").first
        bounds = back.bounding_box(timeout=90000)
        assert bounds and bounds["x"] < 80 and bounds["y"] < 80
        back.click(timeout=90000)
        page.wait_for_url("**/dashboard/presentations**", timeout=120000)
        saved = doc.read()["slides"]
        facts["count"] = len(saved)
        (qa_artifact_dir / "slides.json").write_text(json.dumps(saved, ensure_ascii=False))
        texts = [" ".join(_strings(s)) for s in saved]
        facts["quality"] = [[c.as_dict() for c in evaluate_invariants(
            ["non_empty", "not_identical"], text, source=prompt)] for text in texts]
        page.goto(f"{ui_base_url.rstrip('/')}/dashboard/edit_pres?presentation_id={doc.id}",
                  wait_until="domcontentloaded", timeout=90000)
        page.locator("#editorLayer").wait_for(timeout=90000)
        page.locator("#initial-loader").wait_for(state="hidden", timeout=90000)
        close_templates_panel(page)
        board = page.locator('#editorLayer #board[data-cur-board="current"]')
        for index in range(1, len(saved) + 1):
            page.locator(f'#slide-list-container [data-order="{index}"] [class*="slidePreview"]').first.click()
            expect(board).to_be_visible()
            title = next((t.strip() for t in _strings(saved[index - 1]) if len(t.strip()) > 7), "")
            if title:
                expect(board).to_contain_text(title, timeout=30000)
            board.screenshot(path=qa_artifact_dir / f"slide-{index:02}.png")
        reopened = doc.read()["slides"]
        (qa_artifact_dir / "reopened.json").write_text(json.dumps(reopened, ensure_ascii=False))
        facts["reopened"] = texts == [" ".join(_strings(s)) for s in reopened]
        if os.getenv("QA_READER") == "1":
            from tests.ui.test_editor_pdf_export_settings import _open_export_menu
            menu = _open_export_menu(page)
            page.mouse.move(20, 300)
            with page.expect_response(lambda r: urlsplit(r.url).path == "/api/v1/presentation/link", timeout=90000) as link:
                menu.get_by_text("Ссылка", exact=True).click(position={"x": 46, "y": 20})
            url = link.value.json()["data"]["url"]
            assert urlsplit(url).hostname == urlsplit(ui_base_url).hostname
            guest = page.context.browser.new_context()
            try:
                reader = guest.new_page()
                reader.goto(url)
                frame = reader.frame_locator("iframe.PresentationFrame__iframe")
                expect(frame.locator("#parent #board")).to_contain_text("облач", ignore_case=True, timeout=90000)
                expect(frame.locator("#editorLayer:visible, [contenteditable=true]:visible")).to_have_count(0)
                reader.screenshot(path=qa_artifact_dir / "reader.png")
                facts["reader"] = True
            finally:
                guest.close()
        assert "partial" not in facts and facts["reopened"] and len(saved) == 14
        assert len(set(texts)) == 14 and all(c["ok"] for row in facts["quality"] for c in row)
    except Exception:
        if not page.is_closed():
            with suppress(Exception):
                page.screenshot(path=qa_artifact_dir / "failure.png", timeout=10000)
        raise
    finally:
        (qa_artifact_dir / "deck.json").write_text(json.dumps(facts, ensure_ascii=False))
        dispose_ui_document(doc)


def test_generation_library_inventory(api_client, auth_token, qa_artifact_dir):
    """Проверка доступных автору ресурсов без сохранения имён и ссылок на файлы."""
    response = authorized_get(api_client, "/api/v3/library/tree", auth_token)
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"]
    pending = [payload["data"]["tree"]]
    names = []
    while pending:
        node = pending.pop()
        pending.extend(v for k, v in node.items() if k.startswith("dir-") and isinstance(v, dict))
        for file in node.get("files") or []:
            if isinstance(file, dict) and not (file.get("src") or file.get("link")):
                continue
            name = (file.get("name_file") or file.get("src")) if isinstance(file, dict) else file
            if name and name not in ("default_icon.svg", "1_bit.png", "exclude_from_library"):
                names.append(name.casefold())
    terms = ("yandex", "яндекс", "cloud", "облак", "datalens", "платформа", "помощник", "rostic")
    inventory = {"files": len(names), "matches": {t: sum(t in n for n in names) for t in terms}}
    (qa_artifact_dir / "inventory.json").write_text(json.dumps(inventory, ensure_ascii=False))
    assert names, "Для генерации нет файлов с читаемыми названиями"


def test_generation_catalog(authed_page, ui_base_url, qa_artifact_dir):
    """Проверить каталог до ввода запроса, без подмены исходного шаблона."""
    page = authed_page
    errors = []
    page.on("pageerror", lambda e: errors.append(["pageerror", e.name]))
    page.on("response", lambda r: errors.append([r.status, urlsplit(r.url).path[:100]])
            if r.status >= 400 else None)
    page.on("requestfailed", lambda r: errors.append([r.failure, urlsplit(r.url).path[:100]]))
    page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
    expect(page.locator('a[href*="edit_pres?presentation_id="]').first).to_be_visible(timeout=60000)
    page.get_by_role("button", name="Создать с ИИ Создать презентацию с помощью ИИ", exact=True).click()
    expect(page.get_by_text("Выберите шаблон", exact=True).first).to_be_visible()
    page.get_by_text("Готовые шаблоны", exact=True).click()
    images = page.locator('img[src*="basic_template"]')
    expect(images.first).to_be_visible(timeout=30000)
    page.screenshot(path=qa_artifact_dir / "catalog.png")
    (qa_artifact_dir / "entry.json").write_text(json.dumps({
        "images": images.count(), "errors": errors}, ensure_ascii=False))
    expect(page.get_by_text("Продолжить с этим шаблоном", exact=True)).to_be_visible()
    page.get_by_role("button", name="Продолжить с этим шаблоном", exact=True).click()
    form = page.locator('iframe[src*="/dashboard/create_ai"]').content_frame
    expect(form.locator("textarea#editContent")).to_be_visible(timeout=60000)
    form.locator("#guide-create-presentation-picture").get_by_text("Библиотека", exact=True).click()
    expect(form.get_by_text("Использовать все изображения", exact=True)).to_be_visible()
    page.screenshot(path=qa_artifact_dir / "library.png")


@pytest.mark.parametrize("mode", ["open", "topic", "fill", "one", "overflow"])
def test_slide_result_survives_reopen(authed_page, ui_base_url, api_client, auth_token,
                                      qa_artifact_dir, mode):
    page = authed_page
    network = []
    access = []

    def observe(response):
        path = urlsplit(response.url).path
        if response.status >= 400 or response.request.resource_type in ("xhr", "fetch"):
            network.append([response.status, path[:120]])
        if path not in ("/api/rest_presentation", "/api/v1/auth/refresh"):
            return
        access.append((response.status, path))
        if access[-3:] == [(403, "/api/rest_presentation"), (200, "/api/v1/auth/refresh"),
                           (403, "/api/rest_presentation")]:
            page.close(reason="Повторный отказ чтения презентации после обновления авторизации")

    page.on("response", observe)
    page.on("requestfailed", lambda r: network.append([r.failure, urlsplit(r.url).path[:120]]))
    page.on("pageerror", lambda err: network.append(["pageerror", err.name]))
    page.on("console", lambda msg: network.append(["console", msg.type])
            if msg.type == "error" else None)
    doc = None
    fill = mode in ("fill", "overflow")
    count = 2
    prompt = ("План поставки: 12 коробок в понедельник, 24 коробки в пятницу. "
              "Сохрани оба количества и дни недели." if fill else "Сортировка отходов")
    terms = ("12", "24", "понедельник", "пятниц") if fill else ("сортиров", "отход")
    if mode == "one":
        prompt = "Поставка: в среду отгрузили 37 коробок. Сохрани этот единственный факт."
        terms = ("37", "сред", "короб")
    elif mode == "overflow":
        prompt = ("Поставки: в понедельник 12 коробок, во вторник 23 коробки, "
                  "в среду 34 коробки, в пятницу 45 коробок. Сохрани все четыре поставки.")
        terms = ("12", "понедельник", "23", "вторник", "34", "сред", "45", "пятниц")
    try:
        source = os.getenv("QA_LAYOUT_SOURCE")
        personal = int(source) if source else None
        doc = create_ui_document(page, ui_base_url, api_client, auth_token, personal_source=personal)
        expect(page.locator("#initial-loader")).to_be_hidden()
        expect(page.locator("#editorLayer #board[data-cur-board='current']")).to_be_visible()
        # Старый URL может получить один отказ и перейти на отдельный API шаблона.
        if (403, "/api/rest_presentation") in access:
            assert access.count((403, "/api/rest_presentation")) == 1, access
            assert any(status == 200 and path.startswith("/api/v2/template-source/")
                       for status, path in network), network
        (qa_artifact_dir / "opened.json").write_text(json.dumps({
            "document": doc.id, "requests": network}, ensure_ascii=False))
        if mode == "open":
            assert doc.read()["slides"]
            return
        second = page.locator('#slide-list-container [data-order="2"] [class*="slidePreview"]').first
        draft = doc.read()
        original = list(_strings(draft["slides"][0]))
        if personal:
            assert doc.id != personal and len(draft["slides"]) == 1
            layouts = draft["templateList"]
            if isinstance(layouts, str):
                layouts = json.loads(layouts)
            source_layouts = get_presentation_json(api_client, auth_token, personal)["templateList"]
            assert [t["id"] for t in layouts] == [t["id"] for t in source_layouts]
        if fill:
            # Свободные поля макета сохраняются при потере фокуса в отличие от пустого текста.
            layout = 3
            if personal:
                layout = next(t["id"] for t in layouts
                              if "Базовый слайд: 3 карточки +" in (t.get("aiInstruction") or ""))
            page.get_by_role("button", name="Добавить слайд", exact=True).click()
            page.locator("#guide-templates").get_by_test_id(f"template-item-{layout}").click(timeout=30000)
            second.click(timeout=30000)
            page.screenshot(path=qa_artifact_dir / "layout.png")
        page.locator('button#guide-create-presentation[data-modal-type="ai"]').click()
        page.locator("#choose_file_type").get_by_text("Слайд", exact=True).click()
        page.locator("textarea#editContent").fill(prompt)
        if fill:
            page.get_by_text("Заполнить текущий слайд", exact=True).first.click()
        button = page.locator("#guide-create-presentation-btn")
        expect(button).to_have_text("Заполнить текущий слайд" if fill else "Создать слайд")
        assert page.locator("textarea#editContent").input_value() == prompt
        page.screenshot(path=qa_artifact_dir / "request.png")
        button.click()
        if not fill:
            second.click(timeout=180000)
        board = page.locator('#editorLayer #board[data-cur-board="current"]')
        for term in terms:
            expect(board).to_contain_text(term, ignore_case=True, timeout=180000)
        page.screenshot(path=qa_artifact_dir / "generated.png")
        saved = wait_for_presentation_json(
            page, api_client, auth_token, doc.id,
            lambda p: len(p["slides"]) == count and all(
                term in " ".join(_strings(p["slides"][-1])).lower() for term in terms),
            description="Тема и факты сохранены на целевом слайде", timeout_ms=60000)
        assert list(_strings(saved["slides"][0])) == original
        text = list(_strings(saved["slides"][-1]))
        (qa_artifact_dir / "result.json").write_text(json.dumps(text, ensure_ascii=False))
        checks = evaluate_invariants(["non_empty", "language", "not_identical"],
                                     " ".join(text), source=prompt)
        (qa_artifact_dir / "quality.json").write_text(json.dumps(
            [check.as_dict() for check in checks], ensure_ascii=False))
        assert all(check.ok for check in checks), checks
        open_presentation(page, ui_base_url, doc.id)
        second.click(timeout=30000)
        for term in terms:
            expect(board).to_contain_text(term, ignore_case=True, timeout=20000)
        assert list(_strings(doc.read()["slides"][-1])) == text
        page.screenshot(path=qa_artifact_dir / "reopened.png")
    except Exception as failure:
        (qa_artifact_dir / "network.json").write_text(json.dumps(network, ensure_ascii=False))
        if fill and doc is not None:
            try:
                text = list(_strings(doc.read()["slides"][-1]))
                (qa_artifact_dir / "saved-text.json").write_text(json.dumps(text, ensure_ascii=False))
            except Exception as error:
                failure.add_note(f"Чтение слайда: {type(error).__name__}")
        if not page.is_closed():
            try:
                page.screenshot(path=qa_artifact_dir / "failure.png", timeout=5000)
                visible = page.locator('#editorLayer #board[data-cur-board="current"]').inner_text(timeout=3000)
                (qa_artifact_dir / "visible.txt").write_text(visible)
            except Exception as error:
                failure.add_note(f"Снимок редактора: {type(error).__name__}")
        raise
    finally:
        if doc is not None:
            dispose_ui_document(doc)
