from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)


def _slide_map(payload: dict) -> list[dict]:
    rows = []
    for slide in payload.get("slides", []):
        if not isinstance(slide, dict):
            continue
        references = {
            key: value
            for key, value in slide.items()
            if "ref" in key.lower() or "brand" in key.lower() or "number" in key.lower()
        }
        rows.append(
            {
                "id": str(slide.get("id")),
                "order": slide.get("order"),
                "item_ids": [
                    str(item.get("id"))
                    for item in slide.get("items", [])
                    if isinstance(item, dict)
                ],
                "background": {
                    key: slide.get(key)
                    for key in (
                        "bgMode",
                        "backgroundColor",
                        "gradientStart",
                        "gradientEnd",
                        "gradientAngle",
                        "bgImage",
                        "image",
                    )
                },
                "references": references,
            }
        )
    return sorted(rows, key=lambda row: (row["order"] is None, row["order"], row["id"]))


def _thumbnail_map(page: Page) -> list[dict]:
    rows = []
    for node in page.locator("div[data-id][data-order]").all():
        slide_id = node.get_attribute("data-id")
        order = node.get_attribute("data-order")
        if slide_id and order and slide_id.isdigit() and order.isdigit() and node.is_visible():
            rows.append(
                {
                    "id": slide_id,
                    "order": int(order),
                    "class": node.get_attribute("class") or "",
                }
            )
    return sorted({(row["id"], row["order"]): row for row in rows}.values(), key=lambda row: row["order"])


def _wait_for_slide(api_client, auth_token: str, presentation_id: int, slide_id: str) -> dict:
    deadline = time.monotonic() + 30
    payload = {}
    while time.monotonic() < deadline:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        if any(row["id"] == slide_id for row in _slide_map(payload)):
            return payload
        time.sleep(0.5)
    raise AssertionError(f"Слайд {slide_id} не появился в independent read-back: {payload}")


