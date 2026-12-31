"""Добавление макета в режиме редактирования шаблона (задача 28888).

Oracle из карточки Bitrix 28888:
(1) создать новый шаблон и в нём 2/3 слайда с текстом;
(2) выйти из режима создания шаблона;
(3) войти в режим редактирования созданного шаблона и добавить макеты слайдов.
Ожидаемо: макет добавился, остальные слайды корректно отрисовываются; текстовые
блоки на исходном слайде и на слайде с добавленным макетом отображаются.
Фактический дефект до фикса: текстовые блоки переставали отображаться.

Корень дефекта (фикс 5130e09bb, кандидат stage e7dc4309f):
при гидратации шаблона клонировались живые tiptap-редакторы, DOM оставался
общим, и принудительный ensureTextEditor({force: true}) уничтожал редактор
исходного слайда (src/store/TemplateStore.ts, src/store/ItemStore.ts,
src/store/ItemStore/TextStore.ts, TextParent.tsx).

Фикстура создаётся в тесте: disposable-презентация с 3 слайдами по 2 текстовых
блока сохраняется как шаблон (api.isTemplate=true + templateList), что повторяет
пользовательский сценарий «создать шаблон и выйти из режима создания».
Внешний olddev-шаблон не нужен: чужие шаблоны этот роут дублировать не даёт.
"""

from __future__ import annotations

import json
import time
from copy import deepcopy

import allure
import pytest
from playwright.sync_api import Browser, Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import (
    _format_painter_presentation_json,
    _text_item,
)
from tests.ui.helpers.editor_entry import login

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

TEMPLATE_TITLE = "QA template layout 28888"
TEMPLATE_SLIDES = 3

EDITOR_LAYER = "#editorLayer"
ITEM_SELECTOR = '#editorLayer #item_parent[data-inboard="1"]'
TEXT_BLOCK_SELECTOR = '#editorLayer #item_parent[data-inboard="1"] [data-text-id]'
SLIDE_LIST = "#list"
TEMPLATES_BUTTON = '[data-testid="show-templates-btn"]'
TEMPLATES_PANEL = "#guide-templates"
TEMPLATES_PREVIEW = "#guide-templates [class*='columns'] > *"


def _template_payload() -> dict:
    """JSON шаблона: 3 слайда по 2 текстовых блока + макеты для templateList."""
    payload = _format_painter_presentation_json()
    api = payload.get("api", payload)
    api["title"] = TEMPLATE_TITLE
    base_slide = api["slides"][0]

    slides: list[dict] = []
    next_item_id = 2000
    for order in range(1, TEMPLATE_SLIDES + 1):
        slide = deepcopy(base_slide)
        slide["id"] = order
        slide["order"] = order
        items = []
        for index in range(2):
            items.append(
                _text_item(
                    id=next_item_id,
                    slideId=order,
                    value=f"Слайд {order} текст {index + 1}",
                    top=200 + index * 220,
                    left=200,
                    width=900,
                    height=140,
                )
            )
            next_item_id += 1
        slide["items"] = items
        slide["itemCount"] = len(items)
        slide["maxLayer"] = len(items)
        slide["isSelected"] = order == 1
        slide["isActive"] = order == 1
        slides.append(slide)

    api["slides"] = slides
    api["maxId"] = next_item_id
    api["slideMaxId"] = TEMPLATE_SLIDES
    api["isTemplate"] = True
    api["templateList"] = json.dumps(
        [
            {"id": 0, "items": []},
            *[
                {
                    "id": slide["id"],
                    "slideId": slide["id"],
                    "items": deepcopy(slide["items"]),
                    "width": slide["width"],
                    "height": slide["height"],
                }
                for slide in slides
            ],
        ],
        ensure_ascii=False,
    )
    return api


@pytest.fixture
def template_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token, title=TEMPLATE_TITLE)
    set_presentation_json(api_client, auth_token, presentation_id, _template_payload())
    saved = get_presentation_json(api_client, auth_token, presentation_id)
    assert saved.get("isTemplate") is True, (
        "Фикстура не сохранилась как шаблон: isTemplate != true"
    )
    assert len(saved.get("slides") or []) == TEMPLATE_SLIDES, (
        f"В шаблоне-фикстуре ожидалось {TEMPLATE_SLIDES} слайда, "
        f"сохранено {len(saved.get('slides') or [])}"
    )
    try:
        yield presentation_id
    finally:
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


