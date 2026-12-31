"""MR !843: проверяем права Flask и результат открытия документа в редакторе."""

import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from clients.api_client import APIClient
from config.settings import get_admin_credentials
from tests.ui.editor_content_helpers import _dashboard_presentation_ids, delete_presentation, wait_for_presentation_json
from tests.ui.test_editor_bright_business_generation import (
    _await_created_receipt, _install_owned_guard, ai_budget_ready,
)
from tests.ui.helpers.editor_entry import login, open_presentation
from tests.ui.helpers.ui_owned_document import close_templates_panel, create_ui_document, dispose_ui_document
from tests.ui.test_editor_text_blocks import (
    _create_text_block, _persisted_text_item, _select_text_frame,
    _selected_text_move_border, _type_and_save_text,
)
from utils.api_steps import authorized_get, authorized_post
from utils.auth import login_access_token

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta]
EDIT = "/api/rest_presentation"
SOURCE = "/api/v2/template-source/3579"


def test_editor_grant(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir):
    """Один получатель до выдачи права, после выдачи и после отзыва на одноразовой презентации."""
    browser = authed_page.context.browser
    with browser.new_context() as admin, browser.new_context(viewport={"width": 1600, "height": 950}) as recipient, APIClient(base_url=ui_base_url) as client:
        token = login_access_token(client, email_variable="QA_CONTENT_EMAIL",
                                   password_variable="QA_CONTENT_PASSWORD", role_label="Редактор", on_missing="fail")
        editor = recipient.new_page()
        login(editor, ui_base_url, email=os.environ["QA_CONTENT_EMAIL"], password=os.environ["QA_CONTENT_PASSWORD"])
        panel = admin.new_page()
        login(panel, ui_base_url, **get_admin_credentials())
        panel.goto(ui_base_url + "/admin/shared-content", wait_until="domcontentloaded")
        expect(panel.locator("#contentId")).to_be_visible()
        doc = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
        qa_owned_resources.created("presentation", doc.id)
        try:
            read = {"id_pres": doc.id, "mode": "get"}
            _denied(authorized_post(client, EDIT, token, json=read), 403)
            _denied(authorized_post(client, EDIT, token, json={**read, "mode": "set", "api": doc.read(), "cover": ""}), 403)
            assert "QA-owned-" in str(doc.read()["slides"])
            panel.locator("#contentId").fill(str(doc.id))
            panel.locator("#targetValue").fill(os.environ["QA_CONTENT_EMAIL"])
            endpoint = "/api/v1/admin/shared-content"
            with panel.expect_response(lambda r: urlsplit(r.url).path == endpoint and r.request.method == "POST") as grant:
                panel.get_by_role("button", name="Предоставить доступ").click()
            share_id = int(grant.value.json()["share_id"])
            try:
                assert authorized_post(client, EDIT, token, json=read).status_code == 200
                open_presentation(editor, ui_base_url, doc.id)
                close_templates_panel(editor)
                expect(editor.locator("#editorLayer").get_by_text(re.compile("QA-owned-")).first).to_be_visible()
                marker = "QA-editor-" + uuid4().hex
                _type_and_save_text(editor, _create_text_block(editor, "Основной текст", "main"), marker)
                wait_for_presentation_json(editor, api_client, auth_token, doc.id,
                    lambda d: marker in str(d["slides"]), description="Владелец видит правку редактора")
                editor.screenshot(path=qa_artifact_dir / "shared.png")
            finally:
                panel.once("dialog", lambda dialog: dialog.accept())
                with panel.expect_response(lambda r: urlsplit(r.url).path == f"{endpoint}/{share_id}") as revoke:
                    panel.locator(f'button[onclick="removeShare({share_id})"]').click()
                assert revoke.value.ok
            _denied(authorized_post(client, EDIT, token, json=read), 403)
        finally:
            qa_owned_resources.cleanup("presentation", doc.id, lambda _: dispose_ui_document(doc))


