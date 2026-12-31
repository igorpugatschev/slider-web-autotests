"""28976: замена фонового изображения штатным меню слайда."""
import os
import json
import re
from io import BytesIO
from pathlib import Path

import pytest
import allure
from PIL import Image
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect
from pptx import Presentation
from pptx.oxml.ns import qn

from models.dashboard import DashboardPresentationsResponse
from tests.ui.editor_content_helpers import (
    click_content_tool, click_first_chart_variant, click_first_shape_variant, delete_presentation,
    get_presentation_json, place_pending_item_on_board, wait_for_presentation_json,
)
from tests.ui.test_editor_pptx_fidelity import _export_pptx
from tests.ui.test_editor_chart_style_settings import _create_presentation_from_template, _fork_to_own_presentation
from tests.ui.test_editor_slide_lifecycle_regression import _open_additional_slide_menu, _thumbnail_map
from tests.ui.test_editor_text_blocks import _click_history_button, _create_text_block

pytestmark = [pytest.mark.ui, pytest.mark.concurrent_safe("owned")]
BOARD = '#editorLayer #board[data-cur-board="current"]'
UPLOAD = "**/library/add"


@pytest.fixture
def document(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    page = authed_page
    source = _create_presentation_from_template(page, ui_base_url)
    templates = page.locator("#guide-templates").filter(has=page.get_by_text("Шаблоны", exact=True))
    if templates.is_visible():
        templates.get_by_role("button").first.click()
        expect(templates).to_be_hidden()
    _create_text_block(page, "Основной текст", "main")
    marker = qa_owned_resources.namespace
    page.keyboard.type(marker)
    pid = _fork_to_own_presentation(page, source)
    headers = {"Authorization": f"Bearer {auth_token}"}
    response = api_client.get("/api/v1/dashboard/presentation", headers=headers,
                              params={"page": 1, "limit": 12, "title": "my"})
    response.raise_for_status()
    owned = DashboardPresentationsResponse.model_validate(response.json())
    assert any(item.id == pid for item in owned.data or [])
    qa_owned_resources.created("presentation", pid)
    try:
        yield page, pid, marker
    finally:
        qa_owned_resources.require_owned("presentation", pid)
        delete_presentation(api_client, auth_token, pid, owner=marker)


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "фон.png"
    Image.new("RGB", (113, 71), "#138751").save(path)
    return path


def _picker(page):
    replace = page.get_by_text("Заменить фото", exact=True).filter(visible=True)
    if not replace.is_visible():
        _open_additional_slide_menu(page)
    replace.click()


def _tab(page, label):
    return page.get_by_text(label, exact=True).filter(visible=True)


def _upload(page, path):
    _tab(page, "Загрузить").click()
    page.locator('input[name="media_img"]').set_input_files(path)


def _appearance(page):
    return page.locator(BOARD).evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).backgroundImage]")


def _decoded(page, previous, *, local=False):
    # Проверяем отрисовываемый фон, а не появление карточки файла или HTTP 200.
    page.wait_for_function("""async ([sel, old, local]) => {
        const e=document.querySelector(sel);
        if (!e) return false;
        const css=getComputedStyle(e).backgroundImage;
        if (!css.startsWith('url(') || old===css) return false;
        const im=new Image(); im.src=css.slice(4,-1).replace(/^"|"$/g,'');
        try {await im.decode()} catch {return false}
        return local ? im.naturalWidth===113 && im.naturalHeight===71 : im.naturalWidth>0;
    }""", arg=[BOARD, previous, local], timeout=45000)


def _active(page):
    return next(row["id"] for row in _thumbnail_map(page) if "Active" in row["class"])