def _open_template_editor(page: Page, ui_base_url: str, presentation_id: int) -> None:
    page.goto(
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={presentation_id}",
        wait_until="domcontentloaded",
        timeout=90_000,
    )
    expect(page.locator(EDITOR_LAYER)).to_be_visible(timeout=90_000)
    # Гидратация шаблона и монтирование tiptap-редакторов.
    page.wait_for_timeout(8_000)


def _slide_ids(page: Page) -> list[str]:
    # Строка списка слайдов: у неё есть и data-id, и data-order; вложенные
    # элементы слайда имеют только data-id.
    rows = page.locator(f"{SLIDE_LIST} [data-id][data-order]")
    ids: list[str] = []
    for index in range(rows.count()):
        value = rows.nth(index).get_attribute("data-id")
        if value and value != "scroll-slides":
            ids.append(value)
    return ids


def _slide_orders(page: Page) -> list[str]:
    """Порядковые номера строк слайдов в том же порядке, что и в списке."""
    rows = page.locator(f"{SLIDE_LIST} [data-id][data-order]")
    orders: list[str] = []
    for index in range(rows.count()):
        row = rows.nth(index)
        if row.get_attribute("data-id") == "scroll-slides":
            continue
        order = row.get_attribute("data-order")
        if order is not None:
            orders.append(order)
    return orders


def _texts_by_slide(page: Page, slide_ids: list[str]) -> dict[str, dict[str, str]]:
    """Тексты каждого слайда: id слайда -> {data-text-id: текст}."""
    result: dict[str, dict[str, str]] = {}
    for slide_id in slide_ids:
        _open_slide(page, slide_id)
        _wait_for_editor_items(page, 1)
        result[slide_id] = _text_blocks(page)
    return result


def _open_slide(page: Page, slide_id: str) -> None:
    thumb = page.locator(f'{SLIDE_LIST} [data-id="{slide_id}"][data-order]')
    expect(thumb.first).to_be_visible(timeout=30_000)
    thumb.first.locator("[class*='slidePreview']").first.click()
    page.wait_for_timeout(2_500)


def _text_blocks(page: Page) -> dict[str, str]:
    """Видимые текстовые блоки активного слайда: data-text-id элемента -> текст."""
    blocks = page.locator(TEXT_BLOCK_SELECTOR)
    result: dict[str, str] = {}
    for index in range(blocks.count()):
        block = blocks.nth(index)
        item_id = block.get_attribute("data-text-id")
        if not item_id or not block.is_visible():
            continue
        box = block.bounding_box()
        if not box or box["width"] < 2 or box["height"] < 2:
            continue
        result[item_id] = (block.inner_text() or "").strip()
    return result


def _wait_for_editor_items(page: Page, minimum: int, timeout_s: int = 60) -> int:
    deadline = time.monotonic() + timeout_s
    count = 0
    while time.monotonic() < deadline:
        count = page.locator(ITEM_SELECTOR).count()
        if count >= minimum:
            return count
        page.wait_for_timeout(500)
    raise AssertionError(f"Ожидалось не менее {minimum} элементов на слайде, найдено {count}")


def _layout_with_text_index(api_client, auth_token: str, presentation_id: int) -> int:
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    layouts = payload.get("templateList") or []
    if isinstance(layouts, str):
        layouts = json.loads(layouts)
    for index, layout in enumerate(layouts):
        if any(item.get("type") == "text" for item in layout.get("items") or []):
            return index
    raise AssertionError("В шаблоне-фикстуре нет макета с текстовыми блоками")


def _add_layout(page: Page, layout_index: int) -> None:
    button = page.locator(TEMPLATES_BUTTON)
    expect(button.first).to_be_visible(timeout=30_000)
    button.first.click()
    expect(page.locator(TEMPLATES_PANEL)).to_be_visible(timeout=30_000)
    page.wait_for_timeout(2_000)

    previews = page.locator(TEMPLATES_PREVIEW)
    assert previews.count() > layout_index, (
        f"В панели «Шаблоны» нет макета с индексом {layout_index}: найдено {previews.count()}"
    )
    previews.nth(layout_index).click()
    page.wait_for_timeout(4_000)
    expect(page.locator(TEMPLATES_PANEL)).to_be_hidden(timeout=30_000)
    page.wait_for_timeout(2_000)


