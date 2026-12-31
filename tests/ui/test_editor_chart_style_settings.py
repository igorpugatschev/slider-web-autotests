"""Настройки стиля → Диаграмма: вёрстка секции и механика (задача 27022).

Покрытие (для настроек — отдельные копии эталона, для создания — UI-путь):
- структура секции «Диаграмма» (состав и порядок блоков, свёрнутость панелей);
- переключатель Цвет/Градиент и видимость зависимых блоков;
- слайдеры: прозрачность в процентах, двусторонняя яркость (значение не
  становится максимальным при перемещении левее 0);
- метки: Разрядность, Числовой формат, Формат отображения только у
  отрицательных значений, терминология «Разрядность»;
- выделение цвета сегментов меток (вкл/выкл, пикер, «Не выделять сегменты»);
- персистенция chartsFormat (перезагрузка + API read-back);
- чистота консоли при работе градиентного пикера;
- доступность переключателя осей на ноутбучном вьюпорте;
- кнопка «Использовать заливку из таблицы» в панели «Данные»;
- алгоритм глобальных и локальных настроек: несохранённое не применяется,
  сохранённое применяется ко всем диаграммам, локальное «Закругление углов»
  удерживается после глобального сохранения.
"""

import json
from io import BytesIO
import os
from pathlib import Path
import re
import time

import pytest
from PIL import Image
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import (
    click_content_tool,
    click_first_chart_variant,
    delete_presentation,
    get_presentation_json,
    open_editor,
    place_pending_item_on_board,
    wait_for_presentation_json,
)
from tests.ui.test_editor_release_candidate_features import _add_slide_from_available_template
from tests.ui.helpers.editor_entry import login
from tests.ui.test_editor_custom_fonts import _user_font_ids
from tests.ui.owned_presentations import OwnedPresentationFactory
from tests.ui.editor_regression_helpers import open_owned_editor
from clients.api_client import APIClient
from utils.concurrent_runs import OwnedResources
from utils.auth import login_access_token

pytestmark = [pytest.mark.ui, pytest.mark.concurrent_safe("owned")]

SLOW = 60_000

PANELS = ("Пользовательские шрифты", "Стиль диаграмм", "Текст", "Итоговые метки", "Метки сегментов")


def _user_click(page: Page, locator, label: str, timeout: int = 30_000) -> None:
    """Штатный клик мышью по центру видимого элемента (без force/JS)."""
    expect(locator).to_be_visible(timeout=timeout)
    box = locator.bounding_box()
    assert box, f"{label}: элемент без bounding box"
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _create_presentation_from_template(page: Page, ui_base_url: str) -> str:
    """Создать презентацию штатным путём: дашборд → Выбрать шаблон → Готовые."""
    last_error: Exception | None = None
    for attempt in range(3):
        page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
        expect(page.get_by_role("button", name=re.compile("User avatar"))).to_be_visible(timeout=SLOW)
        page.get_by_role("button", name="Выбрать шаблон Создать презентацию из шаблона", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible(timeout=SLOW)
        try:
            print("DIALOG_STATE", attempt + 1, dialog.aria_snapshot()[:400].replace("\n", " | "))
            _user_click(page, dialog.get_by_role("radio", name="Готовые шаблоны"), "radio Готовые шаблоны")
            page.wait_for_timeout(1_500)
            _user_click(page, dialog.get_by_text("Создать презентацию", exact=True).first, "Создать презентацию")
            expect(page.locator("#editorLayer")).to_be_visible(timeout=SLOW)
            _close_template_picker_after_creation(page)
            return page.url
        except Exception as exc:  # диалог периодически падает, повторяем с чистой загрузки
            last_error = exc
            print("CREATE_RETRY", attempt + 1, repr(exc)[:300])
    raise AssertionError(f"Диалог шаблонов не открыл редактор: {last_error!r}")


def _close_template_picker_after_creation(page: Page) -> None:
    """После создания презентации диалог шаблонов остаётся открытым по контракту продукта."""
    overlay = page.locator('[class*="back_layer_modal"]').first
    try:
        expect(overlay).to_be_visible(timeout=10_000)
    except AssertionError:
        return
    overlay.click(position={"x": 10, "y": 10})
    expect(overlay).to_be_hidden(timeout=SLOW)


def _fork_to_own_presentation(page: Page, template_url: str) -> int:
    """Первая правка создаёт собственную презентацию; вернуть её id."""
    if str(page.url) == template_url:
        page.wait_for_url(lambda url: str(url) != template_url, timeout=SLOW)
    match = re.search(r"presentation_id=(\d+)", page.url)
    assert match, f"URL редактора без presentation_id: {page.url}"
    return int(match.group(1))




def _open_style_settings(page: Page, ui_base_url: str, presentation_id: int) -> None:
    open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    settings = page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1, timeout=SLOW)
    settings.click()
    page.mouse.move(5, 5)
    expect(page.locator("div.tooltip-box").filter(has_text="Настройки")).to_be_hidden(timeout=SLOW)
    page.get_by_text("Настройки стиля", exact=True).filter(visible=True).click()
    expect(page.locator(".setting-page")).to_be_visible(timeout=SLOW)


def _select_chart_section(page: Page) -> None:
    trigger = page.locator(".setting-page span[class*='textLabel']").first
    trigger.click()
    option = page.locator("span[class*='dropdownOptionText'][title='Диаграмма']")
    expect(option).to_be_visible(timeout=SLOW)
    option.click()
    page.wait_for_timeout(800)


def _ensure_panel_open(page: Page, title: str) -> None:
    """Раскрыть панель, если она закрыта (вложенные панели меток открыты по умолчанию)."""
    btn = page.get_by_role("button", name=title, exact=True)
    if btn.get_attribute("aria-expanded") != "true":
        btn.click()
        page.wait_for_timeout(600)


def _panel(page: Page, title: str):
    header = page.get_by_role("button", name=title, exact=True)
    body_id = header.get_attribute("aria-controls")
    assert body_id, f"Панель {title!r} не раскрыта"
    return page.locator(f'[id="{body_id}"]')


def _toggle_fill_mode(page: Page, mode: str) -> None:
    """Переключить Цвет/Градиент в панели «Стиль диаграмм»."""
    panel = _panel(page, "Стиль диаграмм")
    panel.get_by_role("tab", name=mode, exact=True).click()
    page.wait_for_timeout(600)


def _number_value(control) -> int:
    raw = control.input_value()
    match = re.search(r"-?\d+", raw)
    assert match, f"в значении инпута нет числа: {raw!r}"
    return int(match.group())


@pytest.fixture
def chart_user_page(page, primary_ui_role, ui_base_url, auth_token):
    """Отдельный UI-вход после API-входа для cleanup, без снимка с начала длинного прогона."""
    login(page, ui_base_url, email=os.environ[primary_ui_role.email_variable],
          password=os.environ[primary_ui_role.password_variable])
    return page


@pytest.fixture(scope="module")
def chart_seed(browser, auth_storage_state, primary_ui_role, ui_base_url, tmp_path_factory):
    """Один проверенный эталон на процесс. Сценарии не открывают его на запись."""
    directory = tmp_path_factory.mktemp("chart-seed")
    role = primary_ui_role
    with APIClient() as client:
        token = login_access_token(client, email_variable=role.email_variable,
                                   password_variable=role.password_variable,
                                   role_label=role.role_label, on_missing="fail")
        resources = OwnedResources(f"chart-{os.urandom(8).hex()}")
        factory = OwnedPresentationFactory(client, token, resources, directory / "resources.json")
        try:
            seed = factory.create()
            context = browser.new_context(storage_state=auth_storage_state, viewport={"width": 1440, "height": 900})
            try:
                page = context.new_page()
                open_owned_editor(page, ui_base_url, seed)
                _place_chart(page, 0.5, 0.45)
                saved = wait_for_presentation_json(page, client, token, seed,
                    lambda doc: len(_chart_items_json(doc)) == 1, description="эталон с одной диаграммой")
            finally:
                context.close()
            yield seed, saved
        finally:
            factory.cleanup_remaining()


@pytest.fixture
def chart_copy(chart_seed, owned_presentation_factory, api_client, auth_token):
    seed, saved = chart_seed
    copy_id = owned_presentation_factory.duplicate(seed)
    copy = get_presentation_json(api_client, auth_token, copy_id)
    assert copy["slides"] == saved["slides"] and copy.get("chartsFormat") == saved.get("chartsFormat")
    return copy_id


@pytest.fixture
def chart_settings(authed_page, ui_base_url, chart_copy):
    _open_style_settings(authed_page, ui_base_url, chart_copy)
    _select_chart_section(authed_page)
    return authed_page


def test_chart_section_structure_collapsed(chart_settings: Page):
    text = chart_settings.locator(".setting-page").inner_text()
    for label in PANELS:
        assert label in text, f"блок {label!r} отсутствует в секции"
    assert "Использовать закругленные углы" in text
    assert "Отображать оси" in text
    assert "Сохранить как шаблон" in text
    order = [text.index(label) for label in PANELS]
    assert order == sorted(order), "порядок панелей секции отличается"
    assert text.index("Использовать закругленные углы") > text.index("Метки сегментов")


