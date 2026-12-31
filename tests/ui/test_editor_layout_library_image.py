"""Смена макета сохраняет добавленное пользователем библиотечное изображение."""
import allure
import json
import math
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document
from tests.ui.helpers.layout_content import layout_content


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Перенос пользовательского изображения в другой макет")
def test_layout_preserves_library_image_and_neighbor_slide(
    layout_document, api_client, auth_token,
):
    page, pid, _, board = layout_document
    page.get_by_role("button", name="Добавить слайд", exact=True).click()
    page.locator("#guide-templates").get_by_test_id("template-item-1").click()
    wait_for_presentation_json(
        page, api_client, auth_token, pid, lambda p: len(p["slides"]) == 2,
        description="Отдельный соседний слайд создан через интерфейс")
    page.locator("#list [data-order]").nth(0).click()
    page.get_by_text("Медиа", exact=True).click()
    page.get_by_text("Библиотека", exact=True).click()
    # Это выбор данных из пользовательского каталога, не позиционный локатор действия.
    image = page.locator(
        '[class*="file_item-"] > img:is([src$=".jpeg"], [src$=".jpg"], [src$=".png"]):visible'
    ).first
    expect(image).to_be_visible(timeout=30000)
    media = image.get_attribute("src")
    image.click()
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    inserted = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: any(i.get("media") == media for i in p["slides"][0]["items"]),
        description="Библиотечное изображение добавлено пользователем")
    # Одно переключение не запускает сохранение. Добавление изображения
    # сохраняет уже выбранный исходный слайд и актуальное состояние соседа.
    source_image = next(i for i in inserted["slides"][0]["items"] if i.get("media") == media)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
    page.locator("#list [data-order]").nth(0).click()
    board_area = board.evaluate("(b) => b.offsetWidth * b.offsetHeight")
    image_item = board.locator(f'[id="item_parent"][data-id="{source_image["id"]}"]')
    bounds = image_item.bounding_box()
    board_bounds = board.bounding_box()
    assert bounds and board_bounds
    area_ratio = bounds["width"] * bounds["height"] / (
        board_bounds["width"] * board_bounds["height"])
    # Принятый контракт исключает иконки меньше 2%. Подготовка остаётся
    # пользовательской: увеличиваем изображение штатной ручкой, не моделью.
    if area_ratio <= 0.02:
        image_item.click()
        handle = page.locator('[class*="resize_bottom_right-"]:visible')
        expect(handle).to_have_count(1)
        corner = handle.bounding_box()
        assert corner
        scale = math.sqrt(0.08 / area_ratio)
        x, y = corner["x"] + corner["width"] / 2, corner["y"] + corner["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(
                x + bounds["width"] * (scale - 1),
                y + bounds["height"] * (scale - 1), steps=12)
        finally:
            page.mouse.up()
        page.keyboard.press("Escape")
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    inserted = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: any(
            i.get("media") == media and i.get("isImagePlaceholder") is True
            and not i.get("isTemp") and i["width"] * i["height"] / board_area > 0.02
            for i in p["slides"][0]["items"]),
        description="Заполненное изображение больше 2% слайда подготовлено через UI")
    neighbor = inserted["slides"][1]
    allure.attach(json.dumps(inserted["slides"], ensure_ascii=False),
                  "Слайды с пользовательским изображением до смены макета",
                  allure.attachment_type.JSON)
    allure.attach(media or "", "Выбранное пользовательское изображение",
                  allure.attachment_type.TEXT)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
    page.locator("#list [data-order]").nth(0).click()
    original_ids = board.locator('[id="item_parent"]').evaluate_all(
        "(items) => items.map(item => item.dataset.id)")
    choose_layout(page, 8)
    # Разные пользовательские изображения могут требовать адаптации.
    # Ждём решения UI, а не мгновенного отсутствия ещё не открытого диалога.
    page.wait_for_function("""before => {
        const board = document.querySelector('#editorLayer #board[data-cur-board="current"]');
        const ids = Array.from(board.querySelectorAll('[id="item_parent"]'), i => i.dataset.id);
        const confirmation = Array.from(document.querySelectorAll('button')).some(
            button => button.textContent.trim() === 'Ок' && button.getClientRects().length);
        return confirmation || JSON.stringify(ids) !== JSON.stringify(before);
    }""", arg=original_ids, timeout=30000)
    confirmation = page.get_by_role("button", name="Ок", exact=True)
    if confirmation.is_visible():
        confirmation.click()
        expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
               ).to_be_visible(timeout=30000)
        expect(page.get_by_role("button", name="Остановить генерацию", exact=True)
               ).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("результаты исследования", timeout=60000)
    expect(page.get_by_text("Не удалось сменить макет", exact=True)).to_be_hidden()
    allure.attach(page.screenshot(), "Результат смены макета до сохранения",
                  allure.attachment_type.PNG)
    with page.expect_response(
        lambda response: "/api/rest_presentation" in response.url
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set"
        and int(response.request.post_data_json.get("id_pres") or 0) == pid,
        timeout=60000,
    ) as saved_response:
        page.locator(
            '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
        ).click()
    assert saved_response.value.json().get("success") is True
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    changed = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 2
        and p["slides"][0]["items"] != inserted["slides"][0]["items"]
        and any(i.get("media") == media for i in p["slides"][0]["items"]),
        description="Пользовательское изображение перенесено в новый макет")
    assert layout_content(changed["slides"][1]) == layout_content(neighbor)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
    page.locator("#list [data-order]").nth(0).click()
    # После открытия FileStore может отдать blob: вместо исходного media URL.
    # Идентичность проверяется read-back, видимость — по тому же объекту.
    transferred = next(i for i in changed["slides"][0]["items"] if i.get("media") == media)
    rendered = board.locator(f'[id="item_parent"][data-id="{transferred["id"]}"] img')
    expect(rendered).to_be_visible(timeout=30000)
    expect(rendered).to_have_js_property("complete", True)
    assert rendered.evaluate("(image) => image.naturalWidth > 0"), "Изображение не декодировано"
    allure.attach(rendered.get_attribute("src") or "", "Источник отображаемого изображения",
                  allure.attachment_type.TEXT)
    reopened = get_presentation_json(api_client, auth_token, pid)["slides"]
    allure.attach(json.dumps(changed["slides"], ensure_ascii=False),
                  "Слайды до открытия", allure.attachment_type.JSON)
    allure.attach(json.dumps(reopened, ensure_ascii=False),
                  "Слайды после открытия", allure.attachment_type.JSON)
    assert reopened == changed["slides"]