def _delete_slide(page: Page, slide_id: str) -> None:
    """Удалить слайд через контекстное меню строки слайдов.

    Пункт «Удалить слайд» живёт в контекстном меню превью
    (src/components/Editor/Preview/Preview.tsx, showContextMenu).
    """
    thumb = page.locator(f'{SLIDE_LIST} [data-id="{slide_id}"][data-order]')
    expect(thumb.first).to_be_visible(timeout=30_000)
    thumb.first.locator("[class*='slidePreview']").first.click(button="right")
    item = page.get_by_text("Удалить слайд", exact=True)
    expect(item.first).to_be_visible(timeout=15_000)
    item.first.click()
    page.wait_for_timeout(1_500)
    confirm = page.get_by_role("button", name="Удалить", exact=True)
    if confirm.count() and confirm.first.is_visible():
        confirm.first.click()
    page.wait_for_timeout(2_500)


def _wait_for_slide_count(page: Page, expected: int, timeout_s: int = 60) -> list[str]:
    deadline = time.monotonic() + timeout_s
    ids = _slide_ids(page)
    while time.monotonic() < deadline:
        ids = _slide_ids(page)
        if len(ids) == expected:
            return ids
        page.wait_for_timeout(500)
    raise AssertionError(f"Ожидалось {expected} слайдов в списке, найдено {len(ids)}: {ids}")


def _wait_for_saved_slides(
    api_client, auth_token: str, presentation_id: int, expected: int, timeout_s: int = 90
) -> list[dict]:
    """Дождаться, пока сохранённый шаблон отразит число слайдов (автосохранение)."""
    deadline = time.monotonic() + timeout_s
    slides: list[dict] = []
    while time.monotonic() < deadline:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        slides = payload.get("slides") or []
        if len(slides) == expected:
            return slides
        time.sleep(2)
    raise AssertionError(
        f"Сохранённый шаблон не отразил ожидаемое число слайдов за {timeout_s}s: "
        f"{len(slides)} вместо {expected}"
    )


@allure.feature("Редактор: шаблоны")
@allure.story("добавление макета не скрывает текст исходного слайда")
def test_template_layout_add_keeps_original_slide_text(
    browser: Browser, api_client, auth_token, ui_base_url, template_presentation
) -> None:
    layout_index = _layout_with_text_index(api_client, auth_token, template_presentation)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        _open_template_editor(page, ui_base_url, template_presentation)

        slides_before = _slide_ids(page)
        assert len(slides_before) == TEMPLATE_SLIDES, (
            f"В редакторе шаблона ожидалось {TEMPLATE_SLIDES} слайда, "
            f"найдено {len(slides_before)}"
        )
        first_slide = slides_before[0]
        _open_slide(page, first_slide)
        _wait_for_editor_items(page, 2)

        baseline = _text_blocks(page)
        assert len(baseline) == 2, f"На исходном слайде ожидалось 2 текстовых блока, найдено {baseline}"
        assert all("Слайд 1 текст" in text for text in baseline.values()), (
            f"Тексты исходного слайда не отрисовались: {baseline}"
        )

        _add_layout(page, layout_index)

        slides_after = _slide_ids(page)
        assert len(slides_after) == len(slides_before) + 1, (
            f"После добавления макета ожидался новый слайд: было {len(slides_before)}, "
            f"стало {len(slides_after)}"
        )

        added_slide = next((slide for slide in slides_after if slide not in slides_before), None)
        assert added_slide, "Не удалось определить добавленный слайд"
        _open_slide(page, added_slide)
        _wait_for_editor_items(page, 2)
        added_blocks = _text_blocks(page)
        assert len(added_blocks) == 2, (
            f"На слайде с добавленным макетом ожидалось 2 текстовых блока, найдено {added_blocks}"
        )
        assert any("Слайд 1 текст" in text for text in added_blocks.values()), (
            f"Текст макета не отрисовался на добавленном слайде: {added_blocks}"
        )

        _open_slide(page, first_slide)
        after_blocks = _text_blocks(page)
        assert after_blocks == baseline, (
            "Текст исходного слайда пропал или изменился после добавления макета: "
            f"было {baseline}, стало {after_blocks}"
        )

        payload = get_presentation_json(api_client, auth_token, template_presentation)
        slides_json = payload.get("slides") or []
        text_items = [
            item
            for item in (slides_json[0].get("items") or [])
            if item.get("type") == "text"
        ] if slides_json else []
        assert len(text_items) == 2, (
            "В сохранённом JSON исходного слайда изменился состав текстовых элементов: "
            f"{[item.get('id') for item in text_items]}"
        )
    finally:
        context.close()