@allure.feature("Editor slide lifecycle regression")
@allure.story("EDIT-SLIDE-001: add slide identity/order/background persists")
def test_add_slide_persists_identity_order_and_background_after_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    requests: list[tuple[str, str, str | None]] = []

    def record_request(request) -> None:
        path = urlparse(request.url).path
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return
        mode = None
        if "rest_presentation" not in path:
            requests.append((request.method, path, mode))
            return
        try:
            parsed = request.post_data_json
        except Exception:
            raw = request.post_data or ""
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                form = parse_qs(raw)
                parsed = {key: values[0] for key, values in form.items() if values}
        body = parsed if isinstance(parsed, dict) else {}
        requests.append((request.method, path, body.get("mode")))

    authed_page.on("request", record_request)
    try:
        baseline_map = _slide_map(
            get_presentation_json(api_client, auth_token, presentation_id)
        )
        assert len(baseline_map) == 1
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        before = _thumbnail_map(authed_page)
        assert len(before) == 1
        before_ids = {row["id"] for row in before}

        add = authed_page.get_by_test_id("show-templates-btn")
        expect(add).to_have_count(1)
        expect(add).to_be_enabled(timeout=10_000)
        add.click()
        chosen_template_id = "1"
        chosen_template_marker = f"template-item-{chosen_template_id}"
        preview = authed_page.get_by_test_id(chosen_template_marker)
        expect(preview).to_have_count(1, timeout=20_000)
        expect(preview).to_be_visible(timeout=20_000)
        expect(preview).to_have_attribute("data-testid", chosen_template_marker)
        preview_item_count = preview.locator("#item_parent").count()
        assert preview_item_count > 0
        preview.click()

        thumbnails = authed_page.locator("div[data-id][data-order]")
        expect(thumbnails).not_to_have_count(0, timeout=10_000)
        deadline = time.monotonic() + 15
        after = _thumbnail_map(authed_page)
        new_ids = {row["id"] for row in after} - before_ids
        while len(new_ids) != 1 and time.monotonic() < deadline:
            time.sleep(0.2)
            after = _thumbnail_map(authed_page)
            new_ids = {row["id"] for row in after} - before_ids
        assert len(after) == 2
        assert len(new_ids) == 1
        new_id = new_ids.pop()
        assert [row["order"] for row in after] == [1, 2]
        active = [row for row in after if "Active" in row["class"]]
        assert [row["id"] for row in active] == [new_id]
        current_board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
        expect(current_board).to_have_count(1)
        expect(current_board).to_be_visible(timeout=10_000)

        persisted = _wait_for_slide(api_client, auth_token, presentation_id, new_id)
        persisted_map = _slide_map(persisted)
        assert len(persisted_map) == len(baseline_map) + 1
        assert persisted_map != baseline_map
        assert [row["id"] for row in persisted_map] == [row["id"] for row in after]
        persisted_new = next(row for row in persisted_map if row["id"] == new_id)
        assert len(persisted_new["item_ids"]) == preview_item_count
        background = persisted_new["background"]
        assert background["bgMode"] in {"color", "gradient", "image"}
        if background["bgMode"] == "color":
            assert background["backgroundColor"] is None or isinstance(
                background["backgroundColor"], str
            )
        elif background["bgMode"] == "gradient":
            assert all(
                isinstance(background[key], str) and background[key]
                for key in ("gradientStart", "gradientEnd", "gradientAngle")
            )
        else:
            assert isinstance(background["bgImage"], str) and background["bgImage"]
        assert any(path.endswith("/rest_presentation") for _method, path, _mode in requests)

        authed_page.reload(wait_until="domcontentloaded")
        expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=20_000)
        reload_thumbnails = _thumbnail_map(authed_page)
        reload_map = _slide_map(
            get_presentation_json(api_client, auth_token, presentation_id)
        )
        assert reload_map == persisted_map
        expected_reload_ids = [row["id"] for row in reload_map]
        deadline = time.monotonic() + 15
        while (
            [row["id"] for row in reload_thumbnails] != expected_reload_ids
            and time.monotonic() < deadline
        ):
            time.sleep(0.2)
            reload_thumbnails = _thumbnail_map(authed_page)
        assert [row["id"] for row in reload_thumbnails] == [row["id"] for row in reload_map]
        assert len({row["id"] for row in reload_map}) == 2
        reload_new = next(row for row in reload_map if row["id"] == new_id)
        assert reload_new["item_ids"] == persisted_new["item_ids"]
        assert reload_new["background"] == persisted_new["background"]
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="editor-slide-lifecycle-regression",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("Editor slide lifecycle regression")
@allure.story("меню цвета нового слайда соответствует фактическому фону")
@pytest.mark.parametrize("source_id,addition_mode", [
    pytest.param(763071, None, id="763071"),
    pytest.param(768996, None, id="768996"),
    pytest.param(767427, None, id="767427"),
    pytest.param(767427, "color", id="767427-add-color"),
    pytest.param(767427, "gradient", id="767427-add-gradient"),
])
def test_legacy_new_slide_background_matches_edit_menu(
    authed_page, api_client, auth_token, ui_base_url, source_id, addition_mode,
):
    evidence_root = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/slide-background"))
    source_path = evidence_root / f"legacy-source-{source_id}.json"
    assert source_path.exists(), f"BLOCKED_TEST_DATA: требуется исходный API rest {source_id}"
    wrapper = json.loads(source_path.read_text())
    payload = wrapper.get("api_rest", wrapper)
    payload = json.loads(payload) if isinstance(payload, str) else payload
    assert isinstance(payload, dict) and payload.get("slides"), "BLOCKED_TEST_DATA: нет исходных слайдов"
    observations = {"source_id": source_id, "original_slides": len(payload["slides"])}
    presentation_id = create_disposable_presentation(api_client, auth_token)
    observations["owned_presentation_id"] = presentation_id
    evidence_dir = evidence_root / (str(source_id) if addition_mode is None else f"{source_id}-add-{addition_mode}")
    observations["addition_mode"] = addition_mode
    evidence_dir.mkdir(parents=True, exist_ok=True)

    requests = {}
    runtime_errors = []
    def request_key(request):
        address = urlparse(request.url)
        return f"{address.netloc}{address.path}"
    authed_page.on("request", lambda request: requests.update({request_key(request): "pending"}))
    authed_page.on("response", lambda response: observations.update({"verify_status": response.status}) if "/auth/token/verify" in response.url else None)
    authed_page.on("requestfinished", lambda request: requests.update({request_key(request): "finished"}))
    authed_page.on("requestfailed", lambda request: requests.update({request_key(request): request.failure}))
    authed_page.on("pageerror", lambda error: runtime_errors.append(str(error).split("?")[0][:300]))
    authed_page.on("console", lambda message: runtime_errors.append(message.text.split("?")[0][:300]) if message.type == "error" else None)

    def open_legacy_editor():
        # DOMContentLoaded может ждать второстепенные ресурсы; readiness проверяем явно.
        with authed_page.expect_event(
            "requestfinished",
            predicate=lambda request: "/frontend/editor-static/assets/index.js" in request.url,
            timeout=90_000,
        ):
            response = authed_page.goto(
                f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
                wait_until="commit",
            )
        assert response is not None and response.status == 200
        expect(authed_page.locator("#initial-loader")).to_be_hidden(timeout=60_000)
        expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=60_000)

    def select_original_slide(thumbnail):
        authed_page.mouse.move(100, 600)
        for _ in range(12):
            if thumbnail.count() and thumbnail.is_visible():
                break
            count = authed_page.locator('#list div[data-order]').count()
            authed_page.mouse.wheel(0, 650)
            authed_page.wait_for_function(
                "count => document.querySelectorAll('#list div[data-order]').length > count",
                arg=count, timeout=15_000,
            )
        expect(thumbnail).to_be_attached()
        thumbnail.scroll_into_view_if_needed()
        thumbnail.click()

    def open_slide_menu():
        authed_page.screenshot(path=str(evidence_dir / "before-slide-menu.png"))
        board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
        expect(board).to_be_visible(timeout=20_000)
        point = board.evaluate("""board => {
            const r=board.getBoundingClientRect();
            for(let y=r.top+12;y<r.bottom-12;y+=20) {
                for(let x=r.left+12;x<r.right-12;x+=20) {
                    if(document.elementFromPoint(x,y)===board) return {x:x-r.left,y:y-r.top};
                }
            }
            return null;
        }""")
        if point:
            board.click(position=point, button="right")
        else:
            diagnostics = authed_page.evaluate("""() => ({url:location.href,
                areas:[...document.querySelectorAll('.board_area')].map(a=>({id:a.id,
                    rect:a.getBoundingClientRect().toJSON()})),
                hits:[[220,200],[240,200],[800,160],[1380,500],[230,185]].map(([x,y])=>({x,y,
                    chain:(()=>{let e=document.elementFromPoint(x,y),r=[];
                        for(let i=0;e&&i<6;i++,e=e.parentElement)r.push({tag:e.tagName,id:e.id,cls:e.className});return r;})()}))})""")
            (evidence_dir / "menu-hit-targets.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2))
            workspace_point = authed_page.locator('#colWrapperBoard:visible').evaluate("""area => {
                const r=area.getBoundingClientRect();
                for(let y=Math.max(r.top+8,8);y<Math.min(r.bottom-8,innerHeight-8);y+=16) {
                    for(let x=Math.max(r.left+8,8);x<Math.min(r.right-8,innerWidth-8);x+=16) {
                        if(document.elementFromPoint(x,y)?.classList.contains('board_area')) return {x,y};
                    }
                }
                return null;
            }""")
            if workspace_point:
                authed_page.mouse.click(workspace_point["x"], workspace_point["y"], button="right")
            else:
                # Пустое поле над слайдом: обычный пользовательский ПКМ, без force/handlers.
                authed_page.mouse.click(800, 160, button="right")
                authed_page.screenshot(path=str(evidence_dir / "empty-workspace-context-menu.png"))
        menu_command = authed_page.get_by_text("Редактировать слайд", exact=True)
        expect(menu_command).to_be_visible(timeout=5_000)
        menu_command.click()
        color_input = authed_page.locator('input[class*="color_option_hex"]:visible')
        expect(color_input).to_have_count(1)
        return board, color_input

    def observe_color(board, color_input):
        hex_value = color_input.input_value().lstrip("#")
        assert len(hex_value) == 6, f"Некорректный HEX меню: {hex_value!r}"
        rgb = tuple(int(hex_value[index:index + 2], 16) for index in (0, 2, 4))
        menu_color = f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})"
        return board.evaluate("""(board,menu) => {
            const style=getComputedStyle(board);
            return {menuColor:menu,visibleColor:style.backgroundColor,backgroundImage:style.backgroundImage};
        }""", menu_color)

    try:
        set_presentation_json(api_client, auth_token, presentation_id, payload)
        open_legacy_editor()
        if source_id == 767427 and addition_mode is None:
            imported = next(s for s in payload["slides"] if s.get("bgMode") == "color" and s.get("newGradientConfig"))
            original_thumbnail = authed_page.locator(f'div[data-id="{imported["id"]}"][data-order]').first
            select_original_slide(original_thumbnail)
            original_board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
            observations["original_bgmode_color"] = original_board.evaluate("""board => {
                const s=getComputedStyle(board);return {backgroundImage:s.backgroundImage,color:s.backgroundColor};
            }""")
            observations["original_slide_id"] = imported["id"]
            authed_page.screenshot(path=str(evidence_dir / "original-bgmode-color.png"))
            assert observations["original_bgmode_color"]["backgroundImage"] == "none", observations
            assert observations["original_bgmode_color"]["color"] == "rgb(0, 14, 59)", observations
            # Адресный регресс исходного дефекта; добавление и меню цвета
            # покрываются двумя другими историческими примерами параметризации.
            open_legacy_editor()
            select_original_slide(original_thumbnail)
            observations["original_after_reopen"] = original_board.evaluate("""board => {
                const s=getComputedStyle(board);
                return {backgroundImage:s.backgroundImage,color:s.backgroundColor};
            }""")
            assert observations["original_after_reopen"] == observations["original_bgmode_color"], observations
            observations["result"] = "PASS"
            observations["scope"] = "Исходный слайд27 без изменений, до и после reopen"
            return
        # Миниатюры могут быть виртуализированы: baseline берётся из полного read-back.
        before_ids = {str(s["id"]) for s in get_presentation_json(api_client, auth_token, presentation_id)["slides"]}
        authed_page.get_by_test_id("show-templates-btn").click()
        preview = (authed_page.get_by_test_id(f"template-item-{8 if addition_mode == 'color' else 9}")
            if addition_mode else authed_page.locator('[data-testid^="template-item-"]').first)
        expect(preview).to_be_visible(timeout=30_000)
        observations["chosen_template"] = preview.get_attribute("data-testid")
        preview.click()
        persisted = wait_for_presentation_json(
            authed_page, api_client, auth_token, presentation_id,
            lambda current: len({str(s["id"]) for s in current.get("slides", [])} - before_ids) == 1,
            description="новый слайд добавлен в копию исторической презентации",
        )
        new_ids = {str(s["id"]) for s in persisted["slides"]} - before_ids
        new_id = new_ids.pop()
        observations["new_slide_id"] = new_id
        new_slide = next(s for s in persisted["slides"] if str(s["id"]) == new_id)
        observations["new_background"] = {k: new_slide.get(k) for k in ("bgMode", "backgroundColor", "newGradientConfig")}
        if addition_mode == "gradient":
            assert new_slide.get("bgMode") == "gradient", observations
            thumbnail = authed_page.locator(f'div[data-id="{new_id}"][data-order]').first
            thumbnail.click()
            board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
            expect(board).to_be_visible()
            observations["gradient_before"] = board.evaluate("b => getComputedStyle(b).backgroundImage")
            assert "gradient(" in observations["gradient_before"], observations
            saved_gradient = new_slide.get("newGradientConfig")
            observations["saved_gradient_present"] = bool(saved_gradient)
            open_legacy_editor()
            thumbnail.click()
            observations["gradient_after_reopen"] = board.evaluate("b => getComputedStyle(b).backgroundImage")
            assert observations["gradient_after_reopen"] == observations["gradient_before"], observations
            reopened = next(s for s in get_presentation_json(api_client, auth_token, presentation_id)["slides"] if str(s["id"]) == new_id)
            assert reopened["bgMode"] == "gradient"
            assert reopened.get("newGradientConfig") == saved_gradient
            observations["result"] = "PASS"
            return
        if addition_mode == "color":
            assert not new_slide.get("newGradientConfig"), observations
        if new_slide.get("bgMode") != "color":
            raise RuntimeError(
                "BLOCKED_TEST_PRECONDITION: выбранный шаблон создаёт не одноцветный слайд; "
                "это не доказательство ошибки bgMode, требуется шаблон с color-фоном"
            )
        thumbnail = authed_page.locator(f'div[data-id="{new_id}"][data-order]').first
        thumbnail.click()
        board, color_input = open_slide_menu()
        observations["before_change"] = observe_color(board, color_input)
        assert observations["before_change"]["backgroundImage"] == "none", observations
        assert observations["before_change"]["menuColor"] == observations["before_change"]["visibleColor"], observations
        color_input.fill("A51C30")
        color_input.press("Tab")
        wait_for_presentation_json(
            authed_page, api_client, auth_token, presentation_id,
            lambda current: any(str(s.get("id")) == new_id and str(s.get("backgroundColor", "")).upper() == "#A51C30" and s.get("bgMode") == "color" for s in current.get("slides", [])),
            description="изменённый через меню одноцветный фон сохранён",
        )
        observations["after_change"] = observe_color(board, color_input)
        assert observations["after_change"]["visibleColor"] == "rgb(165, 28, 48)", observations
        open_legacy_editor()
        authed_page.locator(f'div[data-id="{new_id}"][data-order]').first.click()
        board, color_input = open_slide_menu()
        observations["after_reload"] = observe_color(board, color_input)
        assert observations["after_reload"]["visibleColor"] == "rgb(165, 28, 48)", observations
        assert observations["after_reload"]["menuColor"] == observations["after_reload"]["visibleColor"], observations
        assert observations["after_reload"]["backgroundImage"] == "none", observations
        authed_page.screenshot(path=str(evidence_dir / "slide-background.png"))
        observations["result"] = "PASS"
    finally:
        observations["network"] = requests
        observations["runtime_errors"] = runtime_errors
        observations["loader_visible"] = authed_page.locator("#initial-loader").is_visible()
        authed_page.screenshot(path=str(evidence_dir / "terminal-state.png"))
        (evidence_dir / "slide-background.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2))
        try:
            authed_page.goto("about:blank", wait_until="commit")
        finally:
            cleanup = delete_presentation(api_client, auth_token, presentation_id, owner="qa-28732")
            observations["cleanup"] = cleanup.status
            (evidence_dir / "slide-background.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2))
            assert cleanup.status in {"success", "already_absent"}


from copy import deepcopy
from tests.ui.test_editor_text_blocks import editor_text_blocks_presentation, _click_history_button


def _additional_gradient_slide(payload, slide_id):
    return next(slide for slide in payload['slides'] if str(slide['id']) == str(slide_id))


def _open_additional_slide_menu(page):
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(board).to_be_visible(timeout=60000)
    board.click(position={'x': 12, 'y': 12}, button='right')
    command = page.get_by_text('Редактировать слайд', exact=True)
    expect(command).to_be_visible(timeout=10000)
    command.click()
    return board


@pytest.mark.parametrize('kind,label,css_kind', [
    ('gradient-linear', 'Линейный градиент', 'linear-gradient('),
    ('gradient-radial', 'Радиальный градиент', 'radial-gradient('),
    ('gradient-angular', 'Угловой градиент', 'conic-gradient('),
    ('gradient-diamond', 'Алмазный градиент', 'data:image/svg+xml'),
], ids=["linear", "radial", "angular", "diamond"])
@pytest.mark.skipif(
    not os.getenv("SLIDER_QA_LEGACY_SOURCE_DIR"),
    reason="TEST_DATA_UNAVAILABLE: укажите SLIDER_QA_LEGACY_SOURCE_DIR с исходным снимком 767427",
)
def test_slide_gradient_type_history_and_persistence(
    authed_page, api_client, auth_token, ui_base_url,
    editor_text_blocks_presentation, kind, label, css_kind, browser_name,
):
    """Смена типа UI: Undo/Redo, независимое сохранение и удаление старого градиента."""
    page, pid = authed_page, editor_text_blocks_presentation
    evidence = Path(os.environ['SLIDER_QA_EVIDENCE_DIR']) / kind
    evidence.mkdir(parents=True, exist_ok=True)
    result = {'kind': kind, 'browser': os.environ.get('SLIDER_QA_BROWSER_LABEL', browser_name), 'browser_version': page.context.browser.version, 'user_agent': page.evaluate('navigator.userAgent'), 'status': 'RUNNING', 'owned_id': pid, 'steps': []}
    try:
        source = Path(os.environ['SLIDER_QA_LEGACY_SOURCE_DIR']) / 'legacy-source-767427.json'
        wrapper = json.loads(source.read_text())
        payload = wrapper.get('api_rest', wrapper)
        payload = json.loads(payload) if isinstance(payload, str) else payload
        payload = deepcopy(payload)
        slide = deepcopy(next(s for s in payload['slides'] if s['id'] == 27))
        slide.update(order=1, items=[], itemCount=0, bgMode='gradient')
        config = slide['newGradientConfig']
        initial_type = 'gradient-radial' if kind == 'gradient-linear' else 'gradient-linear'
        config['type'] = initial_type
        config['gradientHandlePositions'] = [{'x': 0.5, 'y': 0.5}, {'x': 0.9, 'y': 0.5}, {'x': 0.5, 'y': 0.9}]
        payload['slides'] = [slide]
        payload['slideCount'] = 1
        set_presentation_json(api_client, auth_token, pid, payload)
        original = _additional_gradient_slide(get_presentation_json(api_client, auth_token, pid), 27)
        assert original['bgMode'] == 'gradient' and original['newGradientConfig'] == config
        url = f'{ui_base_url}/dashboard/edit_pres?presentation_id={pid}'
        def open_editor_ready():
            with page.expect_event('requestfinished', predicate=lambda request: '/frontend/editor-static/assets/index.js' in request.url, timeout=90000):
                page.goto(url, wait_until='commit')
            expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
            expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
        open_editor_ready()
        board = _open_additional_slide_menu(page)
        baseline_css = board.evaluate('b=>getComputedStyle(b).backgroundImage')
        selector = page.locator('.type-selector-row:visible')
        expect(selector).to_have_count(1)
        selector.click()
        page.get_by_text(label, exact=True).last.click()
        def persisted(predicate, description):
            return _additional_gradient_slide(wait_for_presentation_json(page, api_client, auth_token, pid,
                lambda data: predicate(_additional_gradient_slide(data, 27)), description=description, timeout_ms=30000), 27)
        saved = persisted(lambda s: s.get('newGradientConfig', {}).get('type') == kind and s.get('bgMode') == 'gradient', 'Новый тип градиента сохранён')
        saved_config = saved['newGradientConfig']
        css = board.evaluate('b=>getComputedStyle(b).backgroundImage')
        assert css_kind in css, (kind, css)
        if kind == 'gradient-diamond':
            assert board.evaluate("""async b=>{const v=getComputedStyle(b).backgroundImage;const url=v.slice(5,-2);const img=new Image();img.src=url;await img.decode();return img.naturalWidth>0&&img.naturalHeight>0}"""), 'SVG алмазного градиента не загрузился'
        _click_history_button(page, 'Undo action')
        undone = persisted(lambda s: s.get('newGradientConfig') == config, 'Undo восстановил исходный тип и точки градиента')
        assert board.evaluate('b=>getComputedStyle(b).backgroundImage') == baseline_css
        _click_history_button(page, 'Redo action')
        persisted(lambda s: s.get('newGradientConfig') == saved_config, 'Redo восстановил выбранный тип и точки')
        assert board.evaluate('b=>getComputedStyle(b).backgroundImage') == css
        result['steps'].append({'type': kind, 'undo': 'PASS', 'redo': 'PASS'})
        open_editor_ready()
        board = page.locator('#editorLayer #board[data-cur-board="current"]')
        assert board.evaluate('b=>getComputedStyle(b).backgroundImage') == css
        assert _additional_gradient_slide(get_presentation_json(api_client, auth_token, pid), 27)['newGradientConfig'] == saved_config
        result['steps'].append({'reopen-gradient': 'PASS', 'css': css[:400]})
        _open_additional_slide_menu(page)
        page.get_by_text('Цвет', exact=True).first.click()
        persisted(lambda s: s.get('bgMode') == 'color' and not s.get('newGradientConfig'), 'Одноцветный режим удалил старый градиент')
        expect(board).to_have_css('background-image', 'none')
        open_editor_ready()
        expect(board).to_have_css('background-image', 'none')
        assert _additional_gradient_slide(get_presentation_json(api_client, auth_token, pid), 27)['bgMode'] == 'color'
        result['steps'].append({'color-mode': 'PASS', 'reopen-color': 'PASS'})
        result['status'] = 'PASS'
    except BaseException as error:
        result.update(status='FAIL', error_type=type(error).__name__, reason=str(error)[:1800])
        raise
    finally:
        try:
            page.screenshot(path=str(evidence/'final.png'))
        finally:
            (evidence/'runtime.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
            page.goto('about:blank', wait_until='commit')


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}
