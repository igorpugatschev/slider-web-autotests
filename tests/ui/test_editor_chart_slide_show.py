"""28288. Отображение диаграмм при смене слайдов и повторном входе в показ."""

import json
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import (
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
    upload_local_image,
    wait_for_presentation_json,
)
from tests.ui.helpers.editor_entry import open_presentation
from tests.ui.helpers.presentation_fixtures import _shape_item, _text_item
from tests.ui.test_editor_content_creation import _write_small_png

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta, pytest.mark.concurrent_safe("owned")]

PORTAL = '[class*="editorPreviewPageContainer"]'
CHART = '[typedata="chart"]'
BOARD = f"{PORTAL} #board"
FIRST, SECOND = 6101, 6102
FIRST_VALUE, SECOND_VALUE = 317, 619
FIRST_RGB, SECOND_RGB = (227, 242, 97), (40, 98, 177)
RENDERED_PIXELS = """(canvas, color) => {
    const context = canvas?.getContext('2d');
    if (!context || !canvas.width || !canvas.height) return null;
    const { width, height } = canvas;
    const pixels = context.getImageData(0, 0, width, height).data;
    let total = 0, top = 0;
    for (let y = 0; y < height; y += 4) {
        for (let x = 0; x < width; x += 4) {
            const i = (y * width + x) * 4;
            if (pixels[i + 3] < 100 || color.some((v, j) => Math.abs(v - pixels[i + j]) > 6)) continue;
            total++;
            if (y < height * 0.075 && x > width * 0.38 && x < width * 0.52) top++;
        }
    }
    return { total, top, width, height };
}"""


