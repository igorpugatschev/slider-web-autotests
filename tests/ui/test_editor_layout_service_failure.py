"""Отказ внешней генерации не уничтожает собственный слайд."""
import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document
from tests.ui.helpers.layout_content import layout_content


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Восстановление исходного слайда после отказа сервиса")
def test_layout_generation_service_failure_keeps_original_slide(
    layout_document, api_client, auth_token,
):
    """AC3/4: после отказа и восстановления зависимости смена снова успешна."""
    page, pid, before, board = layout_document
    visible = board.inner_text()
    # Подмена задаёт отказ зависимости, а не ожидаемый результат продукта.
    pattern = "**/ai/v1/llm"
    handler = lambda route: route.fulfill(
        status=503, content_type="text/plain", body="QA: service unavailable")
    page.route(pattern, handler)
    try:
        choose_layout(page, 3)
        with page.expect_response(lambda r: "/ai/v1/llm" in r.url and r.status == 503):
            page.get_by_role("button", name="Ок", exact=True).click()
        expect(page.get_by_text("Не удалось сменить макет", exact=True)
               ).to_be_visible(timeout=60000)
        expect(board).to_have_text(visible, use_inner_text=True, timeout=30000)
        assert [layout_content(s) for s in get_presentation_json(
            api_client, auth_token, pid)["slides"]] == [layout_content(s) for s in before["slides"]]
    finally:
        page.unroute(pattern, handler)
    page.get_by_role("button", name="Понятно", exact=True).click()
    page.reload()
    expect(board).to_have_text(visible, use_inner_text=True, timeout=60000)
    assert [layout_content(s) for s in get_presentation_json(
        api_client, auth_token, pid)["slides"]] == [layout_content(s) for s in before["slides"]]
    choose_layout(page, 3)
    page.get_by_role("button", name="Ок", exact=True).click()
    stop = page.get_by_role("button", name="Остановить генерацию", exact=True)
    expect(stop).to_be_visible(timeout=30000)
    expect(stop).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("результаты исследования")
    visible_changed = board.inner_text()
    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    page.wait_for_url("**/dashboard/presentations")
    saved = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1 and p["slides"][0]["items"] != before["slides"][0]["items"],
        description="Повтор после отказа сервиса сохранён")
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible_changed, use_inner_text=True, timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == saved["slides"]