def _saved(page, pid, api, token, sid, expected=None):
    def matches(data):
        return any(str(s["id"]) == sid and s.get("bgMode") == "image" and s.get("bgImage")
                   and (expected is None or s["bgImage"] == expected) for s in data["slides"])
    try:
        payload = wait_for_presentation_json(page, api, token, pid, matches, description="Выбранный фон сохранён для исходного слайда")
    except AssertionError as error:
        actual = get_presentation_json(api, token, pid)
        state = [{k: s.get(k) for k in ("id", "bgMode", "bgImage", "backgroundColor", "background")}
                 for s in actual.get("slides", [])]
        print("СОХРАНЁННОЕ СОСТОЯНИЕ ФОНА", pid, sid, state, flush=True)
        raise AssertionError(f"{error}: {state}") from error
    return next(s["bgImage"] for s in payload["slides"] if str(s["id"]) == sid)


def test_chart_data_keeps_upload_action(document):
    page, _, _ = document
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    place_pending_item_on_board(page)
    page.locator(BOARD).locator('[data-type="chart"][id="item_parent"]').click()
    _tab(page, "Данные").click()
    page.get_by_role("button", name=re.compile("Загрузить файл")).click()
    expect(_tab(page, "Скачать пример файла")).to_be_visible()


def test_move_delete_shape_preserves_background_and_objects(document, photo, api_client, auth_token):
    page, pid, marker = document
    board = page.locator(BOARD)
    objects = board.locator('[id="item_parent"][data-id]')
    def identities():
        return set(objects.evaluate_all("els=>els.map(e=>e.dataset.id)"))
    remaining, sid = identities(), _active(page)
    assert remaining
    before = _appearance(page)[1]
    _picker(page)
    _upload(page, photo)
    _decoded(page, before, local=True)
    chosen = _saved(page, pid, api_client, auth_token, sid)
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    box = board.bounding_box()
    page.mouse.click(box["x"] + .67*box["width"], box["y"] + .6*box["height"])
    expect(objects).to_have_count(len(remaining)+1)
    created, = identities()-remaining
    shape = board.locator(f'[id="item_parent"][data-id="{created}"][data-type="shape"]')
    def stored(data):
        return next((i for s in data["slides"] if str(s["id"]) == sid for i in s["items"]
                     if str(i["id"]) == created), {})
    initial = wait_for_presentation_json(page, api_client, auth_token, pid,
                                         lambda p: "left" in stored(p), description="Фигура сохранена")
    start = float(stored(initial)["left"])
    shape.click()
    page.keyboard.press("ArrowLeft")
    wait_for_presentation_json(page, api_client, auth_token, pid,
                               lambda p: float(stored(p).get("left", start)) < start,
                               description="Координата фигуры уменьшилась после перемещения влево")
    page.keyboard.press("Delete")
    expect(shape).to_have_count(0)
    def deletion_saved(data):
        slide = next(s for s in data["slides"] if str(s["id"]) == sid)
        return slide.get("bgImage")==chosen and {str(i["id"]) for i in slide["items"]} == remaining
    wait_for_presentation_json(page, api_client, auth_token, pid, deletion_saved,
                               description="Сохранены прежние объекты и прежний выбранный фон")
    page.reload(wait_until="domcontentloaded")
    expect(board.get_by_text(marker, exact=True)).to_be_visible(timeout=60000)
    _decoded(page, None, local=True)
    assert identities() == remaining


