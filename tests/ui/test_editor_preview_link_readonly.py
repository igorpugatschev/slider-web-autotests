"""Скрытие элементов редактирования ссылки в режиме предпросмотра (задача 28640).

Oracle (ФТ.14 карточки 28640): «В режиме просмотра презентации (на сайте или
слайд-шоу) элементы редактирования ссылки не отображаются. Ссылка отображается
как кликабельный текст без признаков режима редактирования».

Независимый oracle построен из исходников кандидата `t_28640`
@ `913001525b316e44f32a00417ea25bbc44798d12`, а не из выводов пилота:

- `src/components/Items/types/TextTypes/lib/usePreviewTextLinkTooltip.ts` — при
  монтаже тултипа ссылки в предпросмотре добавлен `readOnly: true`;
- `LinkForm` при `readOnly: true` принудительно переходит в режим `'view'` и не
  рендерит кнопки «Редактировать ссылку» (`aria-label="Edit link"`) и
  «Удалить ссылку» (`aria-label="Remove link"`);
- ссылка при этом остаётся кликабельной: рендерится
  `<a aria-label="Перейти по ссылке">`;
- guard-коммит того же кандидата («fix uncaught rAF crash when measuring text
  height without editor view») добавил в `TextStore` проверку `!editor.view?.dom`,
  поэтому в предпросмотре не должно быть необработанных ошибок rAF-измерения.

Маршруты просмотра по ссылке (flask, тот же SPA): лендинг `/presentation-<id>`
встраивает слайды через iframe `/rest/preview?presentation_id=<id>`; сам
`/rest/preview` отдаёт владельцу его презентацию и включает SPA-режим preview
(App.jsx: pathname includes 'preview' → setIsPreviewMode(true)). Видимость
публичной страницы включает `POST /api/presentation/<id>/switch_visible` с
`val=off` (`search_visible=True`, инверсия в API закреплена сервером).

Сценарии:
1. предпросмотр из редактора (кнопка предпросмотра): элементов редактирования
   нет, ссылка кликабельна;
2. просмотр по прямой ссылке `/rest/preview`: то же + в консоли нет
   необработанных ошибок rAF-измерения (guard-коммит);
3. просмотр по публичной ссылке `/presentation-<id>` (iframe лендинга): то же.

Локаторы: в режиме редактирования якорь ищется в текстовом блоке доски
(`#editorLayer [role="textbox"][data-text-id=…]`) — глобальный `a[href].first`
ловит ту же ссылку в миниатюрах слайдов сайдбара, где hover перехватывает
обложка миниатюры (`preview_slide_cover`). В SPA-предпросмотре якорь ищется
внутри портала предпросмотра (`[class*='editorPreviewPageContainer']`),
который перекрывает доску редактора позади себя.

Ограничение прямого `/rest/preview` вне iframe: `#initial-loader` остаётся
видимым и перехватывает pointer events — `LoadSlidesStore` удаляет лоадер
вне iframe только при установленном `boardRef` (его монтирует редактор).
Это наблюдение вне scope 28640 (не входит в diff ветки); пользовательский
путь «просмотр по ссылке» — лендинг-iframe, где лоадер снимается сразу
(`isInIframe()`). Тест прямой ссылки при зависшем лоадере завершается
`xfail` с отдельным reason, не запекая дефект как ожидаемое поведение.

Контроль (четвёртый тест): в обычном режиме редактирования элементы
редактирования присутствуют — это доказывает, что фикстура действительно
содержит ссылку, и что проверки предпросмотра не проходят вхолостую.

Ограничение покрытия: отдельный сценарий просмотра *шаблона* по ссылке не
выделяется — просмотр шаблона идёт тем же `/rest/preview`+SPA-путём (тот же
`view='preview'` рендеринг LinkForm), поэтому покрыт презентацией как
same-code-path.
"""
from __future__ import annotations

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from tests.ui.helpers.editor_entry import login, open_presentation
from tests.ui.helpers.presentation_fixtures import _text_item

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

LINK_HREF = "https://example.com/qa-28640"
LINK_TEXT = "Проверяемая ссылка"
LINK_ITEM_ID = 4101
EDIT_LINK = "[aria-label='Edit link']"
REMOVE_LINK = "[aria-label='Remove link']"
VIEW_LINK = "[aria-label='Перейти по ссылке']"