@pytest.fixture
def preview_document(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    pid = qa_owned_resources.created(
        "presentation", create_disposable_presentation(api_client, auth_token, title=qa_owned_resources.namespace)
    )
    qa_owned_resources.require_owned("presentation", pid)
    try:
        yield authed_page, ui_base_url, api_client, auth_token, pid
    finally:
        if not authed_page.is_closed():
            authed_page.close()
        qa_owned_resources.cleanup(
            "presentation", pid, lambda owned: delete_presentation(api_client, auth_token, owned)
        )


def _samples():
    fixture = Path(__file__).parents[2] / "data/presentation_payloads/chart_slide_show_objects.json"
    return json.loads(fixture.read_text(encoding="utf-8"))


def _chart(sample, *, chart_id, slide_id, value, width, accent, reference=None):
    item = deepcopy(sample)
    data = item["chartData"]
    if isinstance(data, str):
        data = json.loads(data)
    series = data["datasets"][0]
    series["values"][0] = value
    series["colors"] = [accent] * len(series["values"])
    series["defaultColor"] = accent
    data["id"] = str(uuid4())
    item.pop("animatedId", None)
    item.update(id=chart_id, slideId=slide_id, referenceId=reference,
                width=width, height=420, left=110, top=120, groupId=None, parentId=None,
                chartData=json.dumps(data, ensure_ascii=False), zIndex=1)
    return item


def _install(document, *, morph=True, same_data=False, different_type=False, mixed=False, has_chart=True, blank_second=False):
    page, base_url, api, auth, pid = document
    samples = _samples()
    payload = get_presentation_json(api, auth, pid)
    base = payload["slides"][0]
    first = _chart(samples["histogram"], chart_id=FIRST, slide_id=1, value=FIRST_VALUE,
                   width=850, accent="accent1")
    second = _chart(samples["bar" if different_type else "histogram"], chart_id=SECOND,
                    slide_id=2, value=FIRST_VALUE if same_data else SECOND_VALUE,
                    width=490, accent="accent1" if same_data else "accent2", reference=FIRST)
    if same_data:
        data = json.loads(second["chartData"])
        data["chartOptions"]["plugins"]["legend"]["display"] = False
        second["chartData"] = json.dumps(data)
    first_items = [first] if has_chart else [_text_item(id=6210, value="QA текст первого слайда")]
    slide_items = [first_items, [second]]
    if mixed:
        table = deepcopy(samples["table"])
        table.update(id=6214, slideId=2, left=850, top=380, width=280, height=200, zIndex=4)
        slide_items[1] = [
            _text_item(id=6211, slideId=2, value="QA текст второго слайда"),
            _shape_item(id=6212, slideId=2, left=700, top=130),
            table,
        ]
    if blank_second:
        slide_items[1] = []
    payload["colors"].update(accent1="#E3F261", accent2="#2862B1")
    payload.update(slideMaxId=2, maxId=6220, groupedItems=[], slides=[
        dict(base, id=order, order=order, items=items, isActive=order == 1,
             isSelected=order == 1, isMorphTransition=morph, itemCount=len(items), maxLayer=len(items))
        for order, items in enumerate(slide_items, 1)
    ])
    set_presentation_json(api, auth, pid, payload)
    persisted = get_presentation_json(api, auth, pid)
    assert persisted["slides"][1]["isMorphTransition"] is morph, "Режим перехода не сохранён"
    if not mixed and not blank_second:
        assert persisted["slides"][1]["items"][0]["referenceId"] == FIRST, "Связь копии с оригиналом не сохранена"
    assert [[item["id"] for item in slide["items"]] for slide in persisted["slides"]] == [
        [item["id"] for item in items] for items in slide_items
    ], "Сервер не сохранил предусловия показа"
    open_presentation(page, base_url, pid)


def _thumbnail(page, order):
    return page.locator(f'#slide-list-container [data-order="{order}"]')


def _open_show(page, start):
    _thumbnail(page, start).click()
    page.get_by_test_id("preview-button").click()
    expect(page.locator(BOARD)).to_be_visible(timeout=15_000)
    expect(page.locator(BOARD)).to_have_css("--data-order", f'"{start}"')


def _close_show(page):
    page.locator(f'{PORTAL} [class*="button_wrapper"] > button').click()
    expect(page.locator(PORTAL)).to_be_hidden(timeout=15_000)


def _chart_on_slide(page, item_id):
    return page.locator(f'{BOARD} [data-id="{item_id}"]').locator(CHART)


def _expect_chart(page, order, value):
    item_id = FIRST if order == 1 else SECOND
    expect(page.locator(BOARD)).to_have_css("--data-order", f'"{order}"')
    selector = f'{BOARD} [data-id="{item_id}"] {CHART} canvas'
    page.wait_for_function(
        f"""({{selector, color}}) => [...document.querySelectorAll(selector)].some(canvas =>
            ({RENDERED_PIXELS})(canvas, color)?.total > 30)""",
        arg={"selector": selector, "color": FIRST_RGB if value == FIRST_VALUE else SECOND_RGB},
        timeout=8_000,
    )
    return _chart_on_slide(page, item_id)


def _move(page, direction, via_click=False):
    if via_click:
        # Кнопки в DOM идут в порядке «назад», затем «вперёд».
        page.locator(f'{PORTAL} [class*="slider"] > button').nth(1 if direction == "right" else 0).click()
    else:
        page.keyboard.press("ArrowRight" if direction == "right" else "ArrowLeft")


@pytest.mark.parametrize(("morph", "start"), [(True, 1), (True, 2), (False, 1), (False, 2)],
                         ids=["morph-first", "morph-second", "ordinary-first", "ordinary-second"])
def test_chart_matches_active_slide(preview_document, morph, start):
    _install(preview_document, morph=morph, different_type=True)
    page = preview_document[0]
    values = {1: FIRST_VALUE, 2: SECOND_VALUE}
    target = 3 - start
    _open_show(page, start)
    first_view = _expect_chart(page, start, values[start])
    other_color = SECOND_RGB if start == 1 else FIRST_RGB
    assert all(not sample or sample["total"] == 0
               for sample in (_pixel_stats(canvas, other_color) for canvas in first_view.locator("canvas").all()))
    _move(page, "right" if start == 1 else "left")
    active = _expect_chart(page, target, values[target])
    other_color = FIRST_RGB if start == 1 else SECOND_RGB
    assert all(not sample or sample["total"] == 0
               for sample in (_pixel_stats(canvas, other_color) for canvas in active.locator("canvas").all()))
    _move(page, "left" if start == 1 else "right", via_click=True)
    _expect_chart(page, start, values[start])


def _pixel_stats(canvas, color=FIRST_RGB):
    return canvas.evaluate(RENDERED_PIXELS, list(color))


def test_fast_navigation_ends_on_current_chart(preview_document):
    _install(preview_document, different_type=True)
    page = preview_document[0]
    _open_show(page, 1)
    _expect_chart(page, 1, FIRST_VALUE)
    for start, end, value, stale in ((1, 2, SECOND_VALUE, FIRST_RGB), (2, 1, FIRST_VALUE, SECOND_RGB)):
        forward, back = ("right", "left") if start == 1 else ("left", "right")
        page.evaluate("""selector => {
            const order = () => getComputedStyle(document.querySelector(selector))
                .getPropertyValue('--data-order').replaceAll('"','').trim();
            const seq = window.qaSlideOrders = [Number(order())];
            window.qaSlideObserver = new MutationObserver(() => {
                const n = Number(order()); if (n && n !== seq.at(-1)) seq.push(n);
            });
            window.qaSlideObserver.observe(document.querySelector(selector).parentElement,
                {attributes:true, subtree:true, childList:true});
        }""", BOARD)
        for direction in (forward, back, forward):
            _move(page, direction)
        current = _expect_chart(page, end, value)
        orders = page.evaluate("()=>{window.qaSlideObserver.disconnect();return window.qaSlideOrders}")
        assert orders == [start,end,start,end], f"Не все быстрые переходы выполнены: {orders}"
        assert all(not sample or sample["total"] == 0 for sample in
                   (_pixel_stats(canvas, stale) for canvas in current.locator("canvas").all()))


def _legend_pixels(chart):
    stats = [_pixel_stats(canvas) for canvas in chart.locator("canvas").all()]
    return sum(sample["top"] for sample in stats if sample)


def test_morph_keeps_container_and_updates_legend(preview_document):
    _install(preview_document, same_data=True)
    page = preview_document[0]
    _open_show(page, 1)
    initial = _expect_chart(page, 1, FIRST_VALUE)
    initial_legend_pixels = _legend_pixels(initial)
    # Контейнер один и тот же, его DOM-id и данные диаграммы меняются.
    container = page.locator(f'{BOARD} [data-id="{FIRST}"]').element_handle()
    page.evaluate("""({ board, source, target, color }) => {
        const inspect = %s;
        const originalCanvas = document.querySelector(`${board} [data-id="${source}"] canvas`);
        window.qaChartFrames = new Promise(resolve => {
            window.addEventListener('keydown', event => {
                if (event.key !== 'ArrowRight') return;
                const start = performance.now();
                const frames = [];
                const sample = () => {
                    const item = document.querySelector(`${board} [data-id="${target}"]`);
                    const canvas = item?.querySelector('canvas');
                    frames.push({ elapsed: performance.now() - start,
                        width: item?.offsetWidth ?? 0, rendered: inspect(canvas, color)?.total > 30,
                        stale: canvas === originalCanvas });
                    if (performance.now() - start < 500) requestAnimationFrame(sample);
                    else resolve(frames);
                };
                requestAnimationFrame(sample);
            }, { capture: true, once: true });
        });
    }""" % RENDERED_PIXELS, {"board": BOARD, "source": FIRST, "target": SECOND, "color": FIRST_RGB})
    _move(page, "right")
    target = _expect_chart(page, 2, FIRST_VALUE)
    frames = page.evaluate("window.qaChartFrames")
    active_frames = [frame for frame in frames if frame["width"] > 0]
    assert len(active_frames) > 1, "Переход не предоставил кадры целевой диаграммы"
    assert all(frame["rendered"] and not frame["stale"] for frame in active_frames), (
        "Целевой слайд в кадре получил пропуск или холст предыдущей диаграммы"
    )
    print(f"28288: первый кадр целевой диаграммы после ввода: {active_frames[0]['elapsed']:.1f} мс")
    assert container is not None and container.get_attribute("data-id") == str(SECOND)
    expect(page.locator(f'{BOARD} [data-id="{SECOND}"]')).to_have_css("width", "490px", timeout=5_000)
    assert initial_legend_pixels > 0 and _legend_pixels(target) == 0, "Легенда первого слайда осталась на втором"
    for direction in ("left", "right", "left"):
        _move(page, direction)
    assert _legend_pixels(_expect_chart(page, 1, FIRST_VALUE)) > 0


def _chart_left(payload, slide_id, chart_id):
    return next((item.get("left") for slide in payload["slides"] if slide["id"] == slide_id
                 for item in slide["items"] if item["id"] == chart_id), None)


@contextmanager
def _expect_chart_save(document, operation, matches):
    page, _, api, auth, pid = document
    positions = []

    def matching_set(request):
        if request.method != "POST" or urlsplit(request.url).path != "/api/rest_presentation":
            return False
        body = request.post_data_json
        if body.get("mode") != "set" or str(body.get("id_pres")) != str(pid):
            return False
        data = body["api"]
        left = _chart_left(json.loads(data) if isinstance(data, str) else data, 2, SECOND)
        positions.append(left)
        return left is not None and matches(left)

    try:
        with page.expect_request(matching_set, timeout=45_000) as sent:
            yield
    except PlaywrightTimeoutError:
        reason = f"SET с другой позицией: {positions}" if positions else "POST SET документа не наблюдался"
        pytest.fail(f"{operation}, документ {pid}, диаграмма {SECOND}: {reason}")
    response = sent.value.response()
    assert response is not None, f"{operation}: SET отправлен, ответ отсутствует"
    assert response.ok, f"{operation}: SET отклонён, HTTP {response.status}"
    assert response.json().get("success") is True, f"{operation}: сервер не подтвердил SET"
    expected_left = positions[-1]
    saved = wait_for_presentation_json(
        page, api, auth, pid, lambda p: _chart_left(p, 2, SECOND) == expected_left,
        description=f"{operation}: после успешного SET GET не подтвердил left={expected_left}",
    )
    assert _chart_left(saved, 1, FIRST) == 110
    print(f"{operation}: документ={pid} диаграмма={SECOND} SET HTTP {response.status}, GET left={expected_left}")


def test_reopen_show_uses_current_slide_after_edit(preview_document):
    _install(preview_document)
    page, base_url, api, auth, pid = preview_document
    _open_show(page, 1)
    _expect_chart(page, 1, FIRST_VALUE)
    _close_show(page)
    _thumbnail(page, 2).click()
    item = page.locator(f'#editorLayer [data-id="{SECOND}"]').first
    box = item.bounding_box()
    assert box, "Диаграмма второго слайда отсутствует в редакторе"
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    with _expect_chart_save(preview_document, "Перемещение", lambda left: left > 110):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 85, y, steps=8)
        page.mouse.up()
    _open_show(page, 2)
    _expect_chart(page, 2, SECOND_VALUE)
    _close_show(page)
    with _expect_chart_save(preview_document, "Undo", lambda left: left == 110):
        page.keyboard.press("ControlOrMeta+z")
    page.reload(wait_until="domcontentloaded")
    expect(_thumbnail(page, 2)).to_be_visible(timeout=60_000)
    _thumbnail(page, 2).click()
    expect(item).to_be_visible()
    assert item.bounding_box()["x"] == pytest.approx(box["x"], abs=1)
    assert _chart_left(get_presentation_json(api, auth, pid), 2, SECOND) == 110
    _open_show(page, 2)
    _expect_chart(page, 2, SECOND_VALUE)