def test_rounding_control_preserves_percentage_when_reopened(chart_settings: Page):
    page = chart_settings
    toggle = page.get_by_role("switch", name="Использовать закругленные углы")
    rounding = page.locator("[class*='chartRounding']")
    field = rounding.locator("input").filter(visible=True).last
    if toggle.get_attribute("aria-checked") == "true":
        toggle.click()
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    toggle.scroll_into_view_if_needed()
    page.screenshot(path=str(evidence / "rounding-disabled.png"), full_page=True)
    (evidence / "rounding-disabled.json").write_text(json.dumps({
        "viewport": page.viewport_size,
        "state": rounding.aria_snapshot(),
        "visual_review": "PENDING_FIGMA_STATE_MATCH",
    }, ensure_ascii=False, indent=2))
    expect(field).to_be_hidden()
    toggle.click()
    for value in (0, 100, 37):
        field.click()
        field.press("ControlOrMeta+A")
        field.press_sequentially(str(value))
        field.press("Enter")
        toggle.click()
        expect(field).to_be_hidden()
        toggle.click()
        expect(field).to_be_visible()
        assert _number_value(field) == value


def test_font_section_and_palette_navigation(chart_settings: Page):
    page = chart_settings
    header = page.get_by_role("button", name="Пользовательские шрифты", exact=True)
    expect(header).to_have_attribute("aria-expanded", "false")
    header.click()
    upload = _panel(page, "Пользовательские шрифты").get_by_role("button", name="Добавить шрифт")
    expect(upload).to_be_visible()
    header.click()
    expect(upload).to_be_hidden()
    page.locator(".setting-page span[class*='textLabel']").first.click()
    choices = page.locator("span[class*='dropdownOptionText']").filter(visible=True)
    expect(choices.first).to_have_text("Цветовая палитра")
    choices.first.click()
    expect(page.get_by_text("Акцентные цвета", exact=True).first).to_be_visible()


def test_segment_patterns_and_independent_label_panels(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    panel = _panel(page, "Стиль диаграмм")
    sections = panel.locator("section")
    for title in ("Стиль линий", "Обводка сегментов"):
        section = sections.filter(has=page.get_by_role("heading", name=title, exact=True))
        expect(section.get_by_role("textbox", name="Цвет HEX")).to_be_editable()
    pattern = sections.filter(has=page.get_by_role("heading", name="Стиль сегментов")).get_by_role("button")
    for title in ("По диагонали вверх", "По диагонали вниз", "Без штриховки"):
        pattern.click()
        page.get_by_text(title, exact=True).filter(visible=True).last.click()
        expect(pattern).to_have_attribute("aria-label", title)
    _ensure_panel_open(page, "Итоговые метки")
    labels = _panel(page, "Итоговые метки")
    positive = labels.get_by_role("button", name="Положительные значения")
    negative = labels.get_by_role("button", name="Отрицательные значения")
    previous = negative.get_attribute("aria-expanded")
    positive.click()
    expect(negative).to_have_attribute("aria-expanded", previous)


@pytest.mark.parametrize("title", ["Итоговые метки", "Метки сегментов"])
def test_label_subsections_open_and_close_independently(chart_settings: Page, title: str):
    page = chart_settings
    _ensure_panel_open(page, title)
    body = _panel(page, title)
    positive = body.get_by_role("button", name="Положительные значения")
    negative = body.get_by_role("button", name="Отрицательные значения")
    for subsection in (positive, negative):
        expect(subsection).to_be_visible()
        expect(subsection).to_have_attribute("aria-expanded", "false")
    positive.click()
    expect(positive).to_have_attribute("aria-expanded", "true")
    expect(negative).to_have_attribute("aria-expanded", "false")
    negative.click()
    expect(positive).to_have_attribute("aria-expanded", "true")
    expect(negative).to_have_attribute("aria-expanded", "true")
    positive.click()
    expect(positive).to_have_attribute("aria-expanded", "false")
    expect(negative).to_have_attribute("aria-expanded", "true")
    page.get_by_role("button", name=title, exact=True).click()
    expect(body).to_be_hidden()


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
@pytest.mark.parametrize("title", ["Итоговые метки", "Метки сегментов"])
def test_label_number_options_by_sign(chart_settings: Page, mode: str, title: str):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    _ensure_panel_open(page, title)
    for sign in ("Положительные значения", "Отрицательные значения"):
        _ensure_panel_open(page, sign)
        section = _panel(page, sign)
        options = {
            "Разрядность": ("1.0", "1.00", "1.000", "1.0000", "1"),
            "Числовой формат": ("Числовой", "Денежный", "Процентный", "Общий"),
        }
        if sign == "Отрицательные значения":
            options["Формат отображения"] = ("(1)", "-1")
        for label, values in options.items():
            field = section.locator("[class*='side_menu_option']").filter(
                has=page.get_by_text(label, exact=True)
            ).locator("span[class*='textLabel']")
            for value in values:
                field.click()
                if value == values[0]:
                    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
                    evidence.mkdir(parents=True, exist_ok=True)
                    page.screenshot(
                        path=str(evidence / f"number-menu-{mode}-{title}-{sign}-{label}.png"),
                        full_page=True,
                    )
                page.locator(f"span[class*='dropdownOptionText'][title='{value}']").filter(visible=True).click()
                expect(field).to_have_attribute("title", value)


def test_gradient_points_keep_separate_values_and_share_angle(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Градиент")
    panel = _panel(page, "Стиль диаграмм")
    panel.get_by_role("button", name="Правила градиента для диаграмм — подсказка").hover()
    tooltip = page.get_by_role("tooltip")
    for fragment in ("Цвет 1", "Цвет 2", "прозрачность", "яркость", "угол", "акцентных цветов"):
        expect(tooltip).to_contain_text(fragment)
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / "gradient-help.png"), full_page=True)
    fields = {
        label: panel.locator("[class*='side_menu_option']").filter(
            has=page.get_by_text(label, exact=True)
        ).locator("input").filter(visible=True).first
        for label in ("Прозрачность", "Яркость", "Угол")
    }
    values = {"Цвет 1": (26, -15), "Цвет 2": (73, 31)}
    for point, (alpha, light) in values.items():
        panel.get_by_role("button", name=point, exact=True).click()
        for label, value in (("Прозрачность", alpha), ("Яркость", light)):
            fields[label].fill(str(value))
            fields[label].press("Enter")
    fields["Угол"].fill("37")
    fields["Угол"].press("Enter")
    for point, (alpha, light) in values.items():
        panel.get_by_role("button", name=point, exact=True).click()
        for label, value in (("Прозрачность", alpha), ("Яркость", light), ("Угол", 37)):
            expect(fields[label]).to_have_value(re.compile(rf"^{value}(?:[%°˚])?$"))
        fields["Угол"].scroll_into_view_if_needed()
        page.screenshot(path=str(evidence / f"gradient-point-{point}.png"), full_page=True)


@pytest.mark.parametrize("sign", ["Положительные значения", "Отрицательные значения"])
def test_custom_segment_gradient_is_separate_from_label_color(chart_settings: Page, sign: str):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Градиент")
    _ensure_panel_open(page, "Метки сегментов")
    _ensure_panel_open(page, sign)
    panel = _panel(page, sign)
    toggle = panel.get_by_role("switch", name="Своя заливка")
    colors = panel.get_by_role("textbox", name=re.compile(r"^Цвет(?: [12])? HEX$"))
    expect(toggle).not_to_be_checked()
    expect(colors).to_have_count(1)
    text_color = colors.first.input_value()
    toggle.click()
    expect(colors).to_have_count(3)
    for index, value in enumerate(("AA5522", "4499CC"), start=1):
        colors.nth(index).fill(value)
        colors.nth(index).press("Enter")
    angle = panel.locator("[class*='side_menu_option']").filter(
        has=page.get_by_text("Угол", exact=True)
    ).locator("input").filter(visible=True).first
    angle.fill("61")
    angle.press("Enter")
    assert _number_value(angle) == 61
    expect(colors.nth(1)).to_have_value(re.compile("#?aa5522", re.I))
    expect(colors.nth(2)).to_have_value(re.compile("#?4499cc", re.I))
    toggle.click()
    expect(colors).to_have_count(1)
    expect(colors.first).to_have_value(text_color)


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
@pytest.mark.parametrize("target", [
    "Текст", "Стиль линий", "Обводка сегментов",
    "Итоговые метки / Положительные значения", "Итоговые метки / Отрицательные значения",
    "Метки сегментов / Положительные значения", "Метки сегментов / Отрицательные значения",
])
def test_chart_property_palette_edits_solid_color(chart_settings: Page, mode: str, target: str):
    """Палитра выбранного свойства, независимо от режима заливки всей диаграммы."""
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    if target in ("Стиль линий", "Обводка сегментов"):
        section = _panel(page, "Стиль диаграмм").locator("section").filter(
            has=page.get_by_role("heading", name=target, exact=True)
        )
    else:
        for title in target.split(" / "):
            _ensure_panel_open(page, title)
        section = _panel(page, title)
    section.get_by_role("button", name="Цвет", exact=True).first.click()
    palette = page.get_by_role("dialog").filter(has=page.get_by_role("radio", name="Нет цвета"))
    expect(palette.get_by_role("radio", name="Нет цвета")).to_be_visible()
    print(f"Открыта палитра: {mode} → {target}", palette.aria_snapshot())
    # UPD30.11: цвет свойства — однотонный; градиент задаётся режимом заливки.
    expect(palette.get_by_text("Градиент", exact=True)).to_have_count(0)
    if target == "Текст" and mode == "Цвет":
        # Замечания дизайнера 1065538: имена базовых цветов и скрытие подсказки.
        for key, label in (("background", "Цвет фона"), ("text", "Цвет текста")):
            palette.get_by_role("radio", name=f"Select color {key}", exact=True).hover()
            expect(page.get_by_role("tooltip")).to_have_text(label)
        palette.get_by_role("button", name="Добавить цвет", exact=True).hover()
        expect(page.get_by_role("tooltip")).to_have_text("Добавить цвет")
    palette.get_by_role("button", name="Добавить цвет", exact=True).click()
    if target == "Текст" and mode == "Цвет":
        expect(page.get_by_role("tooltip")).not_to_be_visible()
    print("Расширенный выбор цвета", palette.aria_snapshot())
    color = palette.get_by_role("textbox")
    expect(color).to_be_editable()
    color.fill("A43C72")
    color.press("Enter")
    expect(color).to_have_value(re.compile("#?a43c72", re.I))
    if target == "Текст" and mode == "Цвет":
        evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
        evidence.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(evidence / "expanded-property-palette.png"), full_page=True)
        controls = palette.get_by_role("button", name="Выбрать", exact=True)
        expect(controls).to_be_visible()
        (evidence / "expanded-property-palette.json").write_text(json.dumps({
            "viewport": page.viewport_size,
            "aria": palette.aria_snapshot(),
            "bounds": palette.bounding_box(),
            "confirm_styles": controls.evaluate("""element => {
                const s = getComputedStyle(element), r = element.getBoundingClientRect();
                return {width:r.width,height:r.height,font:s.fontFamily,
                    fontSize:s.fontSize,fontWeight:s.fontWeight,radius:s.borderRadius};
            }"""),
            "review_status": "PENDING_FIGMA_COMPARISON_NOT_BASELINE",
        }, ensure_ascii=False, indent=2))
        controls.click()
        expect(section.get_by_role("textbox", name="Цвет HEX").first).to_have_value(
            re.compile("#?a43c72", re.I)
        )


