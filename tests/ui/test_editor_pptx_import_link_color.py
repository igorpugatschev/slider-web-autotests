"""TC-27634-LINKCOLOR-001 — цвет ссылки, импортированной из PPTX, должен быть «Акцент 2».

Задача 27634 («Конвертор. Гиперссылки»), обязательный критерий:
при импорте PPTX цвет гиперссылки берётся строго «Акцент 2» из настроек стиля
(решение в карточке: это фича, а не баг).

Строгий oracle:
    normalized_hex(computed color of a[data-link] в редакторе)
        == normalized_hex(accent2 палитры созданной презентации)
    и href ссылки == URL из PPTX-фикстуры.

На стенде olddev (frontend d6f6b8364, backend 6b807567) ожидается нарушение:
цвет ссылки = #1F497D (Office dk2/«Текст 2»), accent2 палитры = #C0504D,
при подмене accent2 темы на #00B050 цвет ссылки не меняется — BUG-27634-1.
Поэтому тест помечен xfail(strict=True) с raises=ImportedLinkColorStageDefect:
после исправления дефекта он станет XPASS и strict-маркер потребует его снять.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import allure
import pytest

from utils.test_layer_contracts import ExpectedStageDefect
from utils.api_steps import authorized_get, authorized_post

TC_ID = "TC-27634-LINKCOLOR-001"
LINK_URL = "https://example.com/qa-27634-import"
FIXTURE = Path(__file__).resolve().parents[2] / "data" / "pptx" / "import_link_fixture.pptx"

_RGB_RE = re.compile(r"rgba?\((\d+),\s*(\d+),\s*(\d+)")


class ImportedLinkColorStageDefect(ExpectedStageDefect):
    """Цвет импортированной ссылки не равен «Акценту 2» палитры презентации."""


def _normalize_color(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    match = _RGB_RE.match(value)
    if match:
        return "#%02X%02X%02X" % tuple(int(part) for part in match.groups())
    if value.startswith("#"):
        return value.upper()
    return value.upper()


def _presentation_ids(page) -> list[int]:
    payload = page.evaluate(
        """async () => {
            const r = await fetch('/api/v1/dashboard/presentation?page=1&limit=24', {credentials: 'include'});
            const j = await r.json();
            const d = j.data;
            const items = Array.isArray(d) ? d : (d && (d.items || d.presentations)) || [];
            return items.map(i => i.id ?? i.web_id ?? i.presentation_id).filter(v => typeof v === 'number');
        }"""
    )
    return list(payload)


def _palette(api_client, token: str, presentation_id: int) -> dict:
    response = authorized_post(api_client, "/api/rest_presentation", token, json={"id_pres": presentation_id, "mode": "get", "api": {}})
    assert response.status_code == 200, f"rest_presentation get: {response.status_code}"
    body = response.json()
    api = body.get("api")
    if isinstance(api, str):
        import json

        api = json.loads(api)
    return (api or {}).get("colors") or {}


def _editor_link_state(page, presentation_id: int) -> dict:
    return page.evaluate(
        """() => {
            const board = document.querySelector('#board[data-cur-board="current"]') || document;
            const link = board.querySelector('a[data-link][href="https://example.com/qa-27634-import"]');
            const content = board.querySelector('#content[data-id]');
            return {
                href: link ? link.getAttribute('href') : null,
                color: link ? getComputedStyle(link).color : null,
                linkColorVar: content ? content.style.getPropertyValue('--link-color') : null,
            };
        }"""
    )


def _presentation_ids_api(api_client, token) -> list[int]:
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", token, params={"page": 1, "limit": 12, "title": "my"})
    assert response.status_code == 200, f"dashboard presentation list status {response.status_code}"
    body = response.json()
    data = body.get("data")
    items = data if isinstance(data, list) else ((data or {}).get("items") or (data or {}).get("presentations") or [])
    ids: list[int] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = item.get("id")
        if value is None:
            value = item.get("web_id") or item.get("presentation_id")
        if isinstance(value, int):
            ids.append(value)
    return ids


def _ensure_dashboard_session(page, ui_base_url) -> None:
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(3000)
    if "/auth/login" not in page.url:
        return
    email = os.environ.get("QA_CONTENT_EMAIL")
    password = os.environ.get("QA_CONTENT_PASSWORD")
    assert email and password, "нет QA_CONTENT_EMAIL/QA_CONTENT_PASSWORD для реального логина дашборда"
    page.fill('input[name="email"]', email)
    page.fill('input[name="password"]', password)
    page.click("button.Auth__submit")
    page.wait_for_url("**/dashboard**", timeout=60000)
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(3000)


@allure.feature("Editor import")
@allure.story("цвет импортированной гиперссылки = Акцент 2")
@pytest.mark.ui
@pytest.mark.xfail(
    reason="BUG-27634-1: цвет ссылки при импорте PPTX не берётся из «Акцента 2» (см. .reports/qa-27634/bug-import-link-color.md)",
    raises=ImportedLinkColorStageDefect,
    strict=True,
)
def test_imported_pptx_link_uses_accent2_color(
    content_authed_page,
    ui_base_url,
    api_client,
    content_auth_token,
    tmp_path,
):
    assert FIXTURE.exists(), f"нет pptx-фикстуры: {FIXTURE}"
    page = content_authed_page

    import json
    from urllib.parse import parse_qs, urlsplit
    from pptx import Presentation
    from playwright.sync_api import expect
    from tests.ui.editor_content_helpers import get_presentation_json, delete_presentation
    from tests.ui.editor_regression_helpers import presentation_is_absent

    marker = "pptx-link-color-" + uuid.uuid4().hex
    disposable_file = tmp_path / (marker + ".pptx")
    pptx = Presentation(str(FIXTURE))
    runs = [run for slide in pptx.slides for shape in slide.shapes
            if shape.has_text_frame for paragraph in shape.text_frame.paragraphs
            for run in paragraph.runs]
    assert runs, "Нет текста для уникального маркера импортируемой копии"
    runs[0].text += " " + marker
    pptx.save(str(disposable_file))
    restored = Presentation(str(disposable_file))
    assert any(run.hyperlink.address == LINK_URL
               for slide in restored.slides for shape in slide.shapes
               if shape.has_text_frame for paragraph in shape.text_frame.paragraphs
               for run in paragraph.runs), "Маркер повредил исходную гиперссылку PPTX"
    owned_id = None
    try:
        with page.expect_response(lambda response:
            "/api/v1/dashboard/presentation" in response.url
            and response.request.method == "GET", timeout=90000):
            page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded", timeout=90000)
        page.get_by_role("button").filter(has_text="Импорт презентации").last.click(timeout=30000)
        file_input = page.locator('input[type="file"]')
        expect(file_input).to_have_count(1, timeout=30000)
        file_input.set_input_files(str(disposable_file))
        page.wait_for_url(re.compile(r"presentation_id=[1-9]\d*"), timeout=90000)
        imported_url = urlsplit(page.url)
        expected_origin = urlsplit(ui_base_url)
        assert (imported_url.scheme, imported_url.netloc) == (expected_origin.scheme, expected_origin.netloc)
        assert imported_url.path == "/dashboard/edit_pres"
        candidate_id = int(parse_qs(imported_url.query)["presentation_id"][0])
        payload = get_presentation_json(api_client, content_auth_token, candidate_id)
        assert marker in json.dumps(payload, ensure_ascii=False), (
            f"CLEANUP_GAP: принадлежность presentation {candidate_id} не доказана; не удалять автоматически"
        )
        owned_id = candidate_id
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=90000)
        link = page.locator(f'#board[data-cur-board="current"] a[data-link][href="{LINK_URL}"]')
        expect(link).to_be_visible(timeout=90000)
        palette = payload.get("colors") or {}
        accent2 = _normalize_color(palette.get("accent2"))
        assert accent2 and re.fullmatch(r"#[0-9A-F]{6}", accent2), f"Некорректный accent2: {palette}"
        expected_rgb = "rgb(%d, %d, %d)" % tuple(int(accent2[i:i+2], 16) for i in (1, 3, 5))
        observations = []
        for attempt in range(2):
            if attempt:
                page.reload(wait_until="domcontentloaded", timeout=90000)
                expect(page.locator("#initial-loader")).to_be_hidden(timeout=90000)
                expect(link).to_be_visible(timeout=90000)
            expect(link).to_have_attribute("href", LINK_URL)
            try:
                expect(link).to_have_css("color", expected_rgb, timeout=15000)
            except AssertionError:
                pass
            state = _editor_link_state(page, owned_id)
            observations.append(state)
            assert state.get("href") == LINK_URL, f"Потерян href: {state}"
            if _normalize_color(state.get("color")) == accent2:
                break
        evidence = {"presentation_id": owned_id, "marker": marker,
                    "observations": observations, "accent2": accent2}
        evidence_dir = Path(".reports/27634-link-color")
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "runtime.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
        page.screenshot(path=str(evidence_dir / "runtime.png"))
        allure.attach(json.dumps(evidence, ensure_ascii=False), name="import-link-color",
                      attachment_type=allure.attachment_type.JSON)
        if _normalize_color(state.get("color")) != accent2:
            raise ImportedLinkColorStageDefect(
                f"{TC_ID}: link={state.get('color')}, accent2={accent2}, presentation_id={owned_id}; повтор после reload"
            )
    finally:
        if owned_id is None:
            evidence_dir = Path(".reports/27634-import-precondition")
            evidence_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(evidence_dir / "page.png"), full_page=True)
            (evidence_dir / "page.txt").write_text(page.locator("body").inner_text())
            (evidence_dir / "controls.json").write_text(json.dumps({
                "url":page.url,
                "imports":page.get_by_role("button").filter(has_text="Импорт презентации").all_text_contents(),
                "inputs":page.locator("input").evaluate_all("els => els.map(e => ({type:e.type, name:e.name, accept:e.accept}))"),
            },ensure_ascii=False,indent=2))
        if owned_id is not None:
            delete_presentation(api_client, content_auth_token, owned_id, owner="qa-27634-import-link")
            assert presentation_is_absent(api_client, content_auth_token, owned_id)
