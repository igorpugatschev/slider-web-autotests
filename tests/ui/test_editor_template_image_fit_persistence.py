"""Сохранение параметра вставки изображения после выхода из шаблона (задача 28886).

Oracle (критерий приёмки карточки 28886): «Открытие шаблона → изменения параметра
вставки изображения → выход из шаблона → изменённые параметры вставки сохранились».

Независимый oracle построен из исходников кандидата `t_28886`
@ `f1d324c4e4b90f9b61ed5b5cc6e71db2feb936e0`, а не из выводов пилота:

- `src/store/ItemStore.ts`, метод `updateFitType(id, fitType)`: в базовой версии
  менял `item.fitType` и вызывал `adjustCropSelection`, но НЕ регистрировал
  изменение в реестре действий;
- в кандидате добавлено `this.addToActionRegister({ ...toJS(this.items) }, 'setItems', 'cropImage')`
  — тот же паттерн, что у других мутаций картинок (`setImageCoords` → 'cropImage',
  `cropImageFull` → 'cropImageFull');
- без регистрации действия изменение не попадает в коммит выхода из шаблона и
  теряется.

Регресс-маркер: `git show <base>:src/store/ItemStore.ts` — в `updateFitType` нет
вызова `addToActionRegister`.

Фикстура реалистична: слайд с картинкой берётся из настоящего шаблона стенда
(верхний уровень, `options` содержит `media`) — у синтетических item без
`options.media` секция «Вставка изображения» не рендерится, что доказано пробами
`.reports/explore-28886/` (вне репозитория).

Сценарий:
1. создать собственный шаблон с реальной картинкой шаблона;
2. открыть шаблон, выбрать картинку, раскрыть расширенное меню («...»);
3. контроль: активна «Обычная вставка» (cover);
4. переключить на «Вмещение» (contain);
5. выйти из шаблона;
6. прочитать сохранённый JSON: `fitType == 'contain'`.

Второй тест: повторный вход в шаблон показывает «Вмещение» активной —
сохранённое значение видно в UI, а не только в API.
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
from tests.ui.helpers.editor_entry import login

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

REAL_TEMPLATE_ID = 1767
FIT_GROUP = "[role=group][aria-label='Режим вставки изображения']"
CONTAIN_BUTTON = f"{FIT_GROUP} button[aria-label='Вмещение']"
COVER_BUTTON = f"{FIT_GROUP} button[aria-label='Обычная вставка']"
BACK_BUTTON = '[class^="header-"] button:has(>svg[viewBox="0 0 7 14"])'


def _borrow_real_template_slide(api_client, auth_token: str) -> tuple[dict | None, dict | None]:
    """Слайд настоящего шаблона стенда с картинкой верхнего уровня.

    Секция «Вставка изображения» рендерится только для item с `options.media`,
    поэтому синтетическая картинка не подходит (доказано пробами).
    """
    template = get_presentation_json(api_client, auth_token, REAL_TEMPLATE_ID)
    for slide in template.get("slides", []):
        for item in slide.get("items", []):
            if item.get("type") == "image" and item.get("parentId") is None and "media" in (item.get("options") or []):
                return slide, item
    return None, None


@pytest.fixture
def disposable_template(api_client, auth_token):
    """Собственный шаблон с настоящей картинкой шаблона стенда и cleanup."""
    slide, image = _borrow_real_template_slide(api_client, auth_token)
    if slide is None or image is None:
        pytest.skip(f"на стенде нет шаблона {REAL_TEMPLATE_ID} с картинкой верхнего уровня (env-dependency)")
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        payload["isTemplate"] = True
        payload["slides"] = [slide]
        payload["slideMaxId"] = max(payload.get("slideMaxId") or 0, slide.get("id") or 0)
        payload["maxId"] = max(payload.get("maxId") or 0, image.get("id") or 0)
        set_presentation_json(api_client, auth_token, presentation_id, payload)
        yield presentation_id, int(image["id"])
    finally:
        delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="28886-image-fit-fixture",
            raise_on_failure=False,
        )


def _js_click(locator) -> None:
    """Клик через JS: поповеры редактора перехватывают pointer events."""
    locator.evaluate("el => el.click()")


def _try_click(locator, timeout_ms: int = 8_000) -> None:
    try:
        locator.click(timeout=timeout_ms)
    except Exception:
        _js_click(locator)


def _open_template(page: Page, ui_base_url: str, template_id: int) -> None:
    page.goto(
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
        wait_until="commit",
        timeout=120_000,
    )
    expect(page.locator("#editorLayer")).to_be_visible(timeout=180_000)


def _select_image(page: Page, image_id: int) -> None:
    image = page.locator(f'#editorLayer #item_parent[data-id="{image_id}"]')
    expect(image.first).to_be_visible(timeout=90_000)
    page.keyboard.press("Escape")
    page.mouse.move(5, 5)
    page.wait_for_timeout(1_000)
    _try_click(image.first, timeout_ms=10_000)
    page.wait_for_timeout(2_500)


def _open_side_menu(page: Page) -> None:
    """Раскрыть расширенное меню кнопкой «...» (последний элемент toolbar)."""
    more = page.locator("[role=toolbar] > div:last-child")
    expect(more.first).to_be_visible(timeout=20_000)
    _try_click(more.first, timeout_ms=10_000)
    page.wait_for_timeout(3_000)
    expect(page.locator(FIT_GROUP)).to_have_count(1, timeout=20_000)


def _set_contain(page: Page) -> None:
    contain = page.locator(CONTAIN_BUTTON).first
    expect(contain).to_be_visible(timeout=20_000)
    _try_click(contain)
    expect(page.locator(CONTAIN_BUTTON)).to_have_attribute("aria-pressed", "true", timeout=20_000)


def _leave_template(page: Page) -> None:
    back = page.locator(BACK_BUTTON)
    expect(back.first).to_be_visible(timeout=20_000)
    _try_click(back.first)
    page.wait_for_url("**/dashboard/templates**", timeout=60_000)
    page.wait_for_timeout(3_000)


def _saved_fit_type(api_client, auth_token: str, template_id: int, image_id: int):
    payload = get_presentation_json(api_client, auth_token, template_id)
    for slide in payload["slides"]:
        for item in slide.get("items", []):
            if int(item.get("id", -1)) == image_id:
                return item.get("fitType")
    return None


@allure.feature("Редактор")
@allure.story("параметр вставки изображения сохраняется после выхода из шаблона")
def test_image_fit_option_persists_after_leaving_template(
    browser, ui_base_url, api_client, auth_token, disposable_template
):
    template_id, image_id = disposable_template
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        login(page, ui_base_url)
        _open_template(page, ui_base_url, template_id)
        _select_image(page, image_id)
        _open_side_menu(page)

        # контроль: исходно активна «Обычная вставка»
        expect(page.locator(COVER_BUTTON)).to_have_attribute("aria-pressed", "true")
        expect(page.locator(CONTAIN_BUTTON)).to_have_attribute("aria-pressed", "false")

        _set_contain(page)
        _leave_template(page)

        assert _saved_fit_type(api_client, auth_token, template_id, image_id) == "contain", (
            "после выхода из шаблона параметр вставки изображения должен быть contain"
        )
    finally:
        context.close()


@allure.feature("Редактор")
@allure.story("контроль — повторный вход показывает сохранённый режим вставки")
def test_image_fit_option_is_visible_after_reentering_template(
    browser, ui_base_url, api_client, auth_token, disposable_template
):
    template_id, image_id = disposable_template
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        login(page, ui_base_url)
        _open_template(page, ui_base_url, template_id)
        _select_image(page, image_id)
        _open_side_menu(page)

        _set_contain(page)
        _leave_template(page)
        assert _saved_fit_type(api_client, auth_token, template_id, image_id) == "contain"

        # повторный вход: UI показывает сохранённое значение
        _open_template(page, ui_base_url, template_id)
        _select_image(page, image_id)
        _open_side_menu(page)
        expect(page.locator(CONTAIN_BUTTON)).to_have_attribute("aria-pressed", "true", timeout=30_000)
        expect(page.locator(COVER_BUTTON)).to_have_attribute("aria-pressed", "false")

        page.locator(COVER_BUTTON).click()
        expect(page.locator(COVER_BUTTON)).to_have_attribute("aria-pressed", "true")
        _leave_template(page)
        assert _saved_fit_type(api_client, auth_token, template_id, image_id) == "cover"
        _open_template(page, ui_base_url, template_id)
        _select_image(page, image_id)
        _open_side_menu(page)
        expect(page.locator(COVER_BUTTON)).to_have_attribute("aria-pressed", "true")
        expect(page.locator(CONTAIN_BUTTON)).to_have_attribute("aria-pressed", "false")
    finally:
        context.close()
