"""Проверяем угол в плавающем меню независимо от боковой панели."""
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from threading import Lock
from time import monotonic

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from clients.api_client import APIClient
from utils.browser_lifecycle import phase, scenario_page
from tests.ui.editor_content_helpers import (
    click_content_tool, click_first_shape_variant, place_pending_item_on_board,
    get_presentation_json, upload_local_image, wait_for_presentation_json,
)
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_group_bounds_identity import _select_ids
from tests.ui.test_editor_rotated_text_resize import _rotate_quarter_turn
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta, pytest.mark.concurrent_safe("owned")]

SHAPES = ("square", "circle", "triangle", "rhomb", "hexagon", "polygon", "drop", "petal",
          "roundedRect", "parallelogram", "shield", "curve", "cross", "plus", "line", "arrow")


def test_existing_presentation_preserves_slide_content(
    authed_page, api_client, auth_token, ui_base_url, ui_presentation_id,
):
    """Открытие постоянного документа владельцем не меняет содержимое слайдов."""
    before = get_presentation_json(api_client, auth_token, ui_presentation_id)["slides"]
    assert before and before[0]["items"]
    response = authed_page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={ui_presentation_id}",
        wait_until="commit", timeout=60000,
    )
    assert response and response.ok
    expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=120000)
    expect(authed_page.locator("#initial-loader")).to_be_hidden(timeout=120000)
    expect(authed_page.locator('#editorLayer #item_parent[data-inboard="1"]').first).to_be_visible(timeout=60000)
    expect(authed_page.get_by_test_id("preview-button")).to_be_enabled()
    authed_page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    authed_page.wait_for_url("**/dashboard/presentations", timeout=60000)
    after = get_presentation_json(api_client, auth_token, ui_presentation_id)["slides"]
    assert after == before, "Открытие и выход без правок изменили содержимое слайдов"