@allure.feature("Редактор: шаблоны")
@allure.story("повторное добавление макетов не скрывает текст слайдов")
def test_template_layout_add_twice_keeps_slide_texts(
    browser: Browser, api_client, auth_token, ui_base_url, template_presentation
) -> None:
    layout_index = _layout_with_text_index(api_client, auth_token, template_presentation)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        _open_template_editor(page, ui_base_url, template_presentation)

        slides_before = _slide_ids(page)
        first_slide = slides_before[0]
        _open_slide(page, first_slide)
        _wait_for_editor_items(page, 2)
        baseline = _text_blocks(page)
        assert len(baseline) == 2, (
            f"Исходный слайд шаблона без видимого текста до проверки: {baseline}"
        )

        _add_layout(page, layout_index)
        _add_layout(page, layout_index)

        slides_after = _slide_ids(page)
        assert len(slides_after) == len(slides_before) + 2, (
            f"Ожидалось два добавленных слайда: было {len(slides_before)}, "
            f"стало {len(slides_after)}"
        )

        _open_slide(page, first_slide)
        after_blocks = _text_blocks(page)
        assert after_blocks == baseline, (
            "После двукратного добавления макетов текст исходного слайда пропал или изменился: "
            f"было {baseline}, стало {after_blocks}"
        )
    finally:
        context.close()


@allure.feature("Редактор: шаблоны")
@allure.story("удаление добавленного макета сохраняет тексты и нумерацию слайдов")
def test_template_layout_delete_keeps_remaining_slide_texts(
    browser: Browser, api_client, auth_token, ui_base_url, template_presentation
) -> None:
    """Сценарий 2: удалить добавленный слайд и проверить тексты и нумерацию остальных."""
    layout_index = _layout_with_text_index(api_client, auth_token, template_presentation)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        _open_template_editor(page, ui_base_url, template_presentation)

        slides_before = _slide_ids(page)
        assert len(slides_before) == TEMPLATE_SLIDES, (
            f"В редакторе шаблона ожидалось {TEMPLATE_SLIDES} слайда, найдено {len(slides_before)}"
        )
        baseline = _texts_by_slide(page, slides_before)
        assert all(len(blocks) == 2 for blocks in baseline.values()), (
            f"Не на всех исходных слайдах по 2 текстовых блока: {baseline}"
        )

        _add_layout(page, layout_index)
        slides_after_add = _wait_for_slide_count(page, len(slides_before) + 1)
        added = [slide for slide in slides_after_add if slide not in slides_before]
        assert len(added) == 1, f"Не удалось определить единственный добавленный слайд: {added}"
        added_slide = added[0]
        _open_slide(page, added_slide)
        _wait_for_editor_items(page, 2)
        added_blocks = _text_blocks(page)
        assert len(added_blocks) == 2, (
            f"На добавленном слайде перед удалением ожидалось 2 текстовых блока, найдено {added_blocks}"
        )

        _delete_slide(page, added_slide)
        remaining = _wait_for_slide_count(page, len(slides_before))
        assert remaining == slides_before, (
            "После удаления добавленного слайда изменился состав или порядок исходных слайдов: "
            f"было {slides_before}, стало {remaining}"
        )
        assert _slide_orders(page) == [str(index) for index in range(1, len(remaining) + 1)], (
            f"Нумерация слайдов после удаления не последовательна: {_slide_orders(page)}"
        )

        after_delete = _texts_by_slide(page, remaining)
        assert after_delete == baseline, (
            "После удаления добавленного слайда текст исходных слайдов пропал или изменился: "
            f"было {baseline}, стало {after_delete}"
        )

        payload_slides = _wait_for_saved_slides(api_client, auth_token, template_presentation, len(slides_before))
        assert [str(slide.get("id")) for slide in payload_slides] == slides_before, (
            "Сохранённый порядок слайдов не совпадает с исходным: "
            f"{[slide.get('id') for slide in payload_slides]}"
        )
        assert [slide.get("order") for slide in payload_slides] == list(range(1, len(slides_before) + 1)), (
            f"Сохранённая нумерация слайдов не последовательна: "
            f"{[slide.get('order') for slide in payload_slides]}"
        )
        for slide in payload_slides:
            text_items = [item for item in (slide.get("items") or []) if item.get("type") == "text"]
            assert len(text_items) == 2, (
                f"На слайде {slide.get('id')} после удаления не 2 текстовых элемента: "
                f"{[item.get('id') for item in text_items]}"
            )
    finally:
        context.close()