@pytest.mark.parametrize("sign", ["Положительные значения", "Отрицательные значения"])
@pytest.mark.parametrize(("mode", "stop"), [
    ("Цвет", "Цвет"), ("Градиент", "Цвет 1"), ("Градиент", "Цвет 2"),
])
def test_custom_segment_color_menu(chart_settings: Page, mode: str, sign: str, stop: str):
    """Проверить фактическое меню своей заливки отдельно от цвета текста метки."""
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    _ensure_panel_open(page, "Метки сегментов")
    _ensure_panel_open(page, sign)
    section = _panel(page, sign)
    toggle = section.get_by_role("switch", name="Своя заливка")
    if not toggle.is_checked():
        toggle.click()
    swatches = section.get_by_role("button", name=stop, exact=True)
    expect(swatches).to_have_count(2 if mode == "Цвет" else 1)
    swatches.last.click()
    palette = page.get_by_role("dialog").filter(has=page.get_by_role("radio", name="Нет цвета"))
    expect(palette.get_by_role("radio", name="Нет цвета")).to_be_visible()
    print(f"Своя заливка: {mode} → {sign} → {stop}", palette.aria_snapshot())
    # Цвет точки градиента — отдельный однотонный цвет, не вложенный градиент.
    expect(palette.get_by_text("Яркость", exact=True)).to_be_visible()
    expect(palette.get_by_text("Прозрачность", exact=True)).to_be_visible()
    expect(palette.get_by_text("Градиент", exact=True)).to_have_count(0)


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
def test_line_and_border_styles_are_independent(chart_settings: Page, mode: str, ui_base_url, api_client, auth_token):
    page = chart_settings
    presentation_id = int(re.search(r"presentation_id=(\d+)", page.url).group(1))
    chosen_thickness = {}
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    panel = _panel(page, "Стиль диаграмм")
    for title, color in (("Стиль линий", "882244"), ("Обводка сегментов", "336699")):
        section = panel.locator("section").filter(has=page.get_by_role("heading", name=title, exact=True))
        trigger = section.locator("[role='button']").filter(has=page.locator("input[readonly]"))
        trigger.click()
        page.get_by_text("Без штриховки", exact=True).filter(visible=True).last.click()
        expect(trigger).to_have_attribute("aria-label", "Без штриховки")
        trigger.click()
        samples = page.locator("[class*='lineItem']").filter(has=page.locator("svg line")).filter(visible=True)
        expect(samples.first).to_be_visible()
        thicknesses = samples.all_text_contents()
        assert len(set(thicknesses)) > 1, thicknesses
        evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
        evidence.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(evidence / f"line-menu-{mode}-{title}.png"), full_page=True)
        sample = samples.first if title == "Стиль линий" else samples.last
        thickness = sample.inner_text().strip()
        chosen_thickness[title] = thickness
        sample.click()
        expect(trigger).to_have_attribute("aria-label", re.compile(re.escape(thickness)))
        field = section.get_by_role("textbox", name="Цвет HEX")
        field.fill(color)
        field.press("Enter")
    _style_save(page)
    _back_to_editor(page)
    wait_for_presentation_json(
        page, api_client, auth_token, presentation_id,
        lambda payload: all(color in str(payload.get("chartsFormat", {})) for color in ("882244", "336699")),
        description="оба выбранных цвета сохранены в настройках диаграмм",
    )
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)
    _ensure_panel_open(page, "Стиль диаграмм")
    expect(panel.get_by_role("tab", selected=True)).to_contain_text(mode)
    for title, color in (("Стиль линий", "882244"), ("Обводка сегментов", "336699")):
        section = panel.locator("section").filter(has=page.get_by_role("heading", name=title, exact=True))
        trigger = section.locator("[role='button']").filter(has=page.locator("input[readonly]"))
        expect(trigger).to_have_attribute("aria-label", re.compile(re.escape(chosen_thickness[title])))
        expect(section.get_by_role("textbox", name="Цвет HEX")).to_have_value(re.compile(f"#?{color}", re.I))


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
@pytest.mark.parametrize("title", ["Итоговые метки", "Метки сегментов"])
def test_label_font_settings_by_sign(chart_settings: Page, mode: str, title: str):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    _ensure_panel_open(page, title)
    for sign in ("Положительные значения", "Отрицательные значения"):
        _ensure_panel_open(page, sign)
        section = _panel(page, sign)
        upper = section.get_by_role("switch", name="Верхний регистр")
        if (mode, title, sign) == ("Градиент", "Итоговые метки", "Отрицательные значения"):
            expect(upper).to_have_count(0)
            color = section.get_by_role("textbox", name="Цвет HEX")
            color.fill("BC5043")
            color.press("Enter")
            expect(color).to_have_value(re.compile("#?bc5043", re.I))
            continue
        font = section.locator("[class*='side_menu_option']").filter(has=page.get_by_text("Текст", exact=True))
        selectors = font.locator("span[class*='textLabel']")
        family, weight = selectors.nth(0), selectors.nth(1)
        family.click()
        choices = page.locator("span[class*='dropdownOptionText']").filter(visible=True)
        choices.filter(has_text=re.compile("^Montserrat$")).first.click()
        expect(family).to_have_text("Montserrat")
        previous = weight.inner_text()
        weight.click()
        alternative = choices.filter(has_not_text=re.compile(f"^{re.escape(previous)}$")).first
        selected = alternative.inner_text()
        alternative.click()
        expect(weight).to_have_text(selected)
        size = font.locator("input:not([type=hidden])").filter(visible=True).last
        size.fill("27")
        size.press("Tab")
        expect(size).to_have_value("27")
        previous_upper = upper.is_checked()
        upper.click()
        expect(upper).to_be_checked(checked=not previous_upper)