@pytest.mark.parametrize("coverage", ["toolbar", "objects", "shapes", "group"])
def test_rotation_angle_in_toolbar(
    coverage,
    browser_name, browser_type_launch_args, browser_context_args, auth_storage_state,
    ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir,
):
    """Маркер открывает поле, ввод и стрелки поворачивают именно выбранный объект."""
    documents = {}
    startup = Lock()

    def scenario(kind):
        directory = qa_artifact_dir / kind
        directory.mkdir(exist_ok=True)
        facts = {"start": monotonic(), "angles": []}
        with sync_playwright() as runtime, APIClient() as client, ExitStack() as resources:
            # Разводим нагрузку при старте процессов; действия в документах параллельны.
            with startup:
                browser = getattr(runtime, browser_name).launch(**browser_type_launch_args)

                def record_close():
                    facts["closed"] = not browser.is_connected()
                    (directory / "rotation.json").write_text(json.dumps(facts), encoding="utf-8")

                resources.callback(record_close)
                page = scenario_page(resources, browser, kind, browser_context_args, auth_storage_state)
            resources.enter_context(phase("checks"))
            try:
                with phase("create_document"):
                    doc = create_ui_document(page, ui_base_url, client, auth_token)
                documents[kind] = doc
                facts["document"] = doc.id
                base = '#editorLayer #item_parent[data-inboard="1"]'
                group = page.locator('[data-slot="input-number-group"]').filter(
                    has=page.get_by_role("spinbutton", name="Угол", exact=True))
                angle = group.get_by_role("spinbutton", name="Угол", exact=True)
                if coverage in ("objects", "shapes", "group"):
                    facts["checked"] = []
                    board = page.locator('#editorLayer #board[data-cur-board="current"]')
                    page.set_default_timeout(15000)

                    def add_shape(index, x=0.55, y=0.55):
                        click_content_tool(page, "shape")
                        # В сетке нет доступных имён. Тип проверяем по сохранённому документу.
                        page.locator('[class*="dropdowng_grid__item"]').nth(index).click()
                        b = board.bounding_box()
                        px, py = b["x"] + x * b["width"], b["y"] + b["height"] * y
                        if SHAPES[index] in ("curve", "polygon"):
                            page.mouse.click(px, py)
                            expect(page.locator(".drawing_curve_layer")).to_be_visible()
                            for ox, oy in ((120, 0), (120, 90), (0, 90)):
                                page.mouse.move(px + ox, py + oy, steps=5)
                                page.mouse.down()
                                page.mouse.up()
                            page.mouse.move(px, py + 30, steps=4)
                            page.wait_for_function("""() => document.querySelector('#svg_img g path')
                                ?.getAttribute('d')?.includes('C')""")
                            page.keyboard.press("Enter")
                            return
                        page.mouse.move(px, py)
                        page.mouse.down()
                        page.mouse.move(px + 100, py + 75, steps=5)
                        page.mouse.up()

                    def exercise(node, label):
                        expect(node).to_be_visible(timeout=120000 if label in ("model3d", "image") else 30000)
                        if node.get_attribute("data-type") == "text" or label in SHAPES[:-2]:
                            node.click()
                            panel = page.locator(".dropdown-side-menu:visible")
                            if not panel.is_visible():
                                page.locator('#editorLayer [class*="right_button"]:visible').click()
                            side = panel.get_by_role("spinbutton", name="Угол", exact=True)
                            side.click()
                            side.press("ControlOrMeta+A")
                            side.press_sequentially("15")
                            side.press("Tab")
                            expect(angle).to_have_value("15")
                        elif label not in ("line", "arrow"):
                            page.keyboard.press("Escape")
                            node.click()
                            handle = page.locator('#resizer[class*="resize_bottom_right"]:visible')
                            selector = base + f'[data-id="{node.get_attribute("data-id")}"]'
                            _rotate_quarter_turn(page, selector, handle)
                        expect(angle).to_be_visible()
                        angle.fill("30")
                        angle.press("Enter")
                        expect(angle).to_have_value("30")
                        page.wait_for_function("""id => {
                            const el = document.querySelector(`#editorLayer #item_parent[data-inboard="1"][data-id="${id}"]`);
                            if (!el) return false;
                            const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
                            return Math.abs(Math.atan2(m.b, m.a)*180/Math.PI - 30) < 0.1;
                        }""", arg=node.get_attribute("data-id"))
                        actual = node.evaluate("""el => {
                            const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
                            return Math.atan2(m.b,m.a)*180/Math.PI;
                        }""")
                        assert actual == pytest.approx(30, abs=0.1)
                        facts["checked"].append([label, node.get_attribute("data-id"), actual])
                        page.keyboard.press("Escape")

                    if coverage == "group":
                        add_shape(0, 0.3)
                        square = page.locator(base + '[data-type="shape"]')
                        expect(square).to_be_visible()
                        if kind == "shape":
                            square.dblclick()
                            page.keyboard.insert_text("QA")
                            page.keyboard.press("Escape")
                            expect(square).to_contain_text("QA")
                            exercise(square, "filled-text")
                            square.click()
                            page.get_by_label("Layer menu", exact=True).click()
                            page.get_by_role("option", name="Показать слои", exact=True).click()
                            expect(page.get_by_text("Слои", exact=True).last).to_be_visible()
                        else:
                            first_id = square.get_attribute("data-id")
                            add_shape(1, 0.65)
                            expect(square).to_have_count(2)
                            second = page.locator(base + f'[data-type="shape"]:not([data-id="{first_id}"])')
                            _select_ids(page, [first_id, second.get_attribute("data-id")])
                            page.get_by_role("button", name="Группировка", exact=True).click()
                            combined = page.locator(base + '[data-type="msoGroup"]')
                            exercise(combined, "group")
                            combined.click()
                            handle = page.locator('#resizer[class*="resize_bottom_right"]:visible')
                            before = combined.bounding_box()
                            handle.hover()
                            b = handle.bounding_box()
                            page.mouse.down()
                            page.mouse.move(b["x"] + 45, b["y"] + 60, steps=8)
                            page.mouse.up()
                            expect(angle).to_have_value("30")
                            assert combined.bounding_box()["width"] > before["width"]
                            expect(combined.locator('#item_parent[data-type="shape"]')).to_have_count(2)
                    elif coverage == "shapes":
                        # Две независимые половины палитры, по одному документу на поток.
                        for slot, index in enumerate(range(0, 8) if kind == "shape" else range(8, 16)):
                            label = SHAPES[index]
                            facts["current"] = label
                            old = page.locator(base).evaluate_all("els => els.map(e => e.dataset.id)")
                            add_shape(index, 0.12 + (slot % 3) * 0.18, 0.37 + (slot // 3) * 0.18)
                            node = page.locator(base + '[data-type="shape"]' +
                                                "".join(f':not([data-id="{i}"])' for i in old))
                            exercise(node, label)
                        # Ломаная и кривая сохраняются как curve с разными точками.
                        expected = {i: "curve" if name == "polygon" else name for name, i, _ in facts["checked"]}
                    elif kind == "text":
                        for label, variant in (("Заголовок", "title"), ("Подзаголовок", "main"),
                                               ("Маркированый список", "list_bullet"),
                                               ("Нумерованый список", "list_number")):
                            facts["current"] = variant
                            tid = _create_text_block(page, label, variant)
                            _type_and_save_text(page, tid, label)
                            exercise(page.locator(base + f'[data-id="{tid}"]'), variant)
                    else:
                        facts["current"] = "image"
                        image = directory / "sample.png"
                        Image.new("RGB", (128, 96), "green").save(image)
                        page.get_by_text("Медиа", exact=True).first.click()
                        upload_local_image(page, image)
                        exercise(page.locator(base + '[data-type="image"]'), "image")
                        facts["current"] = "model3d"
                        page.set_viewport_size({"width": 1920, "height": 1080})
                        page.get_by_text("3D модели", exact=True).first.click()
                        search = page.get_by_placeholder("Искать на sketchfab")
                        key = page.get_by_placeholder("Введите полученный ключ...")
                        expect(search.or_(key)).to_be_visible(timeout=30000)
                        if key.is_visible():
                            key.fill(os.environ["SKETCHFAB_API_TOKEN"])
                            key.locator("..").locator("span").click()
                        search.fill("cube")
                        card = page.get_by_role("link", name="JojoInMess", exact=True).locator("..").locator("..")
                        card.get_by_role("img", name="123", exact=True).hover(timeout=30000)
                        card.get_by_role("button", name="Вставить через Slider", exact=True).click()
                        exercise(page.locator(base + '[data-type="model3d"]'), "model3d")
                    page.keyboard.press("Escape")
                    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
                    page.wait_for_url("**/dashboard/presentations", wait_until="commit", timeout=120000)
                    if coverage == "shapes":
                        saved = wait_for_presentation_json(
                            page, client, auth_token, doc.id,
                            lambda data: expected.keys() <= {
                                str(o["id"]) for s in data["slides"] for o in s["items"]
                                if o.get("angle") == 30
                            }, description="Все варианты фигур сохранены с углом 30°")
                        assert {str(o["id"]): o["shapeType"] for s in saved["slides"] for o in s["items"]
                                if str(o["id"]) in expected} == expected
                    return
                item_id = doc.text_id
                if kind == "shape":
                    shapes = base + '[data-type="shape"]'
                    ids = page.locator(shapes).evaluate_all("els => els.map(e => e.dataset.id)")
                    click_content_tool(page, "shape")
                    click_first_shape_variant(page)
                    place_pending_item_on_board(page)
                    added = page.locator(shapes + "".join(f':not([data-id="{i}"])' for i in ids))
                    expect(added).to_have_count(1)
                    item_id = added.get_attribute("data-id")
                selector = base + f'[data-id="{item_id}"]'
                item = page.locator(selector)
                expect(item).to_be_visible(timeout=30000)
                item.click()

                def verify(degrees):
                    with phase("verify_angle", expected=degrees) as result:
                        check_angle(degrees, result)

                def check_angle(degrees, result):
                    if degrees:
                        expect(angle).to_have_value(str(degrees))
                    else:
                        expect(angle).to_be_hidden()
                    actual = item.evaluate("""el => {
                        const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
                        return (Math.atan2(m.b, m.a) * 180 / Math.PI + 360) % 360;
                    }""")
                    facts["angles"].append([degrees, actual])
                    result["actual"] = actual
                    assert actual == pytest.approx(degrees % 360, abs=0.1)

                verify(0)
                direction = "bottom_right" if kind == "shape" else "right"
                handle = page.locator(f'#resizer[class*="resize_{direction}"]:visible')
                expect(handle).to_have_count(1)
                rect = item.bounding_box()
                cx, cy = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
                handle.hover()
                knob = handle.locator('[class*="rotateIcon"]')
                knob.hover()
                box = knob.bounding_box()
                dx, dy = box["x"] + box["width"] / 2 - cx, box["y"] + box["height"] / 2 - cy
                page.mouse.down()
                try:
                    expect(angle).to_be_visible()
                    for step in range(0, 91, 5):
                        a = math.radians(step)
                        page.mouse.move(cx + dx * math.cos(a) - dy * math.sin(a),
                                        cy + dx * math.sin(a) + dy * math.cos(a))
                        if step in (30, 60, 90):
                            value = int(angle.input_value())
                            assert abs(value - step) <= 2, (value, step)
                            verify(value)
                finally:
                    page.mouse.up()
                expect(angle).to_be_visible()
                measured = int(angle.input_value())
                assert 0 < measured < 360
                verify(measured)
                page.mouse.move(10, 10)
                facts["states"] = {}
                angle.fill("15")
                angle.press("Enter")
                verify(15)
                page.keyboard.press("Escape")
                item.click()
                verify(15)
                page.mouse.move(10, 10)
                for state, action in (("default", None), ("hover", angle.hover), ("active", angle.click)):
                    if state == "active":
                        angle.fill("30")
                    if action:
                        action()
                    expect(angle).to_have_value("30" if state == "active" else "15")
                    expect(angle).to_have_css("font-weight", "600")
                    group.screenshot(path=directory / f"{state}.png")
                    facts["states"][state] = group.bounding_box()
                angle.press("Enter")
                verify(30)
                angle.select_text()
                angle.press_sequentially("abc")
                assert not any(c.isalpha() for c in angle.input_value())
                for raw in ("", "-1", "361", "360"):
                    angle.fill(raw)
                    angle.press("Enter")
                    field = angle.input_value() if angle.is_visible() else "0"
                    facts.setdefault("limits", {})[raw] = field
                    assert 0 <= int(field) <= 360
                    verify(int(field))
                    if not angle.is_visible():
                        page.get_by_role("button", name="Undo action", exact=True).click()
                        item.click()
                        expect(angle).to_be_visible()
                angle.fill("45")
                angle.press("Enter")
                verify(45)
                for label, value in (("Increase", 46), ("Decrease", 45)):
                    group.get_by_role("button", name=label).click()
                    verify(value)
                for action, value in (("Undo action", 46), ("Redo action", 45)):
                    page.get_by_role("button", name=action, exact=True).click()
                    expect(item).to_be_visible()
                    item.click()
                    verify(value)
                back = page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]')
                back.click()
                page.wait_for_url("**/dashboard/presentations", timeout=60000)
                wait_for_presentation_json(
                    page, client, auth_token, doc.id,
                    lambda data: any(str(obj["id"]) == str(item_id) and obj.get("angle") == 45
                                     for slide in data["slides"] for obj in slide["items"]),
                    description="Угол 45° сохранён у выбранного объекта",
                )
                with phase("reopen_saved_angle"):
                    page.locator(f'a[href*="presentation_id={doc.id}"]').click()
                    expect(item).to_be_visible(timeout=120000)
                    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
                    item.click()
                    verify(45)
                angle.fill("0")
                angle.press("Enter")
                verify(0)
                back.click()
                page.wait_for_url("**/dashboard/presentations", timeout=60000)
                wait_for_presentation_json(
                    page, client, auth_token, doc.id,
                    lambda data: any(str(obj["id"]) == str(item_id) and obj.get("angle") == 0
                                     for slide in data["slides"] for obj in slide["items"]),
                    description="Сброс поворота сохранён перед закрытием редактора",
                )
                facts["reset_saved"] = True
            except Exception:
                with suppress(Exception):
                    page.screenshot(path=directory / "failure.png")
                raise
            finally:
                facts["end"] = monotonic()
                (directory / "rotation.json").write_text(json.dumps(facts), encoding="utf-8")

    # Очистка с таймером выполняется в основном потоке даже при сбое одного сценария.
    with ExitStack() as cleanup:
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = {kind: pool.submit(scenario, kind) for kind in ("shape", "text")}
        for kind, doc in documents.items():
            qa_owned_resources.created("presentation", doc.id)
            doc.client = api_client
            cleanup.callback(qa_owned_resources.cleanup, "presentation", doc.id,
                             lambda _, owned=doc: dispose_ui_document(owned), scenario=kind)
        errors = [f"{kind}: {run.exception()}" for kind, run in runs.items() if run.exception()]
        assert not errors, "\n".join(errors)
