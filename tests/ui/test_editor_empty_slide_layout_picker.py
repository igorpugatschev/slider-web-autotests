"""Bitrix 29398: автоматический выбор макета зависит от содержимого документа."""
import re
from urllib.parse import parse_qs, urlsplit

import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import delete_presentation, get_presentation_json, wait_for_presentation_json
from tests.ui.helpers.ui_owned_document import close_templates_panel, open_ui_draft
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text

pytestmark = [pytest.mark.ui, allure.story("макеты в пустой презентации")]
PANEL = "#guide-templates"
BOARD = '#editorLayer #board[data-cur-board="current"]'
ITEMS = BOARD + ' [id="item_parent"][data-inboard="1"]'


def open_template(page, base, template):
    open_ui_draft(page, base, template_id=template)
    panel = page.locator(PANEL)
    expect(page.locator("#list [data-order]")).to_have_count(1)
    expect(page.locator(ITEMS)).to_have_count(0)
    return panel


@pytest.mark.concurrent_safe("readonly")
def test_empty_drafts_show_selected_template_layouts(authed_page, ui_base_url):
    """AC1/2/7: две разные галереи и повторное создание из первого шаблона."""
    for template, count in [(934, 23), (917, 15), (934, 23)]:
        panel = open_template(authed_page, ui_base_url, template)
        expect(panel.locator('[data-testid^="template-item-"]')).to_have_count(count)


@pytest.mark.concurrent_safe("readonly")
def test_slow_open_does_not_flash_layout_picker(authed_page, ui_base_url):
    """AC3: наблюдаем каждый отрисованный кадр, включая первоначальную загрузку."""
    page = authed_page
    page.add_init_script("""
        window.pickerTransitions = [];
        function observe() {
            const el = document.querySelector('#guide-templates');
            const visible = !!(el && el.getBoundingClientRect().width &&
                getComputedStyle(el).visibility !== 'hidden' && el.getBoundingClientRect().right > 0);
            if (window.pickerTransitions.at(-1) !== visible) window.pickerTransitions.push(visible);
            requestAnimationFrame(observe);
        }
        requestAnimationFrame(observe);
    """)
    session = page.context.new_cdp_session(page)
    try:
        session.send("Network.enable")
        session.send("Network.emulateNetworkConditions", dict(
            offline=False, latency=350, downloadThroughput=900000, uploadThroughput=900000))
        open_template(page, ui_base_url, 934)
        page.wait_for_timeout(2500)  # окно наблюдения после показа
        assert page.evaluate("window.pickerTransitions.filter(Boolean).length") == 1
        assert page.evaluate("window.pickerTransitions.at(-1)") is True
    finally:
        session.detach()


@pytest.mark.concurrent_safe("owned")
def test_last_object_controls_picker_after_reopen(
    authed_page, ui_base_url, api_client, auth_token, qa_owned_resources,
):
    """AC4/5/6/8: добавить один объект, открыть копию, удалить, открыть снова."""
    page = authed_page
    panel = open_template(page, ui_base_url, 934)
    source = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
    close_templates_panel(page)
    with page.expect_response(lambda r: r.url.endswith("/api/rest_presentation")
                              and r.request.method == "POST"
                              and r.request.post_data_json.get("mode") == "set"
                              and r.request.post_data_json.get("id_pres") == 0, timeout=60000) as saved:
        text_id = _create_text_block(page, "Основной текст", "main")
        _type_and_save_text(page, text_id, "Объект для проверки макета")
    result = saved.value.json()
    pid = int(result["presentation_id"])
    assert result["success"] and pid > 0 and pid != source
    qa_owned_resources.created("presentation", pid)
    try:
        wait_for_presentation_json(page, api_client, auth_token, pid,
                                   lambda p: len(p["slides"][0]["items"]) == 1,
                                   description="Сохранена копия с одним объектом")
        back = page.get_by_role("button").first
        back.hover()
        expect(page.get_by_text("Назад", exact=True)).to_be_visible()
        back.click()
        page.locator(f'a[href$="presentation_id={pid}"]').first.click()
        page.wait_for_url(re.compile(rf"edit_pres\?presentation_id={pid}$"), wait_until="commit")
        item = page.locator(ITEMS)
        expect(item).to_have_count(1, timeout=60000)
        expect(item).to_contain_text("Объект для проверки макета", timeout=60000)
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
        expect(panel).to_be_hidden()
        item.click(button="right")
        page.get_by_text("Удалить", exact=True).last.click()
        expect(item).to_have_count(0)
        expect(panel).to_be_visible()
        close_templates_panel(page)
        back.hover()
        expect(page.get_by_text("Назад", exact=True)).to_be_visible()
        back.click()
        saved_link = page.locator(f'a[href$="presentation_id={pid}"]').first
        expect(saved_link).to_be_visible(timeout=60000)
        wait_for_presentation_json(page, api_client, auth_token, pid,
                                   lambda p: not p["slides"][0]["items"],
                                   description="Удаление последнего объекта сохранено")
        saved_link.click()
        page.wait_for_url(re.compile(rf"edit_pres\?presentation_id={pid}$"), wait_until="commit")
        expect(panel).to_be_visible(timeout=60000)
        expect(item).to_have_count(0)
    finally:
        qa_owned_resources.require_owned("presentation", pid)
        delete_presentation(api_client, auth_token, pid, owner="layout-picker")


@pytest.mark.concurrent_safe("readonly")
def test_existing_presentation_keeps_slides_when_opened(authed_page, ui_base_url, api_client, auth_token):
    """AC9: сравнить все сохранённые слайды существующего документа до и после открытия."""
    page = authed_page
    page.goto(ui_base_url + "/dashboard/presentations")
    links = page.locator('a[href*="edit_pres?presentation_id="]')
    expect(links.first).to_be_visible(timeout=60000)
    for link in links.all():
        pid = int(re.search(r"presentation_id=(\d+)", link.get_attribute("href")).group(1))
        before = get_presentation_json(api_client, auth_token, pid)["slides"]
        if len(before) > 1 and before[0]["items"]:
            break
    else:
        pytest.fail("На дашборде нет ранее созданной непустой многостраничной презентации")
    page.locator(f'a[href$="edit_pres?presentation_id={pid}"]').first.click()
    page.wait_for_url(re.compile(rf"edit_pres\?presentation_id={pid}$"), wait_until="commit")
    for reopen in (False, True):
        if reopen:
            page.reload()
        expect(page.locator("#list [data-order]")).to_have_count(len(before), timeout=60000)
        expect(page.locator(ITEMS).first).to_be_visible(timeout=60000)
        expect(page.locator(PANEL)).to_be_hidden()
        assert get_presentation_json(api_client, auth_token, pid)["slides"] == before