def test_solid_style_panel_matches_design_layout(chart_settings: Page):
    """Макет 16077:341219: текстовые слои трёх заголовков с шагом 158 px."""
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    panel = _panel(page, "Стиль диаграмм")
    headings = [panel.get_by_role("heading", name=name, exact=True) for name in (
        "Стиль линий", "Обводка сегментов", "Стиль сегментов"
    )]
    boxes = []
    for heading in headings:
        expect(heading).to_be_visible()
        # В Figma измерены текстовые слои. У элемента h4 есть собственная высота.
        boxes.append(heading.evaluate("""element => {
            const range = document.createRange();
            range.selectNodeContents(element);
            return range.getBoundingClientRect().toJSON();
        }"""))
    assert all(boxes)
    for current, following in zip(boxes, boxes[1:]):
        assert abs(following["x"] - current["x"]) <= 2, boxes
        assert abs(following["y"] - current["y"] - 158) <= 2, boxes
    # Снимки для отдельной сверки с Figma, не автоматически принятый baseline.
    page.set_viewport_size({"width": 1728, "height": 900})
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    states = []
    for mode_index, mode in enumerate(("Цвет", "Градиент")):
        _ensure_panel_open(page, "Стиль диаграмм")
        _toggle_fill_mode(page, mode)
        for panel_index, title in enumerate(PANELS):
            for other in PANELS:
                header = page.get_by_role("button", name=other, exact=True)
                if other != title and header.get_attribute("aria-expanded") == "true":
                    header.click()
            _ensure_panel_open(page, title)
            body = _panel(page, title)
            body.scroll_into_view_if_needed()
            image = evidence / f"design-{mode_index}-{panel_index}.png"
            page.screenshot(path=str(image), full_page=True)
            states.append({
                "mode": mode, "panel": title, "screenshot": image.name,
                "viewport": page.viewport_size, "bounds": body.bounding_box(),
                "accessible_state": body.aria_snapshot(),
                "visual_review": "PENDING_NOT_A_BASELINE",
            })
            if title in ("Итоговые метки", "Метки сегментов"):
                for sign_index, sign in enumerate(("Положительные значения", "Отрицательные значения")):
                    _ensure_panel_open(page, sign)
                    child = _panel(page, sign)
                    child.scroll_into_view_if_needed()
                    image = evidence / f"design-{mode_index}-{panel_index}-sign-{sign_index}.png"
                    page.screenshot(path=str(image), full_page=True)
                    states.append({
                        "mode": mode, "panel": title, "sign": sign,
                        "screenshot": image.name, "viewport": page.viewport_size,
                        "bounds": child.bounding_box(),
                        "accessible_state": child.aria_snapshot(),
                        "visual_review": "PENDING_NOT_A_BASELINE",
                    })
                    # Селекторы не являются button/input. Центрирование исключает
                    # перекрытие нижнего поля закреплённой кнопкой страницы.
                    child.locator("input,button,[class*='selectTrigger']").last.evaluate(
                        "element => element.scrollIntoView({block: 'center'})"
                    )
                    image = evidence / f"design-{mode_index}-{panel_index}-sign-{sign_index}-bottom.png"
                    page.screenshot(path=str(image), full_page=True)
                    states.append({
                        "mode": mode, "panel": title, "sign": sign,
                        "position": "bottom", "screenshot": image.name,
                        "viewport": page.viewport_size,
                        "visual_review": "PENDING_NOT_A_BASELINE",
                    })
                    own_fill = child.get_by_role("switch", name="Своя заливка")
                    if own_fill.count():
                        expect(own_fill).not_to_be_checked()
                        own_fill.click()
                        expect(own_fill).to_be_checked()
                        child.locator("input,button,[class*='selectTrigger']").last.evaluate(
                            "element => element.scrollIntoView({block: 'center'})"
                        )
                        image = evidence / f"design-{mode_index}-{panel_index}-sign-{sign_index}-own-fill.png"
                        page.screenshot(path=str(image), full_page=True)
                        states.append({
                            "mode": mode, "panel": title, "sign": sign,
                            "own_fill": True, "screenshot": image.name,
                            "viewport": page.viewport_size,
                            "accessible_state": child.aria_snapshot(),
                            "control_styles": child.locator(
                                "input,[class*='selectTrigger']"
                            ).evaluate_all("""elements => elements.map(element => {
                                const style = getComputedStyle(element);
                                const rect = element.getBoundingClientRect();
                                return {role:element.getAttribute('role'),
                                    label:element.getAttribute('aria-label'),
                                    width:rect.width,height:rect.height,
                                    font:style.font,fontSize:style.fontSize,
                                    color:style.color,background:style.backgroundColor,
                                    radius:style.borderRadius};
                            })"""),
                            "visual_review": "PENDING_NOT_A_BASELINE",
                        })
                        own_fill.click()
                        expect(own_fill).not_to_be_checked()
                    page.get_by_role("button", name=sign, exact=True).click()
    (evidence / "design-states.json").write_text(
        json.dumps(states, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_populated_font_upload_order(chart_settings: Page, api_client, auth_token):
    page = chart_settings
    title = "Пользовательские шрифты"
    _ensure_panel_open(page, title)
    panel = _panel(page, title)
    families = panel.locator("span[style*='font-family']")
    created = families.count() == 0
    initial_font_ids = _user_font_ids(api_client, auth_token) if created else set()
    uploaded_font_id = None
    family = families.first
    requests = []
    completed = set()
    failures = []
    on_request = lambda request: requests.append(request)
    on_finished = lambda request: completed.add(id(request))
    on_failed = lambda request: failures.append(request)
    page.on("request", on_request)
    page.on("requestfinished", on_finished)
    page.on("requestfailed", on_failed)
    try:
        if created:
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.split("?")[0].endswith("/api/v1/fonts"), timeout=SLOW
            ) as upload:
                panel.locator("#loadFont").set_input_files("data/fonts/positive/Lato-Regular.ttf")
            response = upload.value
            body = response.json()
            if response.ok and body.get("success") is True:
                uploaded_font_id = body["data"]["id"]
            print("FONT_UPLOAD", {"status": response.status, "success": body.get("success"),
                                  "response_keys": sorted(body)})
            expect(family).to_be_visible(timeout=SLOW)
        expect(family).to_be_visible(timeout=SLOW)
        assert family.inner_text().strip(), "Нет имени шрифта в списке загруженных семейств"
        header = page.get_by_role("button", name=title, exact=True).bounding_box()
        button = panel.get_by_role("button", name="Добавить шрифт").bounding_box()
        row = family.bounding_box()
        assert header and button and row
        assert header["y"] + header["height"] <= row["y"], (header, button, row)
        assert row["y"] + row["height"] <= button["y"], (header, button, row)
    except Exception:
        evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
        evidence.mkdir(parents=True, exist_ok=True)
        # Диагностика: отличить незавершённую общую загрузку шрифтов от
        # отсутствующего результата. Исходный таймаут теста не становится PASS.
        observation_started = time.monotonic()
        try:
            expect(family).to_be_visible(timeout=120_000)
            print("FONT_EXTENDED_OBSERVATION", {
                "family_visible": True,
                "additional_seconds": round(time.monotonic() - observation_started, 2),
            })
        except AssertionError:
            print("FONT_EXTENDED_OBSERVATION", {
                "family_visible": False,
                "additional_seconds": round(time.monotonic() - observation_started, 2),
            })
        screenshot = evidence / f"font-{time.time_ns()}.png"
        page.screenshot(path=str(screenshot), full_page=True)
        print("FONT_SCREENSHOT", str(screenshot))
        print("FONT_PANEL", panel.aria_snapshot())
        print("FONT_NETWORK", [
            {"resource": request.resource_type,
             "endpoint": request.url.split("?")[0].split("/")[-1],
             "finished": id(request) in completed,
             "failed": request in failures}
            for request in requests
            if request.resource_type == "font" or "/fonts" in request.url
        ])
        raise
    finally:
        page.remove_listener("request", on_request)
        page.remove_listener("requestfinished", on_finished)
        page.remove_listener("requestfailed", on_failed)
        if uploaded_font_id is not None and uploaded_font_id not in initial_font_ids:
            cleanup = api_client._request(
                "DELETE", "/api/v1/fonts/user",
                json={"ids": [uploaded_font_id]},
                headers={"Authorization": f"Bearer {auth_token}"},
            )
            assert cleanup.status_code == 200 and cleanup.json().get("success") is True
            assert uploaded_font_id not in _user_font_ids(api_client, auth_token)


def test_chart_style_heading_ink(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")
    colors = {
        name: panel.get_by_role("heading", name=name, exact=True).evaluate("el => getComputedStyle(el).color")
        for name in ("Стиль линий", "Обводка сегментов", "Стиль сегментов")
    }
    assert set(colors.values()) == {"rgb(26, 26, 27)"}, colors


def test_chart_text_control_geometry(chart_settings: Page):
    """Размеры и смещения относительно селектора семейства, Figma 16077:341219."""
    page = chart_settings
    _ensure_panel_open(page, "Текст")
    panel = _panel(page, "Текст")
    selectors = panel.locator("div:has(> div[class*='selectTrigger'])").filter(visible=True)
    header = {}
    for name in ("Назад", "Отмена", "Сохранить"):
        header[name] = page.get_by_role("button", name=name, exact=True).evaluate("""button => {
            const walker = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                if (!node.textContent.trim()) continue;
                const style = getComputedStyle(node.parentElement);
                const range = document.createRange();
                range.selectNodeContents(node);
                const box = range.getBoundingClientRect();
                return {font:style.fontFamily,size:style.fontSize,weight:style.fontWeight,
                    lineHeight:style.lineHeight,color:style.color,
                    textBounds:{x:box.x,y:box.y,width:box.width,height:box.height}};
            }
        }""")
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "header-typography.json").write_text(json.dumps(header, ensure_ascii=False, indent=2))
    family = selectors.first.bounding_box()
    assert family
    actual = {
        "семейство": family,
        "начертание": selectors.nth(1).bounding_box(),
        "размер": panel.locator("[class*='chartFontFace'] [class*='snow_input_regular']").filter(
            has=page.get_by_role("spinbutton")
        ).bounding_box(),
        "образец": panel.get_by_role("button", name="Цвет", exact=True).bounding_box(),
    }
    target = {"семейство": (0, 0, 352, 48), "начертание": (0, 56, 172, 48),
              "размер": (180, 56, 172, 48), "образец": (0, 154, 48, 48)}
    differences = {}
    for name, box in actual.items():
        assert box, name
        measured = (box["x"] - family["x"], box["y"] - family["y"], box["width"], box["height"])
        if any(abs(a - b) > 2 for a, b in zip(measured, target[name])):
            differences[name] = (measured, target[name])
    if differences:
        evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
        evidence.mkdir(parents=True, exist_ok=True)
        screenshot = evidence / f"geometry-{time.time_ns()}.png"
        page.screenshot(path=str(screenshot), full_page=True)
        print("GEOMETRY_SCREENSHOT", str(screenshot))
        print("GEOMETRY_ANCESTORS", selectors.first.evaluate("""el => {
            const result = [];
            for (let i=0; el && i<4; i++, el=el.parentElement) {
                const r=el.getBoundingClientRect();
                result.push({tag:el.tagName, cls:el.className, role:el.getAttribute('role'),
                    x:r.x,y:r.y,width:r.width,height:r.height});
            }
            return result;
        }"""))
    assert not differences, differences


def test_chart_percent_tracks_digits(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    row = _panel(page, "Стиль диаграмм").locator("[class*='option_range']").first
    field = row.locator("input").filter(visible=True).last
    for value in ("7", "40", "100"):
        field.fill(value)
        field.press("Enter")
        expect(field).to_have_value(value)
        unit = row.get_by_text("%", exact=True)
        expect(unit).to_be_visible()
        gap = field.evaluate("""(input) => {
            const style = getComputedStyle(input);
            const ctx = document.createElement('canvas').getContext('2d');
            ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
            const end = input.getBoundingClientRect().left + parseFloat(style.paddingLeft)
                + parseFloat(style.borderLeftWidth) + ctx.measureText(input.value).width;
            return input.parentElement.querySelector('[class*="input_unit"]').getBoundingClientRect().left - end;
        }""")
        assert abs(gap) <= 2, (value, gap)


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
@pytest.mark.parametrize("sign", ["Положительные значения", "Отрицательные значения"])
def test_segment_pixels_restore_inherited_fill(
    chart_scene, mode: str, sign: str, ui_base_url, api_client, auth_token
):
    """Собственная диаграмма: UI-данные → своя заливка → возврат наследования."""
    page, presentation_id = chart_scene
    _goto_slide(page, 0)
    item = _chart_items_json(get_presentation_json(api_client, auth_token, presentation_id))[0]
    data = item["chartData"]
    if isinstance(data, str):
        data = json.loads(data)
    value = -50 if sign == "Отрицательные значения" else 50
    parent = page.locator(f'{BOARD} #item_parent[data-id="{item["id"]}"]')
    parent.click()
    page.get_by_text("Данные", exact=True).click()
    row = page.get_by_role("row").filter(has_text=str(data["datasets"][0]["label"]))
    expect(row).to_have_count(1)
    cell = row.get_by_role("cell").nth(2)
    cell.dblclick()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.insert_text(str(value))
    page.keyboard.press("Enter")

    def value_persisted(payload):
        for saved in _chart_items_json(payload):
            if saved["id"] != item["id"]:
                continue
            raw = saved["chartData"]
            if isinstance(raw, str):
                raw = json.loads(raw)
            return raw["datasets"][0]["values"][0] == value
        return False

    wait_for_presentation_json(
        page, api_client, auth_token, presentation_id, value_persisted,
        description="значение нужного знака введено через таблицу диаграммы",
    )

    def open_fill():
        _open_style_settings(page, ui_base_url, presentation_id)
        _select_chart_section(page)
        _ensure_panel_open(page, "Стиль диаграмм")
        _toggle_fill_mode(page, mode)
        _ensure_panel_open(page, "Метки сегментов")
        _ensure_panel_open(page, sign)
        return _panel(page, sign)

    panel = open_fill()
    expect(panel.get_by_role("switch", name="Своя заливка")).not_to_be_checked()
    if page.get_by_role("button", name="Сохранить", exact=True).is_enabled():
        _style_save(page)
    _back_to_editor(page)
    _goto_slide(page, 0)
    canvas = parent.locator("canvas").first
    expect(canvas).to_be_visible()

    def pixels():
        with Image.open(BytesIO(canvas.screenshot())) as image:
            return list(image.convert("RGB").getdata())

    original = pixels()
    panel = open_fill()
    panel.get_by_role("switch", name="Своя заливка").click()
    fields = panel.get_by_role("textbox", name=re.compile(r"^Цвет(?: [12])? HEX$"))
    expect(fields).to_have_count(2 if mode == "Цвет" else 3)
    for index in range(1, fields.count()):
        fields.nth(index).fill("FA12DF")
        fields.nth(index).press("Enter")
    _style_save(page)
    _back_to_editor(page)
    _goto_slide(page, 0)
    selected = []
    deadline = time.monotonic() + 10
    while len(selected) < 30 and time.monotonic() < deadline:
        changed = pixels()
        assert len(changed) == len(original)
        selected = [i for i, (r, g, b) in enumerate(changed)
                    if r > 210 and g < 60 and b > 185 and original[i] != changed[i]]
    assert len(selected) >= 30, "На собственной диаграмме не обнаружена заданная заливка"
    panel = open_fill()
    panel.get_by_role("switch", name="Своя заливка").click()
    _style_save(page)
    _back_to_editor(page)
    _goto_slide(page, 0)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        restored = pixels()
        if all(restored[i] == original[i] for i in selected):
            return
    pytest.fail(f"После выключения своей заливки цвет не восстановлен: {mode}")


def test_solid_style_columns_align(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    panel = _panel(page, "Стиль диаграмм")
    for name in ("Стиль линий", "Обводка сегментов"):
        heading = page.get_by_role("heading", name=name, exact=True)
        section = panel.locator("section").filter(has=heading)
        style = section.get_by_text("Штриховка", exact=True).bounding_box()
        color = section.get_by_text("Цвет", exact=True).bounding_box()
        assert style and color
        assert abs(color["y"] - style["y"]) <= 2, (style, color)
        assert color["x"] > style["x"] + style["width"], (style, color)


@pytest.mark.parametrize("mode", ["Цвет", "Градиент"])
def test_fill_help_explains_sign_and_inherited_style(chart_settings: Page, mode: str):
    page = chart_settings
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, mode)
    _ensure_panel_open(page, "Метки сегментов")
    for sign in ("Положительные", "Отрицательные"):
        title = f"{sign} значения"
        _ensure_panel_open(page, title)
        button = _panel(page, title).get_by_role("button", name="Своя заливка — подсказка")
        button.hover()
        tip = page.get_by_role("tooltip").filter(has_text=f"{sign.lower()} сегменты")
        expect(tip).to_be_visible()
        for phrase in ("яркость", "прозрачность", "При выключении", "общий градиент" if mode == "Градиент" else "акцентный цвет"):
            expect(tip).to_contain_text(phrase)
        page.screenshot(path=str(evidence / f"fill-help-{mode}-{sign}.png"), full_page=True)
    page.get_by_role("button", name="Отображать оси — подсказка").hover()
    expect(page.get_by_role("tooltip").filter(has_text="только к новым диаграммам")).to_be_visible()
    page.screenshot(path=str(evidence / f"axes-help-{mode}.png"), full_page=True)


def test_hatch_menu_aligns_icons_and_labels(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    section = _panel(page, "Стиль диаграмм").locator("section").filter(
        has=page.get_by_role("heading", name="Стиль сегментов", exact=True)
    )
    section.get_by_role("button").click()
    evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / "hatch-menu.png"), full_page=True)
    for title in ("Без штриховки", "По диагонали вверх", "По диагонали вниз"):
        option = page.locator("[data-slot='side-menu-item']").filter(has_text=title).filter(visible=True)
        icon = option.locator("svg").bounding_box()
        text = option.get_by_text(title, exact=True).bounding_box()
        assert icon and text
        assert icon["x"] + icon["width"] <= text["x"]
        assert abs(icon["y"] + icon["height"] / 2 - text["y"] - text["height"] / 2) <= 2


def test_chart_text_controls_survive_mode_change(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Цвет")
    _ensure_panel_open(page, "Текст")
    panel = _panel(page, "Текст")
    selectors = panel.locator("span[class*='textLabel']")
    selectors.first.click()
    page.locator("span[class*='dropdownOptionText'][title='Montserrat']").filter(visible=True).first.click()
    weight = selectors.nth(1)
    old_weight = weight.inner_text()
    weight.click()
    choices = page.locator("span[class*='dropdownOptionText']").filter(visible=True)
    alternative = choices.filter(has_not_text=re.compile(f"^{re.escape(old_weight)}$")).first
    chosen_weight = alternative.inner_text()
    alternative.click()
    expect(weight).to_have_text(chosen_weight)
    size = panel.locator("[class*='chartFontFace'] input:not([type=hidden])").filter(visible=True)
    size.fill("24")
    size.press("Tab")
    color = panel.get_by_role("textbox", name="Цвет HEX")
    color.fill("AABBCC")
    color.press("Enter")
    upper = panel.get_by_role("switch", name="Верхний регистр")
    expected = "false" if upper.get_attribute("aria-checked") == "true" else "true"
    upper.click()
    _toggle_fill_mode(page, "Градиент")
    expect(upper).to_have_attribute("aria-checked", expected)
    expect(color).to_have_value(re.compile("#?aabbcc", re.I))
    expect(size).to_have_value("24")
    expect(selectors.first).to_have_text("Montserrat")
    expect(weight).to_have_text(chosen_weight)


def test_fill_toggle_switches_gradient_blocks(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")

    # дефолт сборки: один из режимов выбран, переключатель существует
    expect(panel.get_by_role("tab", selected=True)).to_have_count(1)

    # перевести в однотонный режим и зафиксировать видимость блоков
    if "Цвет" not in panel.get_by_role("tab", selected=True).inner_text():
        _toggle_fill_mode(page, "Цвет")
        panel = _panel(page, "Стиль диаграмм")
    solid_text = panel.inner_text()
    assert "Прозрачность сегментов" in solid_text
    assert "Стиль сегментов" in solid_text
    assert "Правила градиента" not in solid_text

    # переключить на градиент: меняется состав блоков
    _toggle_fill_mode(page, "Градиент")
    panel = _panel(page, "Стиль диаграмм")
    gradient_text = panel.inner_text()
    assert "Правила градиента" in gradient_text
    assert "Прозрачность" in gradient_text
    assert "Яркость" in gradient_text
    assert "Угол" in gradient_text
    assert "Стиль сегментов" not in gradient_text, "стиль сегментов должен скрываться в градиенте"

    # обратное переключение возвращает блоки
    _toggle_fill_mode(page, "Цвет")
    panel = _panel(page, "Стиль диаграмм")
    assert "Стиль сегментов" in panel.inner_text()


def test_transparency_slider_shows_percent(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")
    if "Цвет" not in panel.get_by_role("tab", selected=True).inner_text():
        _toggle_fill_mode(page, "Цвет")
        panel = _panel(page, "Стиль диаграмм")

    row = panel.locator("div[class*='option_range']").first
    number_input = row.locator("input").first
    expect(number_input).to_be_visible()
    default_value = _number_value(number_input)
    assert 0 <= default_value <= 100

    number_input.click()
    number_input.press("ControlOrMeta+A")
    number_input.press_sequentially("40")
    number_input.press("Enter")
    page.wait_for_timeout(400)
    # blur числового поля до взаимодействия со слайдером: иначе его локальный
    # commit по blur перезапишет значение, выбранное кликом по треку
    panel.get_by_text("Прозрачность сегментов", exact=True).first.click()
    page.wait_for_timeout(300)
    assert _number_value(number_input) == 40, "прозрачность не применилась из числового поля"

    # клик по левой части трека не даёт максимума
    track = row.locator(".slider-track")
    box = track.bounding_box()
    assert box
    track.click(position={"x": box["width"] * 0.1, "y": box["height"] / 2})
    page.wait_for_timeout(400)
    left_value = _number_value(number_input)
    assert 0 <= left_value <= 30, f"клик у левого края дал неожиданное значение: {left_value}"
    for value in (0, 1, 99, 100, -1, 101, 2147483647):
        number_input.click()
        number_input.press("ControlOrMeta+A")
        number_input.press_sequentially(str(value))
        number_input.press("Enter")
        panel.get_by_text("Прозрачность сегментов", exact=True).first.click()
        actual = _number_value(number_input)
        assert 0 <= actual <= 100, (value, actual)
        if 0 <= value <= 100:
            assert actual == value, (value, actual)
    for invalid in ("", "abc", "<script>alert(1)</script>", "' OR 1=1 --"):
        number_input.click()
        number_input.press("ControlOrMeta+A")
        page.keyboard.insert_text(invalid)
        number_input.press("Enter")
        panel.get_by_text("Прозрачность сегментов", exact=True).first.click()
        assert 0 <= _number_value(number_input) <= 100, (invalid, number_input.input_value())
        expect(number_input).to_be_editable()


def test_brightness_slider_negative_side(chart_settings: Page):
    """Ретест-пункт апреля: перемещение левее 0 не даёт максимального значения."""
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")
    if "Градиент" not in panel.get_by_role("tab", selected=True).inner_text():
        _toggle_fill_mode(page, "Градиент")
        panel = _panel(page, "Стиль диаграмм")

    row = panel.locator("div[class*='option_range']").filter(
        has=page.locator(".custom-bidirectional-range-slider")
    ).first
    number_input = row.locator("input").first
    expect(number_input).to_be_visible()
    assert _number_value(number_input) == 0, "дефолт яркости должен быть 0"

    track = row.locator(".bidirectional-slider-track")
    track.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    box = track.bounding_box()
    assert box
    y = box["y"] + box["height"] / 2
    # перетащить ползунок в левую (отрицательную) часть трека
    page.mouse.move(box["x"] + box["width"] * 0.5, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.2, y, steps=10)
    page.mouse.up()
    page.wait_for_timeout(400)
    value = _number_value(number_input)
    assert value < 0, f"яркость после перемещения влево должна быть отрицательной, получено {value}"
    assert value != 100, "яркость стала максимальной при перемещении левее 0 (ретест-пункт апреля)"

    # ещё левее — значение уменьшается, а не скачет к максимуму
    box = track.bounding_box()
    assert box
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * 0.2, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.05, y, steps=10)
    page.mouse.up()
    page.wait_for_timeout(400)
    deeper = _number_value(number_input)
    assert deeper <= value, f"движение дальше влево увеличило значение: {value} -> {deeper}"
    for requested in (-100, -99, -1, 0, 1, 99, 100, -101, 101):
        number_input.click()
        number_input.press("ControlOrMeta+A")
        page.keyboard.insert_text(str(requested))
        typed = number_input.input_value()
        number_input.press("Enter")
        panel.get_by_role("heading", name="Стиль линий", exact=True).click()
        actual = _number_value(number_input)
        assert -100 <= actual <= 100, (requested, actual)
        if -100 <= requested <= 100:
            if actual != requested:
                evidence = Path(os.environ.get("SLIDER_MATRIX_LEDGER", ".reports/chart-style/ledger.json")).parent
                evidence.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(evidence / "brightness-input-mismatch.png"), full_page=True)
                print("BRIGHTNESS_INPUT", {"requested": requested, "typed": typed,
                                           "committed": number_input.input_value(),
                                           "type": number_input.get_attribute("type")})
            assert actual == requested, (requested, actual)
    for invalid in ("", "abc", "<script>alert(1)</script>", "' OR 1=1 --"):
        number_input.click()
        number_input.press("ControlOrMeta+A")
        page.keyboard.insert_text(invalid)
        number_input.press("Enter")
        panel.get_by_role("heading", name="Стиль линий", exact=True).click()
        assert -100 <= _number_value(number_input) <= 100, (invalid, number_input.input_value())
        expect(number_input).to_be_editable()


def test_final_marks_format_controls(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Итоговые метки")
    panel = _panel(page, "Итоговые метки")
    _ensure_panel_open(page, "Положительные значения")
    _ensure_panel_open(page, "Отрицательные значения")

    positive = _panel(page, "Положительные значения")
    negative = _panel(page, "Отрицательные значения")

    pos_text = positive.inner_text()
    assert "Разрядность" in pos_text, "терминология «Разрядность» не отражена"
    assert "Числовой формат" in pos_text
    assert "Формат отображения" not in pos_text, "у положительных значений не должно быть формата отображения"

    neg_text = negative.inner_text()
    assert "Формат отображения" in neg_text
    assert "-1" in neg_text

    # разрядность: варианты 1..1.0000, выбор сохраняется
    accuracy_trigger = positive.locator("[class*='side_menu_option']").filter(
        has=page.get_by_text("Разрядность", exact=True)
    ).locator("span[class*='textLabel']")
    accuracy_trigger.click()
    for variant in ("1", "1.0", "1.00", "1.000", "1.0000"):
        expect(page.locator(f"span[class*='dropdownOptionText'][title='{variant}']")).to_be_visible()
    page.locator("span[class*='dropdownOptionText'][title='1.00']").click()
    page.wait_for_timeout(400)
    assert accuracy_trigger.get_attribute("title") == "1.00"

    # числовой формат: четыре варианта
    format_trigger = positive.locator("[class*='side_menu_option']").filter(
        has=page.get_by_text("Числовой формат", exact=True)
    ).locator("span[class*='textLabel']")
    format_trigger.click()
    for variant in ("Общий", "Числовой", "Денежный", "Процентный"):
        expect(page.locator(f"span[class*='dropdownOptionText'][title='{variant}']")).to_be_visible()
    page.locator("span[class*='dropdownOptionText'][title='Процентный']").click()
    page.wait_for_timeout(400)
    assert format_trigger.get_attribute("title") == "Процентный"

    # формат отображения у отрицательных: -1 и (1)
    sign_trigger = negative.locator("[class*='side_menu_option']").filter(
        has=page.get_by_text("Формат отображения", exact=True)
    ).locator("span[class*='textLabel']")
    expect(sign_trigger).to_be_visible()
    assert sign_trigger.get_attribute("title") == "-1"
    sign_trigger.click()
    for variant in ("-1", "(1)"):
        expect(page.locator(f"span[class*='dropdownOptionText'][title='{variant}']")).to_be_visible()
    page.locator("span[class*='dropdownOptionText'][title='(1)']").click()
    page.wait_for_timeout(400)
    assert sign_trigger.get_attribute("title") == "(1)"


def test_segment_labels_highlight_flow(chart_settings: Page):
    page = chart_settings
    _ensure_panel_open(page, "Метки сегментов")
    _ensure_panel_open(page, "Положительные значения")
    positive = _panel(page, "Положительные значения")

    toggle = positive.get_by_role("switch", name="Своя заливка")
    fields = positive.get_by_role("textbox", name="Цвет HEX", exact=True)
    expect(toggle).not_to_be_checked()
    baseline = fields.count()
    toggle.click()
    expect(fields).to_have_count(baseline + 1)
    expect(fields.last).to_be_editable()
    toggle.click()
    expect(fields).to_have_count(baseline)
    expect(toggle).not_to_be_checked()


def test_persistence_after_save(chart_settings: Page, ui_base_url: str, api_client, auth_token):
    page = chart_settings
    presentation_id = int(re.search(r"presentation_id=(\d+)", page.url).group(1))

    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Градиент")
    panel = _panel(page, "Стиль диаграмм")
    transparency_row = panel.locator("div[class*='option_range']").filter(
        has=page.locator(".custom-range-slider")
    ).first
    transparency_input = transparency_row.locator("input").first
    transparency_input.fill("40")
    transparency_input.press("Enter")

    _ensure_panel_open(page, "Итоговые метки")
    _ensure_panel_open(page, "Отрицательные значения")
    negative = _panel(page, "Отрицательные значения")
    accuracy_trigger = negative.locator("[class*='side_menu_option']").filter(
        has=page.get_by_text("Разрядность", exact=True)
    ).locator("span[class*='textLabel']")
    accuracy_trigger.click()
    page.locator("span[class*='dropdownOptionText'][title='1.00']").click()
    page.wait_for_timeout(400)

    page.get_by_text("Сохранить", exact=True).filter(visible=True).first.click()
    # «Сохранить» в настройках открывает диалог выбора объёма применения стиля
    save_dialog = page.locator("[class*='popover_wrapper']").filter(
        has_text="Сохранение настроек стиля"
    ).first
    expect(save_dialog).to_be_visible(timeout=SLOW)
    save_dialog.get_by_text("Применить только изменённые настройки").first.click()
    save_dialog.get_by_role("button", name="Сохранить", exact=True).click()
    expect(save_dialog).to_be_hidden(timeout=SLOW)
    # возврат в редактор запускает конвейер сохранения на бэкенд:
    # «Сохранить» в настройках только применяет состояние локально
    page.get_by_text("Назад", exact=True).filter(visible=True).first.click()
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=SLOW)
    page.locator("#initial-loader").wait_for(state="hidden", timeout=SLOW)

    charts_format = _wait_persisted_charts_format(api_client, auth_token, presentation_id)
    labels_json = _find_labels(charts_format)
    if labels_json is not None:
        neg_rule = _find_rule(labels_json, "final", "negative")
        assert neg_rule is not None, "правило отрицательных итоговых меток не найдено в chartsFormat"
        assert neg_rule.get("accuracy") == 2, f"accuracy не сохранён: {neg_rule}"

    # перезагрузка: значения на месте
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=SLOW)
    page.locator("#initial-loader").wait_for(state="hidden", timeout=SLOW)
    settings = page.locator('[data-modal-type="settings"]')
    settings.click()
    page.mouse.move(5, 5)
    page.get_by_text("Настройки стиля", exact=True).filter(visible=True).click()
    expect(page.locator(".setting-page")).to_be_visible(timeout=SLOW)
    _select_chart_section(page)
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")
    expect(panel.get_by_role("tab", selected=True)).to_contain_text("Градиент")
    transparency_row = panel.locator("div[class*='option_range']").filter(
        has=page.locator(".custom-range-slider")
    ).first
    assert _number_value(transparency_row.locator("input").first) == 40


def test_gradient_picker_console_noise(chart_settings: Page):
    """Debug-логи пикера не должны попадать в консоль продакшена."""
    page = chart_settings
    _ensure_panel_open(page, "Стиль диаграмм")
    if "Градиент" not in _panel(page, "Стиль диаграмм").get_by_role("tab", selected=True).inner_text():
        _toggle_fill_mode(page, "Градиент")
    _ensure_panel_open(page, "Метки сегментов")
    _ensure_panel_open(page, "Положительные значения")
    positive = _panel(page, "Положительные значения")

    logs: list[str] = []
    page.on("console", lambda message: logs.append(message.text) if message.type == "log" else None)
    positive.get_by_role("switch", name="Своя заливка").click()
    page.wait_for_timeout(1_500)

    assert not logs, f"в консоль попали debug-сообщения при работе пикера: {logs[:5]}"


def _find_labels(charts_format: dict):
    theme = charts_format.get("theme") or {}
    labels = theme.get("labels")
    return labels if isinstance(labels, dict) else None


def _wait_persisted_charts_format(api_client, auth_token, presentation_id: int, timeout_s: int = 90) -> dict:
    """Дождаться, пока конвейер сохранения выгрузит chartsFormat в presentation JSON."""
    deadline = time.monotonic() + timeout_s
    last_keys: list = []
    while time.monotonic() < deadline:
        saved = get_presentation_json(api_client, auth_token, presentation_id)
        charts_format = saved.get("chartsFormat") if isinstance(saved, dict) else None
        if isinstance(charts_format, dict) and charts_format.get("style", {}).get("useGradient") is True:
            return charts_format
        last_keys = sorted(saved) if isinstance(saved, dict) else []
        time.sleep(3)
    raise AssertionError(
        f"chartsFormat.style.useGradient не сохранён за {timeout_s}с после возврата в редактор; ключи payload: {last_keys}"
    )


def _find_rule(labels: dict, value_constraint: str, sign_constraint: str):
    rules = labels.get("rules") or {}
    bucket = rules.get(value_constraint)
    if isinstance(bucket, dict) and sign_constraint in bucket:
        return bucket[sign_constraint]
    for key, value in (bucket or {}).items():
        if isinstance(value, dict) and value_constraint in str(key):
            return value
    return None


# --- Репродюсеры подтверждённых дефектов прогона 2026-11-10 (кандидат e9e8cc01c) ---


def _open_chart_panel_for_viewport(page: Page, ui_base_url: str, presentation_id: int) -> None:
    """Пользовательский путь к разделу «Диаграмма» для сценариев с заданным размером окна."""
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)