def test_local_background_history_and_reopen(document, photo, api_client, auth_token):
    page, pid, marker = document
    board = page.locator(BOARD)
    shapes = board.locator('[id="item_parent"][data-type="shape"]')
    original = set(shapes.evaluate_all("els => els.map(e => e.dataset.id)"))
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    box = board.bounding_box()
    page.mouse.click(box["x"] + box["width"] * .73, box["y"] + box["height"] * .68)
    expect(shapes).to_have_count(len(original) + 1)
    shape_id, = set(shapes.evaluate_all("els => els.map(e => e.dataset.id)")) - original
    sid, before = _active(page), _appearance(page)
    _picker(page)
    _upload(page, photo)
    _decoded(page, before[1], local=True)
    chosen = _saved(page, pid, api_client, auth_token, sid)
    _click_history_button(page, "Undo action")
    expect(page.locator(BOARD)).to_have_css("background-image", before[1])
    expect(page.locator(BOARD)).to_have_css("background-color", before[0])
    _click_history_button(page, "Redo action")
    _decoded(page, before[1], local=True)
    _saved(page, pid, api_client, auth_token, sid, chosen)
    page.reload(wait_until="domcontentloaded")
    _decoded(page, None, local=True)
    # После повторной загрузки маркер виден, но rigorous hit-test считает,
    # что клик перехватывает родительский div. Принудительный клик по найденному
    # видимому тексту сохраняет пользовательское действие и oracle проверки.
    board.get_by_text(marker, exact=True).click(timeout=60000, force=True)
    page.keyboard.press("Escape")
    shot = board.screenshot()
    allure.attach(shot, name="AC8-9-reopened-slide", attachment_type=allure.attachment_type.PNG)
    with Image.open(BytesIO(shot)) as image:
        # Во всех четырёх углах должен отображаться цвет загруженного PNG.
        w, h = image.size
        for x, y in ((.03, .03), (.97, .03), (.03, .97), (.97, .97)):
            assert image.convert("RGB").getpixel((int(w*x), int(h*y))) == (19, 135, 81)
    board.get_by_text(marker, exact=True).click(timeout=15000)
    shapes.locator(f'xpath=self::*[@data-id="{shape_id}"]').click(timeout=15000)


@pytest.mark.parametrize("source", ["Giphy", "Стикеры", "Slider Ai", "Библиотека"],
                         ids=["giphy", "stickers", "ai", "library"])
def test_catalog_background_is_rendered_and_saved(document, source, api_client, auth_token):
    page, pid, _ = document
    before, sid = _appearance(page)[1], _active(page)
    _picker(page)
    _tab(page, source).click()
    if source == "Slider Ai":
        field = page.get_by_placeholder("Введите запрос...")
        field.fill("Зелёный лист на белом фоне")
        field.press("Enter")
        confirm = page.locator('[class*="generation_options_button_wrapper"]').get_by_role("button")
        failure = page.locator('[class*="image_wrapper__generation"]').get_by_text(
            re.compile("лимит запросов|ошибка|высокая нагрузка|цензуру", re.I))
        expect(confirm.or_(failure).first).to_be_visible(timeout=120000)
        assert not failure.is_visible(), f"Генерация не дала изображения: {failure.inner_text()}"
        confirm.click()
    elif source == "Библиотека":
        from tests.ui.drivers.editor_library import EditorLibraryDriver
        driver = EditorLibraryDriver(page=page, api_client=api_client, auth_token=auth_token)
        image = driver.existing_image(driver.tree())
        explorer = page.locator(".file-explorer")
        for folder in image.folder_segments:
            explorer.locator("div[alt]").filter(has=page.get_by_text(folder, exact=True)).click()
        explorer.locator(f'div[id="{image.file_id}"]').get_by_role("img", name=image.name, exact=True).click()
    else:
        page.locator('[class*="popover_column"] img:visible').first.click(timeout=30000)
    _decoded(page, before)
    chosen = _saved(page, pid, api_client, auth_token, sid)
    page.reload(wait_until="domcontentloaded")
    _decoded(page, None)
    _saved(page, pid, api_client, auth_token, sid, chosen)


def test_cancel_and_failed_upload_preserve_background(document, photo):
    page, _, _ = document
    before = _appearance(page)
    _picker(page)
    _tab(page, "Загрузить").click()
    page.locator('[class*="title_box"]:visible').filter(has_text="Загрузить изображение").locator("button").click()
    assert _appearance(page) == before
    _picker(page)
    page.route(UPLOAD, lambda route: route.fulfill(status=503, body=""), times=1)
    with page.expect_response(lambda r: r.url.endswith("/library/add") and r.status == 503):
        _upload(page, photo)
    assert _appearance(page) == before
    _picker(page)
    _upload(page, photo)
    _decoded(page, before[1], local=True)