def test_slideshow_renders_mixed_objects_without_stale_chart(preview_document, tmp_path):
    _install(preview_document, mixed=True)
    page, _, api, auth, pid = preview_document
    _thumbnail(page, 2).click()
    click_content_tool(page, "media")
    image = _write_small_png(tmp_path)
    origin = urlsplit(page.url)
    with page.expect_response(lambda r: (
        r.request.method == "POST" and
        urlsplit(r.url)[:3] == (origin.scheme, origin.netloc, "/library/add")
    )) as upload:
        upload_local_image(page, image)
    response = upload.value
    assert response.ok, f"POST /library/add: HTTP {response.status}"
    body = response.json()
    assert body.get("success") is True and body.get("src"), "Загрузка не вернула success и src"
    saved = wait_for_presentation_json(page, api, auth, pid,
        lambda payload: any(item["type"] == "image" for item in payload["slides"][1]["items"]),
        description="изображение помещено на второй слайд")
    image_id = next(item["id"] for item in saved["slides"][1]["items"] if item["type"] == "image")
    _open_show(page, 2)
    board = page.locator(BOARD)
    expect(board.locator(f'[data-id="{FIRST}"]')).to_have_count(0, timeout=8_000)
    expect(board.get_by_text("QA текст второго слайда", exact=True)).to_be_visible()
    expect(board.locator('#item_parent[data-id="6212"]')).to_be_visible()
    page.wait_for_function(
        "selector => [...document.querySelectorAll(selector)].some(img => img.complete && img.naturalWidth > 0)",
        arg=f'{BOARD} #item_parent[data-id="{image_id}"] img',
        timeout=12_000,
    )
    expect(board.locator('#item_parent[data-id="6214"]')).to_be_visible()
    _move(page, "left", via_click=True)
    _expect_chart(page, 1, FIRST_VALUE)
    _move(page, "right")
    expect(board.locator(f'[data-id="{FIRST}"]')).to_have_count(0, timeout=8_000)
    expect(board.get_by_text("QA текст второго слайда", exact=True)).to_be_visible()