@pytest.fixture
def chart_page_viewport(authed_page, ui_base_url, chart_copy):
    def _open(width: int = 1440, height: int = 900) -> Page:
        authed_page.set_viewport_size({"width": width, "height": height})
        _open_chart_panel_for_viewport(authed_page, ui_base_url, chart_copy)
        return authed_page
    return _open


def test_axes_toggle_reachable_at_laptop_viewport(chart_page_viewport):
    """BUG-1: при окне 1440×900 переключатель «Отображать оси» перекрыт кнопкой «Сохранить как шаблон»."""
    page = chart_page_viewport(1440, 900)
    page.locator(".setting-page").hover()
    page.mouse.wheel(0, 3000)
    page.wait_for_timeout(600)

    toggle = page.get_by_role("switch", name="Отображать оси", exact=True)
    state_before = toggle.get_attribute("aria-checked")
    toggle.click(timeout=5_000)
    page.wait_for_timeout(800)

    assert toggle.get_attribute("aria-checked") != state_before, (
        "переключатель «Отображать оси» не изменил состояние: контрол недостижим при окне 1440×900"
    )


def test_gradient_colors_visible_and_editable(chart_page_viewport):
    """Обе акцентные точки выбираются для настройки яркости и прозрачности."""
    page = chart_page_viewport(1440, 1400)
    _ensure_panel_open(page, "Стиль диаграмм")
    panel = _panel(page, "Стиль диаграмм")
    if "Градиент" not in panel.get_by_role("tab", selected=True).inner_text():
        _toggle_fill_mode(page, "Градиент")

    panel = _panel(page, "Стиль диаграмм")
    for label in ("Цвет 2", "Цвет 1"):
        stop = panel.get_by_role("button", name=label, exact=True)
        stop.click()
        expect(stop).to_have_attribute("aria-pressed", "true")
        expect(panel.get_by_text("Яркость", exact=True)).to_be_visible()
        expect(panel.get_by_text("Прозрачность", exact=True)).to_be_visible()