def test_private_template(authed_page, ui_base_url, api_client, auth_token):
    """Личный шаблон из каталога: владелец, посторонний и потеря сессии."""
    catalog = authorized_get(api_client, "/api/v1/dashboard/templates", auth_token,
                             params={"page": 1, "limit": 12, "title": "my"})
    assert catalog.status_code == 200
    templates = [t for t in catalog.json()["data"] or [] if t.get("web_id") and not t.get("search_visible")]
    assert templates, "Нужен личный закрытый шаблон в каталоге тестового аккаунта"
    pid = int(templates[0]["web_id"])
    path = f"/api/v2/template-source/{pid}"
    source = authorized_get(api_client, path, auth_token)
    assert source.status_code == 200 and source.json()["template_source"] is True
    with APIClient(base_url=ui_base_url) as visitor:
        _denied(visitor.get(path), 401)
        other = login_access_token(visitor, email_variable="QA_CONTENT_EMAIL",
                                   password_variable="QA_CONTENT_PASSWORD", role_label="Читатель", on_missing="fail")
        _denied(authorized_get(visitor, path, other), 404)
    with authed_page.context.browser.new_context() as context:
        tab = context.new_page()
        login(tab, ui_base_url)
        # Истечение обоих токенов на клиенте: редактор должен уйти на выход до загрузки данных.
        tab.wait_for_function("Boolean(localStorage.getItem('access_token') && localStorage.getItem('refresh_token'))")
        tab.clock.set_fixed_time(datetime.now(timezone.utc) + timedelta(days=3650))
        reads = []
        tab.on("response", lambda r: reads.append(r.status) if urlsplit(r.url).path == path else None)
        with tab.expect_request(lambda r: urlsplit(r.url).path == "/logout", timeout=30000):
            tab.goto(f"{ui_base_url}/dashboard/edit_pres?presentation_id={pid}&from_template=1",
                     wait_until="commit")
        tab.wait_for_url(lambda url: urlsplit(url).path != "/dashboard/edit_pres", wait_until="commit")
        assert not reads, "Истёкшая сессия не должна загружать шаблон"


def _denied(response, status):
    assert response.status_code == status, f"{response.request.url.path}: HTTP {response.status_code}"
    assert "QA-owned-" not in response.text
    if "application/json" in response.headers.get("content-type", ""):
        body = response.json()
        assert not body.get("api") and not body.get("success")


@pytest.fixture
def public_source(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir):
    """Исходник «Яркий бизнес» доступен для выбора, запись разрешаем только в новые копии."""
    page = authed_page
    page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
    source = authorized_get(api_client, SOURCE, auth_token)
    assert source.status_code == 200 and source.json()["template_source"] is True
    _denied(authorized_post(api_client, EDIT, auth_token, json={"id_pres": 3579, "mode": "get"}), 403)
    owned, result = [], {}
    _install_owned_guard(page, qa_owned_resources, owned, qa_artifact_dir, result)
    cache = """async () => {
      if (!(await indexedDB.databases()).some(d => d.name === 'keyval-store')) return [];
      const db = await new Promise((ok, fail) => {
        const req = indexedDB.open('keyval-store');
        req.onsuccess = () => ok(req.result); req.onerror = () => fail(req.error);
      });
      try {
        const store = db.transaction('keyval').objectStore('keyval');
        return (await Promise.all(['3579',3579,'3579_actions'].map(key => new Promise((ok, fail) => {
          const req = store.get(key);
          req.onsuccess = () => ok(req.result); req.onerror = () => fail(req.error);
        })))).filter(v => v !== undefined);
      } finally { db.close(); }
    }"""
    before = page.evaluate(cache)
    try:
        yield owned
        assert not result.get("protected_writes")
        assert page.evaluate(cache) == before, "Изменился локальный кэш шаблона"
        assert authorized_get(api_client, SOURCE, auth_token).content == source.content
    finally:
        for pid in owned:
            qa_owned_resources.cleanup("presentation", pid, lambda _: delete_presentation(
                api_client, auth_token, pid, owner=qa_owned_resources.namespace, raise_on_failure=True))


@pytest.mark.concurrent_safe("owned")
def test_template_links(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources,
                        qa_artifact_dir, public_source):
    """Обе ссылки в одном профиле создают независимые документы без переноса правок."""
    page = authed_page
    markers = []
    for suffix, name in (("&from_template=1", "direct"), ("", "legacy")):
        reads = []
        def observe(response):
            request = response.request
            if urlsplit(response.url).path == EDIT and request.method == "POST":
                if request.post_data_json.get("mode") == "get":
                    reads.append(response.status)
        page.on("response", observe)
        with page.expect_response(lambda r: urlsplit(r.url).path == SOURCE, timeout=60000) as loaded:
            page.goto(ui_base_url + "/dashboard/edit_pres?presentation_id=3579" + suffix,
                      wait_until="commit", timeout=60000)
        assert loaded.value.status == 200 and loaded.value.json()["template_source"] is True
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
        expect(page.get_by_test_id("preview-button")).to_be_enabled(timeout=60000)
        page.remove_listener("response", observe)
        assert reads == ([] if suffix else [403])
        close_templates_panel(page)
        for previous in markers:
            expect(page.get_by_text(previous)).to_have_count(0)
        marker = "QA-template-" + uuid4().hex
        _type_and_save_text(page, _create_text_block(page, "Основной текст", "main"), marker)
        page.wait_for_url(lambda url: int(parse_qs(urlsplit(url).query).get("presentation_id", ["0"])[0])
                          not in (0, 3579, *public_source[:len(markers)]), wait_until="commit", timeout=60000)
        created = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
        _await_created_receipt(page, qa_owned_resources, created)
        assert len(public_source) == len(markers) + 1 and public_source[-1] == created
        data = wait_for_presentation_json(page, api_client, auth_token, public_source[-1],
            lambda d: marker in str(d["slides"]), description="Правка в новой презентации")
        assert not any(previous in str(data["slides"]) for previous in markers)
        markers.append(marker)
        page.screenshot(path=qa_artifact_dir / f"{name}.png")
        print(name, reads, public_source[-1])


