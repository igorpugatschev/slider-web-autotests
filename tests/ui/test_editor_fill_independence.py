"""29496: пользователь меняет заливку, но не параметры границы."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest
from playwright.sync_api import expect, sync_playwright

from clients.api_client import APIClient
from utils.browser_lifecycle import phase, scenario_page
from tests.ui.editor_content_helpers import click_content_tool, wait_for_presentation_json
from tests.ui.fill_independence_helpers import (
    assert_invisible, assert_properties, check_gradient, check_panel_history,
    move_and_resize, open_panel, set_effects,
)
from tests.ui.helpers.editor_entry import open_presentation
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_rotation_angle import SHAPES

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta, pytest.mark.concurrent_safe("owned")]


@pytest.mark.parametrize("cases", ["circle,square", "line,arrow", "gradient"])
def test_fill_independence(
    cases, browser_name, browser_type_launch_args, browser_context_args, auth_storage_state,
    ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir,
):
    """Проверить холст и сохранённый объект в независимых документах."""
    documents = {}

    def scenario(case):
        kind = "square" if case == "gradient" else case
        out = qa_artifact_dir / case
        out.mkdir(exist_ok=True)
        facts = {"kind": kind, "errors": []}
        with sync_playwright() as pw, APIClient() as client, ExitStack() as resources:
            browser = getattr(pw, browser_name).launch(**browser_type_launch_args)
            page = scenario_page(resources, browser, case, browser_context_args, auth_storage_state)
            resources.enter_context(phase("checks"))

            def shot(step):
                page.screenshot(path=out / f"{step}.png")

            try:
                with phase("create_document"):
                    doc = create_ui_document(page, ui_base_url, client, auth_token)
                documents[case] = doc
                facts["document"] = doc.id
                page.set_default_timeout(30000)
                page.on("pageerror", lambda err: facts["errors"].append(err.name))
                page.on("console", lambda msg: facts.setdefault("console", []).append(
                    msg.text.split("https:")[0][:90])
                        if msg.type == "error" else None)
                page.on("response", lambda r: facts["errors"].append(r.status) if r.status >= 500 else None)
                board = page.locator('#editorLayer #board[data-cur-board="current"]')
                click_content_tool(page, "shape")
                page.locator('[class*="dropdowng_grid__item"]').nth(SHAPES.index(kind)).click()
                box = board.bounding_box()
                x, y = box["x"] + box["width"] * .24, box["y"] + box["height"] * .45
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 125, y + 95, steps=6)
                page.mouse.up()
                node = page.locator('#editorLayer #item_parent[data-inboard="1"][data-type="shape"]')
                expect(node).to_have_count(1)
                sid = node.get_attribute("data-id")
                width = {"circle": 0, "square": 2}.get(kind, 3)
                palette = page.locator('[class*="shape_color_peaker"]:visible')
                field = page.locator('[class*="border_width_input"] input')
                fill = page.get_by_role("button", name="Цвет заливки", exact=True)
                border = page.get_by_role("button", name="Цвет границы", exact=True)

                def saved(step, condition):
                    with phase(f"verify_border_{step}", expected=width) as result:
                        return verify_saved(condition, step, result)

                def verify_saved(condition, step, result):
                    def current(payload):
                        return next((i for i in payload["slides"][0]["items"] if str(i["id"]) == sid), {})

                    payload = wait_for_presentation_json(
                        page, client, auth_token, doc.id,
                        lambda data: bool(current(data)) and condition(current(data)), description=step,
                    )
                    item = current(payload)
                    facts[step] = {k: item.get(k) for k in (
                        "type", "shapeType", "stroke", "backgroundColor", "borderGradient",
                        "width", "height", "left", "top", "shadow", "opacity",
                    )}
                    assert item["shapeType"] == kind
                    result["actual"] = item["stroke"]["width"]
                    assert item["stroke"]["width"] == width
                    return item

                def color(bubble, label):
                    bubble.click()
                    palette.get_by_role("button", name="Цвет", exact=True).click()
                    palette.get_by_label(label, exact=True).click()
                    page.keyboard.press("Escape")

                if case == "gradient":
                    node.click()
                    field.fill("2")
                    field.press("Tab")
                    gradient = check_gradient(page, border, palette, fill, color, saved, shot)
                    open_presentation(page, ui_base_url, doc.id)
                    expect(node).to_have_attribute("data-id", sid)
                    restored = saved("gradient_reopened", lambda i: True)
                    assert restored["backgroundColor"] == "transparent"
                    assert_properties(gradient, restored)
                    shot("gradient_reopened")
                    assert not facts["errors"]
                    return
                if kind in ("line", "arrow"):
                    saved("default", lambda i: True)
                    shot("default")
                    color(border, "Select color accent2")
                    before = saved("color", lambda i: i["stroke"]["color"] == "accent2")
                else:
                    node.click()
                    if kind == "square":
                        field.fill("2")
                        field.press("Tab")
                        color(border, "Select color accent2")
                        node.click()
                    expect(field).to_have_value(str(width))
                    panel = open_panel(page, width)
                    if kind == "square":
                        set_effects(page, border, palette, panel)
                    before = saved("initial", lambda i: not width or (
                        i["stroke"]["color"] == "accent2" and 0 < i["stroke"].get("opacity", 1) < 1
                        and i["shadow"]["type"] != "none" and 0 < i["opacity"] < 1
                    ))
                    shot("initial")
                    rect = node.bounding_box()
                    def saved_without_fill(response):
                        request = response.request
                        if request.method != "POST" or not response.url.endswith("/api/rest_presentation"):
                            return False
                        body = request.post_data_json
                        if body.get("mode") != "set" or str(body.get("id_pres")) != str(doc.id):
                            return False
                        return any(str(item["id"]) == sid and item.get("backgroundColor") == "transparent"
                                   for slide in body["api"]["slides"] for item in slide["items"])

                    # Дождаться именно записи снятой заливки до независимого чтения с сервера.
                    with phase("remove_fill"), page.expect_response(saved_without_fill, timeout=90000) as removal:
                        color(fill, "Без цвета")
                        page.mouse.click(rect["x"] + 20, rect["y"] + rect["height"] + 40)
                        expect(field).to_be_hidden()
                        expect(page.locator("#resizer:visible")).to_have_count(0)
                        shot("removed")
                    assert removal.value.ok, removal.value.status
                    after = saved("removed", lambda i: i.get("backgroundColor") == "transparent")
                    assert_properties(before, after)
                    rect = node.bounding_box()
                    if not width:
                        facts["background"] = assert_invisible(page, rect)
                    page.mouse.click(rect["x"] + rect["width"]/2, rect["y"] + rect["height"]/2)
                    expect(field).to_have_value(str(width))
                    expect(page.locator('#resizer[class*="resize_bottom_right"]:visible')).to_be_visible()
                    shot("selected")
                    if not width:
                        move_and_resize(page, node)
                        before = saved("resized", lambda i: all(i[k] > after[k]
                                       for k in ("left", "top", "width", "height")))
                        assert before["stroke"] == after["stroke"]
                open_presentation(page, ui_base_url, doc.id)
                expect(node).to_have_attribute("data-id", sid)
                restored = saved("reopened", lambda i: True)
                assert_properties(before, restored)
                shot("reopened")
                if kind in ("circle", "square"):
                    assert restored["backgroundColor"] == "transparent"
                    node.click()
                    expect(field).to_have_value(str(width))
                    color(fill, "Select color accent2")
                    filled = saved("restored", lambda i: i.get("backgroundColor") == "accent2")
                    assert_properties(before, filled)
                    if width:
                        node.click()
                        panel = open_panel(page, width)
                        check_panel_history(page, panel, saved, filled)
                assert not facts["errors"]
            except Exception as error:
                facts["failure"] = type(error).__name__
                facts["inputs"] = page.locator("input:visible").evaluate_all(
                    "els => els.map(e => [e.closest('[title]')?.title,e.type,e.getAttribute('aria-label')])"
                )
                shot("failure")
                raise
            finally:
                (out / "facts.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")

    with ExitStack() as cleanup:
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = {kind: pool.submit(scenario, kind) for kind in cases.split(",")}
        for kind, doc in documents.items():
            qa_owned_resources.created("presentation", doc.id)
            doc.client = api_client
            cleanup.callback(qa_owned_resources.cleanup, "presentation", doc.id,
                             lambda _, owned=doc: dispose_ui_document(owned), scenario=kind)
        errors = [f"{kind}: {run.exception()}" for kind, run in runs.items() if run.exception()]
        assert not errors, "\n".join(errors)