def test_table_fill_toggle_present_in_chart_data(chart_user_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    """BUG-2: в таблице «Данные» отсутствует кнопка «Не использовать/Использовать заливку из таблицы».

    Подготовка — пользовательский путь (шаблон → диаграмма → fork); oracle —
    Playwright-локатор кнопки заливки, без page.evaluate.
    """
    page = chart_user_page
    template_url = _create_presentation_from_template(page, ui_base_url)
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    place_pending_item_on_board(page)
    presentation_id = _fork_to_own_presentation(page, template_url)
    qa_owned_resources.created("presentation", presentation_id)
    try:
        page.wait_for_timeout(2_000)

        page.get_by_text("Данные", exact=True).first.click()
        expect(page.locator(".jss_textarea")).to_have_count(1, timeout=SLOW)
        page.wait_for_timeout(1_500)

        fill_button = page.get_by_role(
            "button",
            name=re.compile(r"(не\s+использовать|использовать)\s+заливку\s+из\s+таблицы", re.I),
        )
        expect(fill_button.first).to_be_visible(timeout=SLOW)
    finally:
        qa_owned_resources.require_owned("presentation", presentation_id)
        delete_presentation(api_client, auth_token, presentation_id)






# --- Алгоритм глобальных и локальных настроек стиля (переносимая сцена) ---

BOARD = "#editorLayer #board[data-cur-board='current']"


def _board_box(page: Page):
    box = page.locator(BOARD).bounding_box()
    assert box, "Нет bounding box текущего слайда"
    return box


def _place_chart(page: Page, fx: float, fy: float) -> None:
    """Разместить диаграмму кликом мыши по слайду (пользовательский путь)."""
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    box = _board_box(page)
    page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
    page.wait_for_timeout(1_200)


def _chart_items(page: Page):
    return page.locator(f"{BOARD} #item_parent")


def _slide_thumbs(page: Page):
    return page.locator("[class*=slidePreview]")


def _goto_slide(page: Page, index: int) -> None:
    """Перейти к слайду по индексу миниатюры (0-based) с подтверждением активности."""
    thumbs = _slide_thumbs(page)
    for attempt in range(3):
        thumb = thumbs.all()[index]
        box = thumb.bounding_box()
        assert box, f"нет миниатюры слайда {index}"
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_timeout(1_000)
        if "slidePreviewActive" in (thumb.get_attribute("class") or ""):
            return
        print("SLIDE_SWITCH_RETRY", index, attempt)
    raise AssertionError(f"слайд {index} не стал активным после 3 кликов")


def _warmup(page: Page) -> None:
    """Прогрев: пройти все слайды (первый визит даёт недорисовку элементов)."""
    for slide in range(_slide_thumbs(page).count()):
        _goto_slide(page, slide)
    page.wait_for_timeout(800)


def _chart_contexts(item: dict) -> dict:
    raw = item.get("chartData")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return (raw or {}).get("contexts") or {} if isinstance(raw, dict) else {}


def _chart_items_json(payload: dict) -> list[dict]:
    items: list[dict] = []
    for slide in payload.get("slides") or []:
        for item in slide.get("items") or []:
            if isinstance(item, dict) and item.get("chartData"):
                items.append(item)
    return items


def _rounded_bar_values(payload: dict) -> list:
    return [((_chart_contexts(item).get("style") or {}).get("roundedBar")) for item in _chart_items_json(payload)]


def _global_use_smooth(payload: dict):
    return ((payload.get("chartsFormat") or {}).get("style") or {}).get("useSmooth")


def _style_save(page: Page) -> None:
    """Сохранить настройки стиля, применив только изменённые настройки."""
    page.get_by_text("Сохранить", exact=True).filter(visible=True).first.click()
    dialog = page.locator("[class*='popover_wrapper']").filter(has_text="Сохранение настроек стиля").first
    expect(dialog).to_be_visible(timeout=SLOW)
    dialog.get_by_text("Применить только изменённые настройки").first.click()
    dialog.get_by_role("button", name="Сохранить", exact=True).click()
    expect(dialog).to_be_hidden(timeout=SLOW)


def _back_to_editor(page: Page) -> None:
    page.get_by_role("button", name="Назад", exact=True).click()
    expect(page.locator(BOARD)).to_be_visible(timeout=SLOW)


@pytest.fixture
def chart_scene(chart_user_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    """Две диаграммы на двух слайдах, созданные пользовательским путём.

    Одинаковый тип на каждом слайде нужен для проверки «затронута/не затронута»:
    глобальная настройка применяется ко всем диаграммам без локальных правок,
    локальная правка удерживается. API — только уборка в finally.
    """
    page = chart_user_page
    page.set_viewport_size({"width": 1440, "height": 900})
    template_url = _create_presentation_from_template(page, ui_base_url)
    _place_chart(page, 0.5, 0.45)
    _add_slide_from_available_template(page)
    page.wait_for_timeout(1_000)
    _place_chart(page, 0.5, 0.45)
    presentation_id = _fork_to_own_presentation(page, template_url)
    qa_owned_resources.created("presentation", presentation_id)
    try:
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: len(_chart_items_json(payload)) == 2,
            description="две диаграммы на двух слайдах",
        )
        yield page, presentation_id
    finally:
        qa_owned_resources.require_owned("presentation", presentation_id)
        delete_presentation(api_client, auth_token, presentation_id)


def test_global_style_not_applied_without_save(chart_scene, api_client, auth_token, ui_base_url):
    """Несохранённая глобальная настройка не применяется к диаграммам."""
    page, presentation_id = chart_scene
    before = get_presentation_json(api_client, auth_token, presentation_id)
    use_smooth_before = _global_use_smooth(before)

    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)
    _ensure_panel_open(page, "Стиль диаграмм")
    rounded = page.get_by_role("switch", name="Использовать закругленные углы")
    state_before = rounded.get_attribute("aria-checked")
    rounded.click()
    assert rounded.get_attribute("aria-checked") != state_before, "переключатель скруглений не сменил состояние"

    page.get_by_role("button", name="Отмена", exact=True).click()
    save_button = page.get_by_role("button", name="Сохранить", exact=True)
    expect(save_button).to_be_disabled(timeout=SLOW)
    _back_to_editor(page)

    after = get_presentation_json(api_client, auth_token, presentation_id)
    assert _global_use_smooth(after) == use_smooth_before, (
        f"несохранённая настройка попала в модель: {use_smooth_before!r} -> {_global_use_smooth(after)!r}"
    )
    assert len(_chart_items_json(after)) == 2, "диаграммы сцены не сохранились"