def test_user_copies_chart_to_another_slide(preview_document):
    _install(preview_document, blank_second=True)
    page = preview_document[0]
    chart = page.locator(f'#editorLayer #board[data-cur-board="current"] [id=item_parent][data-id="{FIRST}"]')
    def width(el):
        return el.evaluate("e=>parseFloat(getComputedStyle(e).width)")
    original_width = width(chart)
    chart.click()
    page.keyboard.press("ControlOrMeta+c")
    _thumbnail(page, 2).click()
    page.keyboard.press("ControlOrMeta+v")
    copy = page.locator('#editorLayer #board[data-cur-board="current"] [id=item_parent]').filter(has=page.locator(CHART))
    expect(copy).to_have_count(1)
    copied_id = int(copy.get_attribute("data-id"))
    assert copied_id != FIRST
    assert width(copy) == pytest.approx(original_width, abs=1)

    def resize(order, key, delta):
        _thumbnail(page, order).click()
        item = page.locator(f'#editorLayer #board [id=item_parent][data-id="{key}"]').first
        item.click()
        before = item.bounding_box()["width"]
        handles = page.locator('#editorLayer [data-testid="ew-resize"]:visible')
        expect(handles.first).to_be_visible()
        handle = max(handles.all(), key=lambda h: h.bounding_box()["x"])
        assert handle.evaluate("e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}")
        box = handle.bounding_box()
        x, y = box["x"] + box["width"]/2, box["y"] + box["height"]/2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + delta, y, steps=8)
        page.mouse.up()
        after = item.bounding_box()["width"]
        assert after < before - 1, ("Маркер не уменьшил видимую ширину", key, before, after)

        return width(item)

    copy_editor = page.locator(f'#editorLayer [id=item_parent][data-id="{copied_id}"]').first
    copy_editor.dblclick()
    expect(copy_editor.locator('.selected_item')).to_be_visible()
    canvas = copy_editor.locator("canvas").first
    point = canvas.evaluate("""(c,rgb)=>{
        const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data,r=c.getBoundingClientRect();
        let xs=0,ys=0,n=0;
        for(let y=0;y<c.height*.075;y++)for(let x=Math.ceil(c.width*.38);x<c.width*.52;x++)
            if(rgb.every((v,j)=>Math.abs(d[4*(y*c.width+x)+j]-v)<4)){xs+=x;ys+=y;n++}
        if(n)return [r.x+xs/n*r.width/c.width,r.y+ys/n*r.height/c.height];
    }""",list(FIRST_RGB))
    assert point, "В легенде копии нет маркера исходного цвета"
    page.mouse.click(*point)
    page.get_by_text("Цвет",exact=True).filter(visible=True).click()
    blue = page.locator('.contextMenu .color:visible')
    expect(blue.first).to_be_visible(timeout=6500)
    page.get_by_text("Цвет 1", exact=True).filter(visible=True).click()
    swatch = page.get_by_text("Цвет 2", exact=True).filter(visible=True)
    expect(swatch).to_be_visible()
    swatch.click()
    page.wait_for_function("""({selector, rgb}) => [...document.querySelectorAll(selector)].some(c => {
        const sample = (%s)(c,rgb); return sample && sample.total-sample.top>30;
    })""" % RENDERED_PIXELS, arg={"selector":f'#editorLayer #board [id=item_parent][data-id="{copied_id}"] canvas',
                                   "rgb":SECOND_RGB},timeout=8000)
    page.keyboard.press("Escape")
    _thumbnail(page, 1).click()
    copy_width = resize(2, copied_id, -50)

    def shown(order, key, expected_color, expected_width):
        expect(page.locator(BOARD)).to_have_css("--data-order", f'"{order}"')
        item = page.locator(f'{BOARD} [data-id="{key}"]')
        expect(item).to_be_visible()
        page.wait_for_function("""({selector,rgb})=>[...document.querySelectorAll(selector)].some(c=>{
            const s=(%s)(c,rgb);return s && s.total-s.top>30})""" % RENDERED_PIXELS,
            arg={"selector":f'{BOARD} [data-id="{key}"] canvas',"rgb":expected_color},timeout=8000)
        # Morph уже сменил item.id и canvas, но ещё анимирует CSS-ширину.
        page.wait_for_function("""({selector,w})=>{
            const e=document.querySelector(selector);
            return e && Math.abs(parseFloat(getComputedStyle(e).width)-w)<=1
        }""", arg={"selector":f'{BOARD} [data-id="{key}"]',"w":expected_width},timeout=5000)

    _open_show(page, 2)
    shown(2, copied_id, SECOND_RGB, copy_width)
    _move(page, "left")
    shown(1, FIRST, FIRST_RGB, original_width)
    _close_show(page)
    edited_width = resize(1, FIRST, -20)
    _open_show(page, 1)
    shown(1, FIRST, FIRST_RGB, edited_width)
    _move(page, "right")
    shown(2, copied_id, SECOND_RGB, copy_width)


def test_show_without_any_chart(preview_document):
    _install(preview_document, mixed=True, has_chart=False)
    page = preview_document[0]
    board = page.locator(BOARD)
    _open_show(page, 1)
    expect(board.get_by_text("QA текст первого слайда", exact=True)).to_be_visible()
    _move(page, "right")
    expect(board.get_by_text("QA текст второго слайда", exact=True)).to_be_visible()
    expect(board.locator(f'[data-id="{FIRST}"], [data-id="{SECOND}"]')).to_have_count(0)