@allure.feature("Редактор: шаблоны")
@allure.story("добавленный макет и тексты переживают reload и повторный вход")
def test_template_layout_survives_reload_and_reentry(
    browser: Browser, api_client, auth_token, ui_base_url, template_presentation
) -> None:
    """Сценарий 3: после reload и повторного входа шаблон сохраняет макет и тексты."""
    layout_index = _layout_with_text_index(api_client, auth_token, template_presentation)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        _open_template_editor(page, ui_base_url, template_presentation)

        slides_before = _slide_ids(page)
        assert len(slides_before) == TEMPLATE_SLIDES, (
            f"В редакторе шаблона ожидалось {TEMPLATE_SLIDES} слайда, найдено {len(slides_before)}"
        )
        first_slide = slides_before[0]
        _open_slide(page, first_slide)
        _wait_for_editor_items(page, 2)
        baseline_first = _text_blocks(page)
        assert len(baseline_first) == 2, (
            f"Исходный слайд шаблона без видимого текста до проверки: {baseline_first}"
        )

        _add_layout(page, layout_index)
        slides_after_add = _wait_for_slide_count(page, len(slides_before) + 1)
        added = [slide for slide in slides_after_add if slide not in slides_before]
        assert len(added) == 1, f"Не удалось определить единственный добавленный слайд: {added}"
        added_slide = added[0]
        # Дождаться автосохранения, иначе reload покажет состояние до добавления.
        _wait_for_saved_slides(api_client, auth_token, template_presentation, len(slides_before) + 1)
        _open_slide(page, added_slide)
        _wait_for_editor_items(page, 2)
        added_blocks = _text_blocks(page)
        assert len(added_blocks) == 2, (
            f"На добавленном слайде до reload ожидалось 2 текстовых блока, найдено {added_blocks}"
        )

        # Reload страницы редактора: состояние должно восстановиться из сохранённого шаблона.
        page.reload(wait_until="domcontentloaded", timeout=90_000)
        expect(page.locator(EDITOR_LAYER)).to_be_visible(timeout=90_000)
        page.wait_for_timeout(8_000)
        after_reload = _wait_for_slide_count(page, len(slides_before) + 1)
        assert after_reload == slides_after_add, (
            "После reload список слайдов шаблона изменился: "
            f"было {slides_after_add}, стало {after_reload}"
        )
        _open_slide(page, first_slide)
        _wait_for_editor_items(page, 2)
        assert _text_blocks(page) == baseline_first, (
            "После reload текст исходного слайда пропал или изменился"
        )

        # Повторный вход в редактор шаблона из дашборда.
        page.goto(f"{ui_base_url}/dashboard", wait_until="domcontentloaded", timeout=90_000)
        page.wait_for_url("**/dashboard**", timeout=90_000)
        _open_template_editor(page, ui_base_url, template_presentation)
        after_reentry = _wait_for_slide_count(page, len(slides_before) + 1)
        assert after_reentry == slides_after_add, (
            "При повторном входе список слайдов шаблона изменился: "
            f"было {slides_after_add}, стало {after_reentry}"
        )
        _open_slide(page, added_slide)
        _wait_for_editor_items(page, 2)
        assert len(_text_blocks(page)) == 2, (
            "При повторном входе текст добавленного слайда не отрисовался"
        )
        _open_slide(page, first_slide)
        _wait_for_editor_items(page, 2)
        assert _text_blocks(page) == baseline_first, (
            "При повторном входе текст исходного слайда пропал или изменился"
        )
    finally:
        context.close()