def test_axes_change_applies_to_new_charts_only(chart_scene, api_client, auth_token, ui_base_url):
    page, presentation_id = chart_scene

    def axes(payload):
        result = {}
        for item in _chart_items_json(payload):
            data = item["chartData"]
            if isinstance(data, str):
                data = json.loads(data)
            result[data["id"]] = data["chartOptions"]["scales"]["x"]["display"]
        return result

    before = axes(get_presentation_json(api_client, auth_token, presentation_id))
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)
    toggle = page.get_by_role("switch", name="Отображать оси")
    expected = toggle.get_attribute("aria-checked") != "true"
    toggle.click()
    _style_save(page)
    _back_to_editor(page)
    _place_chart(page, 0.72, 0.65)
    after = axes(wait_for_presentation_json(
        page, api_client, auth_token, presentation_id,
        lambda payload: len(_chart_items_json(payload)) == 3,
        description="третья диаграмма сохранена после переключения осей",
    ))
    assert all(after[key] == visible for key, visible in before.items())
    new_ids = after.keys() - before.keys()
    assert len(new_ids) == 1
    assert after[new_ids.pop()] is expected


def test_global_style_applied_after_save(chart_scene, api_client, auth_token, ui_base_url):
    """Сохранённая глобальная настройка применяется ко всем диаграммам."""
    page, presentation_id = chart_scene
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)
    _ensure_panel_open(page, "Стиль диаграмм")
    rounded = page.get_by_role("switch", name="Использовать закругленные углы")
    if rounded.get_attribute("aria-checked") != "true":
        rounded.click()
    assert rounded.get_attribute("aria-checked") == "true", "переключатель скруглений не включился"

    _style_save(page)
    _back_to_editor(page)
    persisted = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _global_use_smooth(payload) is True,
        description="глобальные скругления сохранены в chartsFormat.style.useSmooth",
    )
    assert len(_chart_items_json(persisted)) == 2, "диаграммы сцены не сохранились"