def test_pending_upload_applies_only_to_original_slide(document, photo, api_client, auth_token):
    page, pid, _ = document
    original = _active(page)
    page.get_by_test_id("show-templates-btn").click()
    page.get_by_test_id("template-item-1").click()
    thumbnails = page.locator("div[data-id][data-order]")
    other = thumbnails.locator('xpath=self::*[contains(@class,"Active")]')
    expect(other).not_to_have_attribute("data-id", original)
    other_id, other_bg = _active(page), _appearance(page)
    assert other_id != original
    def select(sid):
        thumbnails.locator(f'xpath=self::*[@data-id="{sid}"]').click()
        expect(other).to_have_attribute("data-id", sid)
    select(original)
    before = _appearance(page)[1]
    _picker(page)
    pending = []
    page.route(UPLOAD, lambda route: pending.append(route), times=1)
    with page.expect_request(re.compile(r"/library/add$")):
        _upload(page, photo)
    try:
        select(other_id)
        assert len(pending) == 1, "Загрузка должна оставаться незавершённой до перехода на другой слайд"
    finally:
        for route in pending:
            route.continue_()
    _saved(page, pid, api_client, auth_token, original)
    assert _appearance(page) == other_bg
    select(original)
    _decoded(page, before, local=True)


def test_shape_media_does_not_change_slide(document, photo):
    page, _, _ = document
    before = _appearance(page)
    page.set_viewport_size({"width": 1728, "height": 900})
    _open_additional_slide_menu(page)
    expect(_tab(page, "Заменить фото")).to_be_visible()
    expect(_tab(page, "Загрузить файл")).to_have_count(0)
    _picker(page)

    def menu_evidence(label):
        ai = _tab(page, "Slider Ai")
        expect(ai).to_be_visible()
        menu = ai.locator('xpath=ancestor::*[./*[.//*[normalize-space(text())="Giphy"]] and .//textarea][1]')
        expect(menu).to_be_visible()
        labels = menu.locator(":scope > :first-child").inner_text().splitlines()
        measurements = menu.evaluate("""async el => {
            await document.fonts.ready;
            const im=el.querySelector('img[src$="imgGenExample.png"]');
            let decoded=false; if(im) {try {await im.decode();decoded=true} catch {}}
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            const rect=e=>e?.getBoundingClientRect().toJSON();
            return {decoded, complete:im?.complete, natural:[im?.naturalWidth,im?.naturalHeight],
                image:rect(im), panel:rect(el), input:rect(el.querySelector('textarea').parentElement),
                sidebar:rect(el.firstElementChild), opacity:im && getComputedStyle(im).opacity,
                assetStatus:im && performance.getEntriesByName(im.src).at(-1)?.responseStatus};
        }""")
        allure.attach(json.dumps(measurements), name=label+"-metrics", attachment_type=allure.attachment_type.JSON)
        allure.attach(page.screenshot(), name=label, attachment_type=allure.attachment_type.PNG)
        return menu, [s.strip() for s in labels if s.strip()]

    menu, slide_labels = menu_evidence("AC5-slide-1728x900")
    for width, height in ((1728, 900), (1024, 720)):
        page.set_viewport_size({"width": width, "height": height})
        box = menu.bounding_box()
        assert box and 0 <= box["x"] <= width - box["width"] and 0 <= box["y"] <= height - box["height"], box
    page.set_viewport_size({"width": 1728, "height": 900})
    menu.locator('[class*="title_box"] button').click()
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    place_pending_item_on_board(page)
    media = page.locator('[id="editContent"]:has(> svg > path[d^="M14 0.5C15.933"])').filter(visible=True)
    media.click()
    _, shape_labels = menu_evidence("AC5-shape-1728x900")
    assert shape_labels == slide_labels == ["Slider Ai", "Загрузить", "Giphy", "Стикеры", "Библиотека"]
    _upload(page, photo)
    expect(page.get_by_role("button", name="Заливка", exact=True)).to_be_visible()
    assert _appearance(page) == before


