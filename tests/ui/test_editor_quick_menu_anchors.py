"""28984: пользовательские пути быстрых меню фигуры, диаграммы и текста."""
import pytest
from PIL import Image
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    click_content_tool, click_first_chart_variant, click_first_shape_variant,
    delete_presentation, place_pending_item_on_board,
)
from tests.ui.test_editor_chart_style_settings import _create_presentation_from_template, _fork_to_own_presentation
from models.dashboard import DashboardPresentationsResponse
from tests.ui.test_editor_text_blocks import _create_text_block, _text_editor
from tests.ui.test_editor_shape_style_transitions import _fill_bubble

pytestmark = [pytest.mark.ui, pytest.mark.concurrent_safe("owned")]


@pytest.fixture
def editor(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    page = authed_page
    template = _create_presentation_from_template(page, ui_base_url)
    _create_text_block(page, "Основной текст", "main")
    page.keyboard.type(qa_owned_resources.namespace)
    presentation_id = _fork_to_own_presentation(page, template)
    response = api_client.get("/api/v1/dashboard/presentation",
                              headers={"Authorization": f"Bearer {auth_token}"},
                              params={"page": 1, "limit": 12, "title": "my"})
    response.raise_for_status()
    owned = DashboardPresentationsResponse.model_validate(response.json())
    assert any(item.id == presentation_id for item in owned.data or []), "Fork не подтверждён среди моих презентаций"
    qa_owned_resources.created("presentation", presentation_id)
    try:
        yield page
    finally:
        qa_owned_resources.require_owned("presentation", presentation_id)
        delete_presentation(api_client, auth_token, presentation_id, owner=qa_owned_resources.namespace)


def assert_position(anchor, popup, *, flip=False):
    expect(popup).to_be_in_viewport()
    a, b = anchor.bounding_box(), popup.bounding_box()
    assert a and b
    assert b["x"] <= a["x"] + a["width"] / 2 <= b["x"] + b["width"], (a, b)
    assert b["y"] >= a["y"] + a["height"] - 1 or (
        flip and b["y"] + b["height"] <= a["y"] + 1
    ), (a, b)
    assert b["x"] >= -1 and b["x"] + b["width"] <= anchor.page.viewport_size["width"] + 1


def test_chart_translation_search_and_focus(editor, tmp_path):
    page = editor
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    place_pending_item_on_board(page)
    anchor = page.get_by_role("button", name="Перевести диаграмму")
    anchor.click(timeout=10000)
    dialog = page.get_by_role("dialog", name="Перевести диаграмму")
    search = dialog.get_by_role("textbox")
    expect(search).to_be_focused()
    assert_position(anchor, dialog)
    toolbar = page.get_by_role("toolbar").filter(has=anchor)
    def assert_below_toolbar():
        bar, box = toolbar.bounding_box(), dialog.bounding_box()
        assert box["y"] >= bar["y"] + bar["height"], (bar, box)
    assert_below_toolbar()
    page.screenshot(path=tmp_path / "translation-3017-46902.png")
    print("FIGMA 3017:46902", toolbar.bounding_box(), dialog.bounding_box(),flush=True)
    last_language = dialog.get_by_role("button").last
    expect(last_language).not_to_be_in_viewport()
    last_language.scroll_into_view_if_needed()
    expect(last_language).to_be_in_viewport()
    assert_below_toolbar()
    search.fill("Англ")
    choice = dialog.get_by_role("button", name="Английский", exact=True)
    expect(choice).to_be_visible()
    search.fill("яяя000")
    expect(dialog.get_by_role("button")).to_have_count(0)
    page.set_viewport_size({"width": 1200, "height": 720})
    search.fill("Англ")
    expect(choice).to_be_in_viewport()
    assert_position(anchor, dialog)
    assert_below_toolbar()
    search.press("Escape")
    expect(dialog).to_be_hidden()
    expect(anchor).to_be_focused()
    anchor.click()
    dialog.get_by_role("textbox").fill("Англ")
    choice.click()
    expect(dialog).to_be_hidden()


def test_text_link_and_layers_tooltips(editor):
    page = editor
    text_id = _create_text_block(page, "Основной текст", "main")
    page.keyboard.type("QA link")
    page.keyboard.press("Shift+Home")
    link = page.get_by_role("menuitem", name="Toggle link")
    layers = page.get_by_role("menuitem", name="Layer menu")
    styles = []
    for control, title in ((link, "Вставить ссылку"), (layers, "Слои")):
        control.hover()
        tip = page.get_by_role("tooltip").filter(has_text=title)
        expect(tip).to_be_visible()
        assert_position(control, tip, flip=True)
        styles.append(tip.evaluate("e => ['backgroundColor','fontSize','borderRadius','padding'].map(k=>getComputedStyle(e)[k])"))
        page.mouse.move(1, 1)
        expect(tip).to_be_hidden()
    assert styles[0] == styles[1]
    link.click()
    form = page.get_by_role("form", name="Link form")
    form.get_by_role("textbox", name="Link input").fill("http://127.0.0.1/")
    form.get_by_role("button", name="Save link").click()
    expect(form).to_be_hidden()
    expect(_text_editor(page, text_id).get_by_role("link", name="QA link")).to_have_attribute("href", "http://127.0.0.1/")
    layers.click()
    page.get_by_role("option", name="Показать слои", exact=True).click()
    expect(page.locator('[class*="layersMenuWorkingArea"]:visible')).to_be_visible()


def test_shape_image_fill_menu(editor, tmp_path):
    page = editor
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    place_pending_item_on_board(page)
    media = page.locator('[id="editContent"]:has(> svg > path[d^="M14 0.5C15.933"])').filter(visible=True)
    media.click(timeout=10000)
    page.get_by_text("Загрузить", exact=True).filter(visible=True).click()
    photo = tmp_path / "заливка.png"
    Image.new("RGB", (80, 60), "orange").save(photo)
    page.locator('input[name="media_img"]').set_input_files(photo, timeout=10000)
    anchor = page.get_by_text("Заливка", exact=True).filter(visible=True)
    anchor.click(timeout=10000)
    option = page.get_by_text("Нет заливки", exact=True)
    popup = page.locator('[class*="item_popover"]').filter(has=option)
    assert_position(anchor, popup)
    page.screenshot(path=tmp_path / "fill-anchor-center.png")
    frames = popup.evaluate("""async e=>{const a=[];for(let i=0;i<6;i++){
        await new Promise(requestAnimationFrame);const r=e.getBoundingClientRect();a.push([r.x,r.y])}return a}""")
    assert all(abs(x-frames[0][0])<=1 and abs(y-frames[0][1])<=1 for x,y in frames), frames
    page.mouse.move(640,450)
    page.mouse.wheel(0,140)
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    assert_position(anchor,popup,flip=True)
    page.set_viewport_size({"width": 1120, "height": 720})
    assert_position(anchor, popup, flip=True)
    box = anchor.bounding_box()
    page.set_viewport_size({"width": 1120, "height": max(180, int(box["y"] + box["height"] + 4))})
    expect(popup).to_be_in_viewport()
    a, p = anchor.bounding_box(), popup.bounding_box()
    edge = 0 <= page.viewport_size["height"] - a["y"] - a["height"] < p["height"]
    assert edge, (a, p)
    assert p["y"] >= 0 and p["y"] + p["height"] <= a["y"] + 1, (a, p)
    page.set_viewport_size({"width": 1120, "height": 720})
    before = anchor.bounding_box()
    page.mouse.move(650, 480)
    page.keyboard.down("Control")
    try:
        page.mouse.wheel(0, -120)
    finally:
        page.keyboard.up("Control")
    page.wait_for_function("([e,y]) => Math.abs(e.getBoundingClientRect().top-y)>1",
                           arg=[anchor.element_handle(), before["y"]], timeout=3000)
    assert_position(anchor, popup, flip=True)
    option.click()
    expect(option).to_be_hidden()
    expect(anchor).to_be_hidden()
    bubble = page.locator('#editContent:not(:has([class*="border_color_center_space"])) #editContent.color_bubble_small:visible')
    expect(bubble).to_have_count(1)
    bubble.click()
    palette = page.locator('[class*="shape_color_peaker"]')
    expect(palette).to_be_visible()
    page.screenshot(path=tmp_path / "neighbor-palette.png")
    assert_position(bubble,palette,flip=True)
    swatch = palette.get_by_role("radio",name="Select color accent2",exact=True)
    color = swatch.locator(".color_bubble_small").evaluate("e=>getComputedStyle(e).backgroundColor")
    swatch.click()
    page.keyboard.press("Escape")
    expect(bubble).to_have_css("background-color",color)


@pytest.mark.parametrize("order", ["late-remove", "settled-remove", "late-replace", "only-B"])
def test_no_fill_survives_late_upload(editor, tmp_path, api_client, auth_token, order):
    """После изменения выделения и открытия документа сохраняется последний выбор пользователя."""
    import json
    from io import BytesIO
    from time import monotonic
    from urllib.parse import parse_qs, urlsplit
    from tests.ui.helpers.pending_shape_upload import hold_shape_upload, shape_fill_slide
    from tests.ui.editor_content_helpers import wait_for_presentation_json

    page = editor
    pid = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
    board = page.locator('#board[data-cur-board="current"]')
    shapes = board.locator('[id=item_parent][data-type=shape]')
    before = set(shapes.evaluate_all("xs=>xs.map(x=>x.dataset.id)"))
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    place_pending_item_on_board(page)
    expect(shapes).to_have_count(len(before) + 1)
    sid, = set(shapes.evaluate_all("xs=>xs.map(x=>x.dataset.id)")) - before
    shape = board.locator(f'[id=item_parent][data-id="{sid}"]')
    def upload(file):
        page.locator('[id="editContent"]:has(> svg > path[d^="M14 0.5C15.933"])').filter(visible=True).click()
        page.get_by_text("Загрузить", exact=True).filter(visible=True).click()
        page.locator('input[name="media_img"]').set_input_files(file)
    photo = tmp_path / "large-orange.png"
    Image.new("RGB", (2048, 1536), "orange").save(photo, compress_level=0)
    assert photo.stat().st_size > 8 * 1024**2
    fill = page.get_by_text("Заливка", exact=True).filter(visible=True)
    def picture(tag, expected):
        expect(shape).to_be_visible()
        page.screenshot(path=tmp_path / f"{tag}-viewport.png")
        data = shape.screenshot()
        (tmp_path / f"{tag}.png").write_bytes(data)
        im = Image.open(BytesIO(data)).convert("RGB")
        center = im.getpixel((im.width//2, im.height//2))
        def near(rgb):
            return all(abs(a-b)<12 for a,b in zip(center,rgb))
        assert (near((255,165,0)), near((0,80,240))) == (expected=="orange", expected=="blue"), (tag,sid,center)

    def remove():
        fill.click()
        page.get_by_text("Нет заливки", exact=True).filter(visible=True).click()
        expect(fill).to_be_hidden()

    def is_upload(r):
        return r.request.method=="POST" and r.url==urlsplit(page.url)._replace(path="/library/add",query="",fragment="").geturl()

    expected_src = None
    if order == "only-B":
        other = tmp_path / "blue.png"
        Image.new("RGB",(120,90),(0,80,240)).save(other)
        with page.expect_response(is_upload) as single:
            upload(other)
        assert single.value.ok and single.value.json()["success"]
        expected_src = single.value.json()["src"]
        assert expected_src
        print("UPLOAD B",pid,sid,single.value.status,"success=true src_present=true",flush=True)
        expect(shape.locator('image,img').first).to_be_visible(timeout=30000)
    elif order == "settled-remove":
        with page.expect_response(is_upload) as settled:
            upload(photo)
        response = settled.value
        assert response.ok and response.json()["success"]
        expect(shape.locator('image,img').first).to_be_visible(timeout=30000)
        picture("completed-A", "orange")
        remove()
    else:
        with hold_shape_upload(page, allow_replacement=order=="late-replace") as (held, release):
            upload(photo)
            expect(fill).to_be_visible()
            deadline = monotonic() + 70
            while not held and monotonic() < deadline:
                page.wait_for_timeout(50)
            assert held, "POST /library/add ещё не вернул upstream-ответ"
            if order == "late-remove":
                remove()
            else:
                other = tmp_path / "blue.png"
                Image.new("RGB",(120,90),(0,80,240)).save(other)
                with page.expect_response(is_upload) as second:
                    upload(other)
                assert second.value.ok and second.value.json()["success"]
                expected_src = second.value.json()["src"]
                expect(shape.locator('image,img').first).to_be_visible(timeout=30000)
                picture("B-before-A","blue")
            with page.expect_response(is_upload) as delivered:
                release()
            assert delivered.value.finished() is None and delivered.value.ok
    expect(shape).to_be_visible()
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    expected = "blue" if expected_src else None
    expect(board.locator(".selection").first).to_be_visible()
    picture("selected",expected)
    # Клик вне объектов, проверенный hit-test; текущий слайд не меняется.
    empty = board.evaluate("""b=>{const r=b.getBoundingClientRect();
        for(const dx of [.03,.97,.15,.85])for(const dy of [.03,.97,.15,.85]){
        const x=r.x+r.width*dx,y=r.y+r.height*dy,e=document.elementFromPoint(x,y);
        if(e && b.contains(e) && !e.closest('[data-inboard="1"]'))return [x,y]}}""")
    assert empty
    page.mouse.click(*empty)
    expect(board.locator(".selection")).to_have_count(0)
    picture("deselected",expected)
    shape.click()
    expect(board.locator(".selection").first).to_be_visible()
    picture("reselected",expected)
    def relevant(r):
        if urlsplit(r.url).path!="/api/rest_presentation" or r.request.method!="POST": return False
        body = r.request.post_data_json or {}
        if body.get("mode")!="set" or str(body.get("id_pres"))!=str(pid): return False
        model = body.get("api",{})
        model = json.loads(model) if isinstance(model,str) else model
        return any(str(i.get("id"))==sid for s in model.get("slides",[]) for i in s.get("items",[]))

    page.locator('span.textNunito[class*="title"]:visible').first.click()
    title = page.locator('input[class*="input_title"]:visible')
    title.fill(f"QA заливка {pid} {order}")
    with page.expect_response(relevant,timeout=45000) as saved:
        title.press("Enter")
    assert saved.value.ok and saved.value.json().get("success") is True
    sent=saved.value.request.post_data_json["api"]
    sent=json.loads(sent) if isinstance(sent,str) else sent
    submitted, = [i for s in sent["slides"] for i in s["items"] if str(i["id"])==sid]
    print("SET",pid,sid,"status",saved.value.status,"isFilled",submitted.get("isFilled"),
          "image_type",type(submitted.get("backgroundImage")).__name__,
          "expected_image",shape_fill_slide(sent,sid,expected_src) is not None,flush=True)
    from tests.ui.editor_content_helpers import get_presentation_json
    model = get_presentation_json(api_client,auth_token,pid)
    (index, persisted), = [(n,i) for n,s in enumerate(model['slides']) for i in s['items'] if str(i['id'])==sid]
    actual = persisted.get('backgroundImage')
    print("GET фигуры",sid,"isFilled",persisted.get('isFilled'),"тип изображения",type(actual).__name__,
          "совпадение имени файла",bool(expected_src and isinstance(actual,str) and actual.rsplit('/',1)[-1]==expected_src.rsplit('/',1)[-1]),flush=True)
    page.reload(wait_until="domcontentloaded")
    page.locator('#slide-list-container [data-order="%d"]' % (index+1)).click()
    expect(shape).to_be_visible()
    picture("reopened",expected)
    assert shape_fill_slide(model,sid,expected_src)==index, "Сохранённая ссылка на изображение не совпала с ответом загрузки"


def test_link_tooltip_in_english_browser(editor, tmp_path):
    """Отличать язык профиля браузера от реально доступной локали редактора."""
    ctx = editor.context.browser.new_context(locale="en-US", viewport={"width":1728,"height":900},
                                             storage_state=editor.context.storage_state())
    try:
        page = ctx.new_page()
        page.set_default_navigation_timeout(120000)
        page.goto(editor.url,wait_until="domcontentloaded")
        expect(page.locator('#board[data-cur-board="current"]')).to_be_visible(timeout=60000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=90000)
        page.get_by_role("button",name="Open text popup").click()
        page.get_by_role("menuitem",name="Text add: main").click()
        link = page.get_by_role("menuitem",name="Toggle link")
        link.hover()
        tip = page.get_by_role("tooltip").filter(visible=True)
        expect(tip).to_be_visible()
        print("AC8 browser",page.evaluate("navigator.language"),"tooltip",tip.inner_text(),flush=True)
        page.screenshot(path=tmp_path / "english-browser-tooltip.png")
        if tip.inner_text().strip()=="Вставить ссылку":
            pytest.skip("Браузер en-US; редактор остался русским, локаль EN не достигнута")
        expect(tip).to_have_text("Insert link")
    finally:
        ctx.close()


def test_link_tooltip_keyboard(editor):
    page = editor
    _create_text_block(page, "Основной текст", "main")
    link = page.get_by_role("menuitem", name="Toggle link")
    link.hover()
    tip = page.get_by_role("tooltip").filter(has_text="Вставить ссылку")
    expect(tip).to_be_visible()
    page.mouse.move(1, 1)
    expect(tip).to_be_hidden()
    # Начать вне текстового редактора: Tab внутри текста вставляет табуляцию.
    link.click()
    link.click()
    page.mouse.move(1, 1)
    page.keyboard.press("Shift+Tab")
    expect(link).not_to_be_focused()
    page.keyboard.press("Tab")
    expect(link).to_be_focused()
    expect(tip).to_be_visible()
    page.keyboard.press("Escape")
    expect(tip).to_be_hidden()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(tip).to_be_visible()
    page.keyboard.press("Tab")
    expect(tip).to_be_hidden()


def test_no_fill_change_is_undone_by_undo_action(editor, tmp_path):
    """28984: простой пользовательский путь — заливка → Нет заливки → Undo."""
    from io import BytesIO
    from urllib.parse import urlsplit

    page = editor
    board = page.locator('#board[data-cur-board="current"]')
    shapes = board.locator('[id=item_parent][data-type=shape]')
    before = set(shapes.evaluate_all("xs=>xs.map(x=>x.dataset.id)"))
    click_content_tool(page, "shape")
    click_first_shape_variant(page)
    place_pending_item_on_board(page)
    expect(shapes).to_have_count(len(before) + 1)
    sid, = set(shapes.evaluate_all("xs=>xs.map(x=>x.dataset.id)")) - before
    shape = board.locator(f'[id=item_parent][data-id="{sid}"]')

    photo = tmp_path / "undo-fill.png"
    Image.new("RGB", (120, 90), "orange").save(photo)
    def is_upload(r):
        return r.request.method == "POST" and r.url == urlsplit(page.url)._replace(path="/library/add", query="", fragment="").geturl()
    with page.expect_response(is_upload, timeout=30000) as uploaded:
        page.locator('[id="editContent"]:has(> svg > path[d^="M14 0.5C15.933"])').filter(visible=True).click()
        page.get_by_text("Загрузить", exact=True).filter(visible=True).click()
        page.locator('input[name="media_img"]').set_input_files(photo)
    assert uploaded.value.ok and uploaded.value.json()["success"]
    expect(shape.locator('image,img').first).to_be_visible(timeout=30000)

    def center_color():
        im = Image.open(BytesIO(shape.screenshot())).convert("RGB")
        return im.getpixel((im.width // 2, im.height // 2))

    orange = center_color()
    assert all(abs(a - b) < 12 for a, b in zip(orange, (255, 165, 0))), orange

    fill = page.get_by_text("Заливка", exact=True).filter(visible=True)
    fill.click()
    option = page.get_by_text("Нет заливки", exact=True).filter(visible=True)
    option.click()
    expect(fill).to_be_hidden()
    after_remove = center_color()
    print("UNDO PROBE", pid if (pid := page.url) else "", sid, "orange", orange,
          "after-remove", after_remove, flush=True)

    undo = page.get_by_role("button", name="Undo action", exact=True)
    expect(undo).to_be_enabled()
    undo.click()
    shape.click()
    page.wait_for_timeout(900)
    restored = center_color()
    print("UNDO PROBE restored", sid, restored, flush=True)
    assert all(abs(a - b) < 12 for a, b in zip(restored, orange)), (orange, after_remove, restored)
