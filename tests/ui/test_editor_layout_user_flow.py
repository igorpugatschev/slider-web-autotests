"""Пользовательская смена макета: данные создаются только через интерфейс."""
import json
import re

import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    delete_presentation,
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.ui_owned_document import _record_document, close_templates_panel


@pytest.fixture
def layout_document(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    """Собственная копия готового шаблона, затем пользовательский текст."""
    page = authed_page
    created = []

    try:
        yield _prepare_layout_document(
            page, ui_base_url, api_client, auth_token, created, qa_owned_resources)
    finally:
        for pid in set(created):
            qa_owned_resources.require_owned("presentation", pid)
            try:
                allure.attach(
                    json.dumps(get_presentation_json(api_client, auth_token, pid),
                               ensure_ascii=False),
                    "Сохранённая собственная презентация перед очисткой",
                    allure.attachment_type.JSON,
                )
            finally:
                delete_presentation(api_client, auth_token, pid,
                                    owner="layout-ui-created", raise_on_failure=True)
                _record_document("cleaned", pid)


def _prepare_layout_document(page, ui_base_url, api_client, auth_token, created, resources):
    page.goto(ui_base_url + "/dashboard/presentations")
    page.get_by_role("button", name="Выбрать шаблон Создать презентацию из шаблона",
                     exact=True).click()
    page.get_by_role("radio", name="Готовые шаблоны", exact=True).click()
    page.get_by_role("link", name="Создать презентацию", exact=True).click()
    expect(page.locator("#editorLayer")).to_be_visible(timeout=120000)
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=120000)
    expect(page.get_by_test_id("preview-button")).to_be_enabled(timeout=60000)
    if not page.locator("#guide-templates").is_visible():
        page.get_by_role("button", name="Добавить слайд", exact=True).click()
    # Нулевой вариант — пустой слайд. Первый содержательный макет проверен в UI.
    template = page.locator('#guide-templates').get_by_test_id("template-item-1")
    expect(template).to_be_visible(timeout=30000)
    source_id = int(re.search(r"presentation_id=(\d+)", page.url).group(1))
    with page.expect_response(
        lambda response: "/api/rest_presentation" in response.url
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set"
        and response.request.post_data_json.get("id_pres") == 0,
        timeout=60000,
    ) as creation:
        template.click()
    result = creation.value.json()
    assert result.get("success") is True, "Создание собственной копии не подтверждено"
    pid = int(result["presentation_id"])
    assert pid > 0 and pid != source_id, "Шаблон-источник не является собственной копией"
    created.append(pid)
    resources.created("presentation", pid)
    _record_document("created", pid, "layout-user-flow")
    close_templates_panel(page)
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    # Прозрачный #content перекрыт видимым placeholder до входа в редактирование.
    # Пользователь дважды нажимает на контейнер блока, не на скрытый editor.
    main = board.locator('[data-text-type="main"][data-lorem-mode="temp_original"]')
    expect(main).to_have_count(1)
    main.dblclick()
    editable = main.locator('[contenteditable="true"]')
    expect(editable).to_have_count(1)
    editable.press("ControlOrMeta+A")
    editable.press("Backspace")
    page.keyboard.insert_text(
        "Команда сохраняет результаты исследования и исходный пользовательский текст.")
    page.keyboard.press("Escape")
    page.wait_for_url(
        lambda url: bool(created) and
        re.search(r"presentation_id=(\d+)", str(url)) is not None and
        int(re.search(r"presentation_id=(\d+)", str(url)).group(1)) == created[0],
        timeout=60000)
    # Выход на Дашборд — штатный триггер сохранения, не запись модели через API.
    with page.expect_response(
        lambda response: "/api/rest_presentation" in response.url
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set"
        and int(response.request.post_data_json.get("id_pres") or 0) == pid,
        timeout=60000,
    ) as saving:
        page.locator(
            '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
        ).click()
    assert saving.value.json().get("success") is True, "Сохранение перед выходом не подтверждено"
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    saved = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: "результаты исследования" in str(p["slides"]),
        description="Собственная UI-презентация сохранила пользовательский текст")
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
    expect(board).to_contain_text("результаты исследования")
    return page, pid, saved, board