@pytest.mark.ai
@pytest.mark.ai_transport
@pytest.mark.concurrent_safe("owned")
def test_ai_from_catalog(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources,
                         qa_artifact_dir, ai_budget_ready):
    """Форма получает макеты через template-source, итог сохраняется отдельно от каталога."""
    page = authed_page
    page.goto(ui_base_url + "/dashboard/presentations", wait_until="domcontentloaded")
    expect(page.locator('a[href*="edit_pres?presentation_id="]').first).to_be_visible(timeout=60000)
    page.get_by_role("button", name="Создать с ИИ Создать презентацию с помощью ИИ", exact=True).click()
    dialog = page.get_by_role("dialog").filter(has_text="Выберите шаблон")
    dialog.get_by_role("radio", name="Готовые шаблоны", exact=True).click()
    dialog.locator('img[class*="templateCardImage"]').first.click()
    page.screenshot(path=qa_artifact_dir / "catalog.png")
    with page.expect_response(lambda r: "/api/v2/template-source/" in r.url, timeout=60000) as loaded:
        page.get_by_role("button", name="Продолжить с этим шаблоном", exact=True).click()
    iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
    source = int(parse_qs(urlsplit(iframe.get_attribute("src")).query)["template_presentation_id"][0])
    endpoint = f"/api/v2/template-source/{source}"
    assert urlsplit(loaded.value.url).path == endpoint
    initial = loaded.value.json()
    assert initial["template_source"] is True and initial["api"]
    _denied(authorized_post(api_client, EDIT, auth_token, json={"mode": "get", "id_pres": source}), 403)
    owned, result = [], {}
    _install_owned_guard(page, qa_owned_resources, owned, qa_artifact_dir, result)
    try:
        form = iframe.content_frame
        prompt = form.locator("textarea#editContent")
        expect(prompt).to_be_visible(timeout=60000)
        form.locator("#guide-create-presentation-picture").get_by_text("Нет", exact=True).click()
        topic = "Создай два слайда про городские парки: озеленение и прогулочные маршруты. Без картинок."
        prompt.fill(topic)
        expect(prompt).to_have_value(topic)
        page.bring_to_front()
        print("Шаблон", source, page.evaluate("({visible:document.visibilityState,focus:document.hasFocus()})"))
        page.screenshot(path=qa_artifact_dir / "form.png")
        form.locator("#guide-create-presentation-btn").click()
        create = form.get_by_role("button", name="Создать", exact=True, disabled=False)
        expect(create.or_(form.get_by_role("alert")).first).to_be_visible(timeout=300000)
        expect(create).to_be_enabled()
        page.screenshot(path=qa_artifact_dir / "structure.png")
        create.click()
        page.wait_for_url(lambda url: "/dashboard/edit_pres" in url and
                          int(parse_qs(urlsplit(url).query).get("presentation_id", ["0"])[0]) not in (0, source),
                          timeout=180000)
        expect(page.locator("#guide-create-presentation")).to_be_enabled(timeout=360000)
        pid = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
        _await_created_receipt(page, qa_owned_resources, pid)
        assert pid in owned and not result.get("protected_writes")
        wait_for_presentation_json(page, api_client, auth_token, pid,
            lambda d: len(d["slides"]) >= 2 and "парк" in str(d["slides"]).lower()
                      and not any(s.get("isGenerating") for s in d["slides"]),
            description="Сохранены слайды про парки", timeout_ms=120000)
        open_presentation(page, ui_base_url, pid)
        expect(page.locator("#editorLayer").get_by_text(re.compile("парк", re.I)).first).to_be_visible(timeout=30000)
        page.screenshot(path=qa_artifact_dir / "generated.png")
        assert authorized_get(api_client, endpoint, auth_token).json()["api"] == initial["api"]
        if len(owned) > 1:
            ids = _dashboard_presentation_ids(api_client, auth_token, "my", min(owned))
            print("Созданы", owned, "доступны на дашборде", sorted(set(ids) & set(owned)))
            page.goto(ui_base_url + "/dashboard/presentations", wait_until="commit")
            for created in set(ids) & set(owned):
                expect(page.locator(f'a[href$="presentation_id={created}"]').first).to_be_attached(timeout=30000)
            page.screenshot(path=qa_artifact_dir / "copies.png")
        assert owned == [pid], "Один запуск должен создать одну презентацию"
    finally:
        for pid in owned:
            assert pid != source
            qa_owned_resources.cleanup("presentation", pid, lambda _: delete_presentation(
                api_client, auth_token, pid, owner=qa_owned_resources.namespace, raise_on_failure=True))