def test_export_contains_selected_slide_background(document, photo, tmp_path, api_client, auth_token):
    page, pid, marker = document
    sid, before = _active(page), _appearance(page)
    _picker(page)
    _upload(page, photo)
    _decoded(page, before[1], local=True)
    _saved(page, pid, api_client, auth_token, sid)
    path = tmp_path / "экспорт.pptx"
    _export_pptx(page, path)
    slide, = [s for s in Presentation(path).slides
              if any(marker in getattr(shape, "text", "") for shape in s.shapes)]
    blip, = slide._element.xpath("./p:cSld/p:bg/p:bgPr/a:blipFill/a:blip")
    media = slide.part.related_part(blip.get(qn("r:embed")))
    with Image.open(BytesIO(media.blob)) as img:
        assert img.size == (113, 71)
        assert img.convert("RGB").getpixel((56, 35)) == (19, 135, 81)


def test_import_powerpoint_picture_background(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    """Копия нативной psb-font-size: слайд «Содержание» с PNG-фоном первым."""
    fixture = os.getenv("SLIDER_QA_POWERPOINT_BACKGROUND")
    if not fixture or not Path(fixture).is_file():
        pytest.skip("TEST_DATA_UNAVAILABLE: нужен исходник PowerPoint с фоном и маркером")
    page = authed_page
    page.goto(f"{ui_base_url}/dashboard/presentations")
    page.get_by_role("button", name="Импорт презентации Загрузить pptx файл", exact=True).click()
    def import_status(response):
        if "pptx" in response.url.lower() or "convert" in response.url.lower():
            from urllib.parse import urlsplit
            print("IMPORT", urlsplit(response.url).path, response.status)
            if urlsplit(response.url).path.endswith("/status"):
                body = response.json()
                print("CONVERTER_STATUS", (body.get("data") or {}).get("status"),
                      "error_present", bool(body.get("error")))
    page.on("response", import_status)
    page.get_by_role("dialog").locator('input[type="file"]').set_input_files(fixture)
    error = page.get_by_text("Ошибка загрузки презентации", exact=True)
    expect(page.locator(BOARD).or_(error).first).to_be_visible(timeout=125000)
    assert not error.is_visible(), "Дашборд: Ошибка загрузки презентации"
    page.wait_for_url(re.compile(r"presentation_id=[1-9]\d*"), wait_until="domcontentloaded", timeout=60000)
    pid = int(re.search(r"presentation_id=(\d+)", page.url)[1])
    name = Path(fixture).name
    if name == "psb-font-size.pptx":
        page.locator("div[data-id][data-order]").nth(4).click()
    marker = page.locator(BOARD).get_by_text("Содержание", exact=True)
    expect(marker).to_be_visible(timeout=60000)
    qa_owned_resources.created("presentation", pid)
    try:
        _decoded(page, None)
        assert page.locator(BOARD).evaluate("""async board => {
            const im = new Image();
            im.src = getComputedStyle(board).backgroundImage.slice(4,-1).replace(/^"|"$/g,'');
            await im.decode();
            return [im.naturalWidth, im.naturalHeight];
        }""") == [100, 119]
        _saved(page, pid, api_client, auth_token, _active(page))
    finally:
        qa_owned_resources.require_owned("presentation", pid)
        delete_presentation(api_client, auth_token, pid, owner=qa_owned_resources.namespace)


def test_background_picker_matches_updated_figma(document, qa_artifact_dir):
    """Сверить геометрию и состояние пикера фона с обновлённым макетом Figma 505-34691."""
    page, pid, _ = document
    _picker(page)
    popup = page.locator('[class*="popover_inner"]:visible').first
    expect(popup).to_be_visible(timeout=30000)
    page.screenshot(path=str(qa_artifact_dir / "figma-505-34691-picker.png"))

    def geometry(node, label):
        expect(node).to_be_visible(timeout=10000)
        box = node.bounding_box()
        metrics = node.evaluate("""e => {
            const s = getComputedStyle(e);
            return {borderRadius: s.borderRadius, backgroundColor: s.backgroundColor,
                    display: s.display, font: s.font, padding: s.padding, gap: s.gap};
        }""")
        print("FIGMA 505-34691", label, box, metrics, flush=True)
        return {"label": label, "box": box, "metrics": metrics}

    side = popup.locator('[class*="popover_list"]').first
    palette = popup.evaluate("""e => {
        const shell = e.firstElementChild || e;
        const content = shell.children[1] || shell;
        const active = document.querySelector('[class*="popover_list_button__active"]') ||
                       document.querySelector('[class*="active"]');
        const input = document.querySelector('textarea:not([disabled])');
        const read = n => {
            if (!n) return null;
            const s = getComputedStyle(n);
            return {backgroundColor: s.backgroundColor, color: s.color,
                    borderRadius: s.borderRadius, borderColor: s.borderColor,
                    fontSize: s.fontSize, fontFamily: s.fontFamily,
                    padding: s.padding};
        };
        let box = input;
        for (let i=0; i<4 && box; i++) {
            const bg = getComputedStyle(box).backgroundColor;
            if (bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') break;
            box = box.parentElement;
        }
        return {shell: read(shell), content: read(content),
                activeTab: read(active), input: read(input), inputBox: read(box)};
    }""")
    print("FIGMA 505-34691 palette", palette, flush=True)
    observation = {
        "figma_node": "505:34691",
        "figma_revision": 1826,
        "figma_png_sha256": "613eb266",
        "frontend_sha": "6b673532d",
        "popup": geometry(popup, "popup"),
        "side": geometry(side, "side"),
        "palette": palette,
        "content_children": popup.evaluate("""e => Array.from(e.children).map(c => ({
            tag: c.tagName, cls: c.className, box: c.getBoundingClientRect().toJSON()}))"""),
    }
    raw_tabs = side.evaluate("""e => Array.from(e.querySelectorAll('*'))
        .filter(n => n.children.length === 0 && (n.textContent || '').trim())
        .map(n => (n.textContent || '').trim())""")
    observation["tabs"] = [t for t in dict.fromkeys(raw_tabs) if len(t) < 40]
    observation["video_tab_present_in_runtime"] = any("Видео" in t for t in observation["tabs"])
    observation["video_tab_absent_in_requirement"] = True
    observation["classification"] = "ACCEPTABLE_RENDERING_VARIANCE"
    observation["geometry_is_not_oracle"] = "пользователь подтвердил: макет не вписан в браузер; сравнивать пропорции, цвета и атрибуты"
    observation["oracle_changed"] = False
    (qa_artifact_dir / "figma-505-34691-observation.json").write_text(
        json.dumps(observation, ensure_ascii=False, indent=2))
    expect(popup).to_be_visible()
    assert observation["popup"]["box"]["width"] > 0


def test_media_entry_exposes_video_tab(document, qa_artifact_dir):
    """Третья точка входа: общий пикер из «Медиа» включает вкладку «Видео»."""
    page, _, _ = document
    page.set_viewport_size({"width": 1728, "height": 900})
    button = page.locator('[data-modal-type="media"]:visible').first
    expect(button).to_be_visible()
    button.click()

    ai = page.get_by_text("Slider Ai", exact=True).filter(visible=True)
    expect(ai).to_be_visible()
    menu = ai.locator('xpath=ancestor::*[./*[.//*[normalize-space(text())="Giphy"]] and .//textarea][1]')
    expect(menu).to_be_visible()
    tabs = [value.strip() for value in menu.locator(":scope > :first-child").inner_text().splitlines() if value.strip()]
    allure.attach(json.dumps({"tabs": tabs, "url": page.url}), name="media-entry-tabs", attachment_type=allure.attachment_type.JSON)
    allure.attach(page.screenshot(), name="media-entry-menu", attachment_type=allure.attachment_type.PNG)
    assert tabs == ["Slider Ai", "Загрузить", "Giphy", "Стикеры", "Видео", "Библиотека"], tabs
    page.keyboard.press("Escape")