def test_local_chart_setting_survives_global_save(chart_scene, api_client, auth_token, ui_base_url):
    """Локальное «Закругление углов» удерживается после глобального сохранения."""
    page, presentation_id = chart_scene
    _warmup(page)
    _goto_slide(page, 0)
    chart = _chart_items(page).first
    box = chart.bounding_box()
    assert box, "нет диаграммы на первом слайде"
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(1_500)
    page.mouse.click(box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.55)
    page.wait_for_timeout(1_200)
    target = page.get_by_role("spinbutton").last
    target.fill("30")
    page.keyboard.press("Enter")
    page.keyboard.press("Escape")
    page.wait_for_timeout(2_000)

    local = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: 30 in _rounded_bar_values(payload),
        description="локальный roundedBar=30 сохранён автосохранением",
    )
    print("LOCAL_ROUNDED", _rounded_bar_values(local))

    _open_style_settings(page, ui_base_url, presentation_id)
    _select_chart_section(page)
    _ensure_panel_open(page, "Стиль диаграмм")
    rounded = page.get_by_role("switch", name="Использовать закругленные углы")
    if rounded.get_attribute("aria-checked") != "true":
        rounded.click()
    _style_save(page)
    _back_to_editor(page)

    after = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _global_use_smooth(payload) is True,
        description="глобальное включение скруглений сохранено",
    )
    values = _rounded_bar_values(after)
    print("ROUNDED_AFTER_GLOBAL", values)
    assert 30 in values, f"локальный roundedBar затёрт глобальным сохранением: {values}"