def choose_layout(page, index):
    page.get_by_role("button", name="Сменить макет слайда", exact=True).click()
    expect(page.get_by_text("Выберите новый макет шаблона слайда", exact=True)
           ).to_be_visible()
    # CSS-module и скрытая галерея имеют похожие элементы: выбираем внутри окна.
    panel = page.locator('[class*="side_edit_wrapper-"]').filter(
        has=page.get_by_text("Выберите новый макет шаблона слайда", exact=True))
    panel.get_by_test_id(f"template-item-{index}").click()


@pytest.mark.ui
@allure.story("Текущий макет не изменяет содержимое")
def test_current_layout_is_noop(layout_document, api_client, auth_token):
    """AC5: повторный выбор не запускает генерацию и не меняет документ."""
    page, pid, before, board = layout_document
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/ai/v1/llm" in r.url else None)
    visible_before = board.inner_text()
    choose_layout(page, 1)
    expect(page.get_by_text("Этот макет уже выбран", exact=True)).to_be_visible()
    assert board.inner_text() == visible_before
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == before["slides"]
    assert not requests, "Повторный выбор текущего макета запустил LLM"


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Адаптация макета и отмена одним действием")
def test_adapted_layout_is_saved_and_one_undo_restores_source(
    layout_document, api_client, auth_token,
):
    """AC1/2/7: смена сохраняется, Undo возвращает исходный слайд целиком."""
    page, pid, before, board = layout_document
    visible_before = board.inner_text()
    choose_layout(page, 3)
    page.get_by_role("button", name="Ок", exact=True).click()
    expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
           ).to_be_visible(timeout=30000)
    expect(board).not_to_have_text(visible_before, use_inner_text=True, timeout=60000)
    expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
           ).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("результаты исследования", timeout=120000)
    assert board.inner_text() != visible_before, "Макет не изменил видимое содержимое"
    visible_changed = board.inner_text()
    expect(page.get_by_text("Не удалось сменить макет", exact=True)).to_be_hidden()
    page.get_by_role("button", name="Undo action", exact=True).click()
    expect(board).to_have_text(visible_before, use_inner_text=True)
    wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: p["slides"][0]["items"] == before["slides"][0]["items"],
        description="Один Undo восстановил исходные объекты")
    page.get_by_role("button", name="Redo action", exact=True).click()
    expect(board).to_have_text(visible_changed, use_inner_text=True)
    # У штатной стрелки выхода нет accessible name; scope подтверждён в DOM.
    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    page.wait_for_url("**/dashboard/presentations")
    changed = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1
        and p["slides"][0]["items"] != before["slides"][0]["items"]
        and "результаты исследования" in str(p["slides"]),
        description="Штатный выход сохранил адаптированный слайд", timeout_ms=60000)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_contain_text("результаты исследования", timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == changed["slides"]


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Сетевая ошибка смены макета и повтор после восстановления")
def test_layout_network_failure_restores_source_and_allows_retry(
    layout_document, api_client, auth_token,
):
    """AC3/4/6: отказ не уничтожает слайд; повтор доступен после восстановления."""
    page, pid, before, board = layout_document
    visible_before = board.inner_text()
    choose_layout(page, 3)
    page.context.set_offline(True)
    try:
        page.get_by_role("button", name="Ок", exact=True).click()
        expect(page.get_by_text("Нет подключения к интернету!", exact=True)
               ).to_be_visible(timeout=60000)
        expect(board).to_have_text(visible_before, use_inner_text=True, timeout=30000)
    finally:
        page.context.set_offline(False)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == before["slides"]
    # Восстановление сети само закрывает офлайн-уведомление.
    expect(page.get_by_text("Нет подключения к интернету!", exact=True)).to_be_hidden()
    page.reload()
    expect(board).to_have_text(visible_before, use_inner_text=True, timeout=60000)
    choose_layout(page, 3)
    page.get_by_role("button", name="Ок", exact=True).click()
    expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
           ).to_be_visible(timeout=30000)
    expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
           ).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("результаты исследования")
    visible_changed = board.inner_text()
    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    page.wait_for_url("**/dashboard/presentations")
    changed = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1
        and p["slides"][0]["items"] != before["slides"][0]["items"]
        and "результаты исследования" in str(p["slides"]),
        description="Повтор смены макета после восстановления сети", timeout_ms=60000)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible_changed, use_inner_text=True, timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == changed["slides"]