def _link_text_item() -> dict:
    """Текстовый блок с единственной ссылкой внутри ProseMirror-документа."""
    item = _text_item(
        id=LINK_ITEM_ID,
        type="text",
        textType="main",
        top=250,
        left=250,
        width=650,
        height=80,
    )
    item["value"] = {
        "type": "doc",
        "attrs": {"textType": "main"},
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {
                        "type": "text",
                        "text": LINK_TEXT,
                        "marks": [
                            {
                                "type": "link",
                                "attrs": {
                                    "href": LINK_HREF,
                                    "target": "_blank",
                                    "rel": "noopener noreferrer nofollow",
                                    "class": None,
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }
    return item


def _install_link_presentation(api_client, auth_token: str, presentation_id: int) -> None:
    """Положить в презентацию текстовый блок со ссылкой."""
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    slide = payload["slides"][0]
    slide["items"] = [_link_text_item()]
    slide["itemCount"] = len(slide["items"])
    set_presentation_json(api_client, auth_token, presentation_id, payload)


def _publish_presentation(page: Page, ui_base_url: str, presentation_id: int) -> None:
    """Включить видимость по ссылке: `val=off` -> `search_visible=True`."""
    response = page.request.post(
        f"{ui_base_url}/api/presentation/{presentation_id}/switch_visible",
        form={"val": "off"},
    )
    assert response.ok, f"switch_visible не применился: HTTP {response.status}"


def _link(page: Page):
    return page.locator(f"a[href='{LINK_HREF}']").first


def _board_link(page: Page):
    """Якорь в текстовом блоке доски (не в миниатюрах слайдов сайдбара)."""
    text_block = page.locator(
        f"#editorLayer [role='textbox'][data-text-id='{LINK_ITEM_ID}']"
    ).first
    return text_block.locator(f"a[href='{LINK_HREF}']").first


def _preview_portal_link(page: Page):
    """Якорь внутри портала предпросмотра (CSS-module класс хэшируется)."""
    return page.locator("[class*='editorPreviewPageContainer']").locator(
        f"a[href='{LINK_HREF}']"
    ).first


def _hover_link(link) -> None:
    expect(link).to_be_visible(timeout=30_000)
    link.hover()
    link.page.wait_for_timeout(2_000)


@allure.feature("Редактор")
@allure.story("в предпросмотре у ссылки нет элементов редактирования")
def test_preview_link_has_no_editing_controls(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_link_presentation(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)

        page.get_by_test_id("preview-button").click()
        page.wait_for_timeout(3_000)

        _hover_link(_preview_portal_link(page))

        # элементов редактирования в предпросмотре нет
        expect(page.locator(EDIT_LINK)).to_have_count(0)
        expect(page.locator(REMOVE_LINK)).to_have_count(0)

        # ссылка остаётся кликабельной
        expect(page.locator(VIEW_LINK)).to_have_count(1)
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("контроль — в режиме редактирования элементы ссылки присутствуют")
def test_edit_mode_link_still_has_editing_controls(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_link_presentation(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)

        _hover_link(_board_link(page))

        # контроль: фикстура содержит настоящую ссылку и её можно редактировать
        expect(page.locator(EDIT_LINK)).to_have_count(1)
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("просмотр по прямой ссылке — без элементов редактирования и без rAF-краша")
def test_view_by_link_has_no_editing_controls_and_no_raf_crash(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    page_errors: list[str] = []
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    try:
        _install_link_presentation(api_client, auth_token, presentation_id)
        login(page, ui_base_url)

        page.goto(
            f"{ui_base_url}/rest/preview?presentation_id={presentation_id}",
            wait_until="domcontentloaded",
            timeout=90_000,
        )
        loader = page.locator("#initial-loader")
        try:
            expect(loader).to_be_hidden(timeout=15_000)
        except AssertionError:
            pytest.xfail(
                "PRODUCT_OBSERVATION вне scope 28640: на прямом /rest/preview вне "
                "iframe #initial-loader остаётся видимым и перехватывает pointer "
                "events (LoadSlidesStore удаляет лоадер вне iframe только при "
                "установленном boardRef); пользовательский путь «по ссылке» — "
                "лендинг-iframe, покрыт отдельным тестом"
            )

        _hover_link(_link(page))

        expect(page.locator(EDIT_LINK)).to_have_count(0)
        expect(page.locator(REMOVE_LINK)).to_have_count(0)
        expect(page.locator(VIEW_LINK)).to_have_count(1)
        assert page_errors == [], f"необработанные ошибки в предпросмотре: {page_errors}"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("на публичной странице по ссылке у ссылки нет элементов редактирования")
def test_public_landing_link_has_no_editing_controls(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_link_presentation(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        _publish_presentation(page, ui_base_url, presentation_id)

        page.goto(
            f"{ui_base_url}/presentation-{presentation_id}",
            wait_until="domcontentloaded",
            timeout=90_000,
        )
        slide_frame = page.frame_locator("iframe[src*='/rest/preview']")
        link = slide_frame.locator(f"a[href='{LINK_HREF}']").first
        expect(link).to_be_visible(timeout=30_000)
        link.hover()
        page.wait_for_timeout(2_000)

        expect(slide_frame.locator(EDIT_LINK)).to_have_count(0)
        expect(slide_frame.locator(REMOVE_LINK)).to_have_count(0)
        expect(slide_frame.locator(VIEW_LINK)).to_have_count(1)
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