@pytest.mark.concurrent_safe("owned")
def test_owner_and_guest(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir):
    """Владелец сохраняет правку, а публичный просмотр не даёт гостю прав редактора."""
    page = authed_page
    doc = create_ui_document(page, ui_base_url, api_client, auth_token)
    qa_owned_resources.created("presentation", doc.id)
    try:
        print("Собственная презентация", doc.id)
        with page.expect_response(lambda r: urlsplit(r.url).path == EDIT and r.request.method == "POST"
                                  and r.request.post_data_json.get("mode") == "get") as loaded:
            failures, _ = open_presentation(page, ui_base_url, doc.id)
        assert loaded.value.status == 200
        expect(page.locator("#editorLayer").get_by_text(re.compile("QA-owned-")).first).to_be_visible()
        _select_text_frame(page, doc.text_id)
        box = _selected_text_move_border(page).bounding_box()
        assert box
        x, y = box["x"] + box["width"] / 2, box["y"] + 1
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y + 85, steps=12)
        page.mouse.up()
        marker = "QA-save-" + uuid4().hex[:12]
        text_id = _create_text_block(page, "Основной текст", "main")
        _type_and_save_text(page, text_id, marker)
        wait_for_presentation_json(
            page, api_client, auth_token, doc.id,
            lambda data: marker in str(data["slides"]) and
            _persisted_text_item(data, text_id)["top"] != _persisted_text_item(data, doc.text_id)["top"],
            description="Второй блок сохранён отдельно от первого",
        )
        page.reload(wait_until="domcontentloaded")
        expect(page.locator("#editorLayer").get_by_text(marker).first).to_be_visible(timeout=30000)
        page.screenshot(path=qa_artifact_dir / "reopened.png")
        assert not failures
        with APIClient(base_url=ui_base_url) as guest:
            for mode in ("get", "set"):
                _denied(guest.post(EDIT, json={"id_pres": doc.id, "mode": mode}), 401)
            for route in ("/dashboard/edit_pres", "/dashboard/edit_web_template"):
                _denied(guest.post(route, json={"id_pres": doc.id}), 401)
                _denied(authorized_post(api_client, route, auth_token, json={"id_pres": "bad"}), 400)
                # Старый HTML-редактор использует отдельный реестр документов.
                _denied(authorized_post(api_client, route, auth_token, json={"id_pres": 2147483647}), 404)
            _denied(guest.get(f"/api/v2/template-source/{doc.id}"), 401)
            preview = guest.get(f"/rest/preview/data?presentation_id={doc.id}")
            assert preview.status_code == 200 and marker in preview.text
            with page.context.browser.new_context() as context:
                viewer = context.new_page()
                with viewer.expect_response(lambda r: urlsplit(r.url).path == "/rest/preview/data", timeout=60000) as data:
                    viewer.goto(f"{ui_base_url}/presentation-{doc.id}", wait_until="commit")
                assert data.value.status == 200
                frame = viewer.frame_locator("iframe[src*='/rest/preview']:visible").first
                expect(frame.get_by_text(marker).first).to_be_visible(timeout=30000)
                expect(frame.locator("#initial-loader")).to_be_hidden(timeout=30000)
                viewer.screenshot(path=qa_artifact_dir / "public.png")
        _denied(authorized_post(api_client, EDIT, auth_token, json={"mode": "invalid", "id_pres": doc.id}), 400)
        _denied(authorized_get(api_client, f"/api/v2/template-source/{doc.id}", auth_token), 404)
        saved = doc.read()
        assert marker in str(saved["slides"])
    finally:
        qa_owned_resources.cleanup("presentation", doc.id, lambda _: dispose_ui_document(doc))
    _denied(authorized_get(api_client, f"/rest/preview/data?presentation_id={doc.id}", auth_token), 404)
    for mode in ("get", "set"):
        body = {"id_pres": doc.id, "mode": mode}
        if mode == "set":
            body.update(api=saved, cover="")
        _denied(authorized_post(api_client, EDIT, auth_token, json=body), 404)
