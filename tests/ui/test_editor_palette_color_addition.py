"""Палитра заливки фигуры: смена цвета не пополняет пользовательскую палитру.

Oracle: карточка 29024 (пп. 3.2, 3.3, AC1–AC9), Figma 15145-210994 (тултипы палитры),
Дополнение комментариев Алексея: все 12 системных цветов, корректные HEX,
порядок и подписи до и после изменения настроек палитры.

Согласованные правила поведения:
  - клик по системному цвету палитры только применяет заливку к элементу;
  - запись среди дополнительных цветов появляется исключительно по кнопке
    «Добавить цвет» (и только после «Выбрать»);
  - повторное добавление того же значения не создаёт вторую запись
    (сравнение по нормализованному HEX: trim, lowercase, 3→6 знаков);
  - совпадение добавляемого значения с системным цветом не блокирует добавление;
  - дополнительный цвет и применённая заливка переживают перезагрузку документа.

Тултипы свотчей проверяются по макету (без пиксельперфекта): «Акцент N»,
«Доп. цвет N», «Цвет фона», «Цвет текста», HEX для пользовательских цветов.
"""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from time import monotonic

import allure
import pytest
from playwright.sync_api import Page, expect, sync_playwright

from clients.api_client import APIClient
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    click_first_shape_variant,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
    install_shape_style_fixture,
    open_editor,
    place_pending_item_on_board,
    wait_for_presentation_json,
)
from tests.ui.helpers.editor_entry import login
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_global_style_settings_order import _open_style_settings
from tests.ui.test_editor_selective_style_settings import _back, _confirm
from utils.ui_runtime import redact_diagnostic_text

SLOW = 30_000
# Сохранение настроек стиля пишется в документ асинхронно: applySettings
# (useStyleSettings.js:84) сам в API не ходит, а применяет изменения к items,
# и документ сохраняется автосохранением редактора. Поэтому серверный
# read-back выполняем с увеличенным окном, а не с дефолтными 30 c.
SAVE_WAIT_MS = 180_000
SHAPE_ITEM_ID = 4101
POPOVER = '[class*="shape_color_peaker"]'
SYSTEM_COLOR_CASES = (
    ("background", "Фон", "background"),
    ("text", "Текст", "text"),
    ("accent1", "Акцент 1", "accent1"),
    ("accent2", "Акцент 2", "accent2"),
    ("accent3", "Акцент 3", "accent3"),
    ("accent4", "Акцент 4", "accent4"),
    ("accent5", "Акцент 5", "accent5"),
    ("accent6", "Акцент 6", "accent6"),
    ("background2", "Доп. цвет 1", "background2"),
    ("text2", "Доп. цвет 2", "text2"),
    ("hlink", "Доп. цвет 3", "hlink"),
    ("folHlink", "Доп. цвет 4", "folHlink"),
)
EXPLICIT_COLOR = "#123456"
EVIDENCE_ROOT = "test-results/palette-color-addition"
pytestmark = pytest.mark.concurrent_safe("owned")


def _evidence_directory(request) -> Path:
    """Каталог evidence теста; default вынесен в модуль, env переопределяет корень."""
    run_root = os.environ.get("DEVTOOLS_REPORTS_DIR")
    evidence_root = Path(run_root) / "palette" if run_root else Path(
        os.environ.get("SLIDER_QA_EVIDENCE_DIR", EVIDENCE_ROOT)
    )
    directory = evidence_root / request.node.name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@pytest.fixture
def authed_page(browser, ui_base_url, request) -> Page:
    """Затеняет conftest-сессию: свежий UI-логин на каждый тест.

    storage_state conftest живёт ~15-20 минут и рвёт длинные прогоны
    (19 падений финального прогона be4d84cc — уход на /auth/login).
    """
    context = browser.new_context(viewport={"width": 1680, "height": 1050})
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
    page.on(
        "console",
        lambda message: errors.append(f"console.error: {message.text}")
        if message.type == "error"
        else None,
    )
    login(
        page,
        ui_base_url,
        email=os.environ["VALID_EMAIL"],
        password=os.environ["VALID_PASSWORD"],
    )
    try:
        yield page
    finally:
        directory = _evidence_directory(request)
        (directory / "console-errors.json").write_text(
            json.dumps([redact_diagnostic_text(item) for item in errors], ensure_ascii=False, indent=2)
        )
        rep_call = getattr(request.node, "rep_call", None)
        outcome = "passed" if rep_call is not None and rep_call.passed else "failed"
        (directory / "outcome.json").write_text(json.dumps({"outcome": outcome}))
        if not page.is_closed():
            page.screenshot(path=str(directory / "final.png"), animations="disabled")
        context.close()


@pytest.fixture
def palette_directory(request) -> Path:
    """Каталог evidence теста: скриншоты сценариев рядом с артефактами фикстур."""
    return _evidence_directory(request)


@pytest.fixture
def palette_presentation(authed_page: Page, api_client, auth_token, qa_owned_resources) -> int:
    presentation_id: int | None = None
    restore = None
    try:
        presentation_id = qa_owned_resources.created(
            "presentation", create_disposable_presentation(
                api_client, auth_token, title=qa_owned_resources.namespace
            )
        )
        restore = install_shape_style_fixture(api_client, auth_token, presentation_id)
        prepared = get_presentation_json(api_client, auth_token, presentation_id)
        prepared_ids = [item.get("id") for slide in prepared.get("slides", []) for item in slide.get("items", [])]
        assert SHAPE_ITEM_ID in prepared_ids, (
            f"TEST_DATA_LIMITATION: fixture не сохранена для {presentation_id}; IDs={prepared_ids}"
        )
        yield presentation_id
    finally:
        try:
            if restore is not None and presentation_id is not None:
                # Клиент держит отложенный autosave палитры: сначала закрываем страницу,
                # иначе её флаш перезаписывает восстановленный JSON.
                if not authed_page.is_closed():
                    authed_page.goto("about:blank", wait_until="load")
                    authed_page.wait_for_timeout(1_000)
                    authed_page.close()
                restore.restore()
                restored = get_presentation_json(api_client, auth_token, presentation_id)
                assert restored == restore.snapshot, "Fixture не выполнил exact restore presentation JSON"
        finally:
            if presentation_id is not None:
                qa_owned_resources.cleanup(
                    "presentation", presentation_id,
                    lambda owned_id: delete_presentation(api_client, auth_token, owned_id),
                )


def _open_shape_popover(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    expect(page.locator("#editorLayer #board[data-cur-board='current']")).to_have_count(1, timeout=10_000)
    item = page.locator(f'#editorLayer #item_parent[data-id="{SHAPE_ITEM_ID}"]')
    expect(item).to_have_count(1, timeout=10_000)
    item.click(trial=True)
    item.click()
    bubble = page.locator(
        '#editContent:not(:has([class*="border_color_center_space"])) .color_bubble_small'
    )
    expect(bubble).to_have_count(1, timeout=10_000)
    bubble.click(trial=True)
    bubble.click()
    popover = page.locator(POPOVER)
    expect(popover).to_have_count(1, timeout=10_000)
    expect(popover).to_be_visible(timeout=10_000)
    expect(popover.get_by_role("button", name="Цвет", exact=True)).to_be_visible(timeout=10_000)
    return popover, failures, console


def _reopen_palette(page: Page):
    """Панель закрывается после «Выбрать»: открываем её снова для проверки UI-состава."""
    popover = page.locator(POPOVER)
    if popover.count() and popover.first.is_visible():
        return popover.first
    bubble = page.locator(
        '#editContent:not(:has([class*="border_color_center_space"])) .color_bubble_small'
    )
    expect(bubble).to_have_count(1, timeout=10_000)
    bubble.click(trial=True)
    bubble.click()
    expect(popover.first.get_by_role("button", name="Цвет", exact=True)).to_be_visible(timeout=10_000)
    return popover.first


def _user_color_bubbles(popover):
    """Свотчи дополнительных цветов: ряд перед блоком кнопок «Добавить цвет»/«Пипетка»."""
    grid = popover.get_by_role("radiogroup", name="Цвета", exact=True)
    if grid.count():
        return grid.get_by_role("radio", name=re.compile(r"^Select color #")).locator(".color_bubble_small")
    row = popover.locator('[class*="add_color_row"]').locator("xpath=preceding-sibling::div[1]")
    return row.locator(".color_bubble_small")


def _persisted_item(payload: dict, item_id: int) -> dict:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if item.get("id") == item_id:
                return item
    raise AssertionError(f"Элемент {item_id} отсутствует в presentation JSON")


def _persisted_users_colors(payload: dict) -> list[str]:
    colors = payload.get("usersColors")
    return list(colors) if isinstance(colors, list) else []


def _lower(colors: list[str]) -> list[str]:
    return [color.lower() for color in colors]


def _baseline_colors(api_client, token: str, presentation_id: int) -> list[str]:
    """Палитра до сценария: oracle сравнивает изменение состава, а не абсолютный список."""
    return _persisted_users_colors(get_presentation_json(api_client, token, presentation_id))


def _add_explicit_color(popover, hex_value: str) -> None:
    add_button = popover.get_by_role("button", name="Добавить цвет", exact=True)
    add_button.click(trial=True)
    add_button.click()
    hex_input = popover.locator('[class*="input_hex"] input')
    expect(hex_input).to_have_count(1, timeout=10_000)
    hex_input.click()
    hex_input.fill(hex_value.lstrip("#"))
    hex_input.press("Enter")
    choose = popover.get_by_text("Выбрать", exact=True)
    expect(choose).to_be_visible(timeout=10_000)
    choose.click()


@allure.feature("Editor palette")
@allure.story("смена системного цвета не добавляет цвет в палитру")
@pytest.mark.parametrize(("color_key", "tooltip", "persisted_value"), SYSTEM_COLOR_CASES)
def test_system_color_selection_applies_fill_without_palette_entry(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    palette_presentation: int,
    color_key: str,
    tooltip: str,
    persisted_value: str,
) -> None:
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    popover, failures, console = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert failures == [], f"5xx при открытии редактора: {failures}"

    expect(_user_color_bubbles(popover)).to_have_count(len(baseline), timeout=10_000)
    swatch = popover.get_by_role("radio", name=f"Select color {color_key}", exact=True)
    expect(swatch).to_have_count(1, timeout=10_000)
    swatch.click(trial=True)
    swatch.click()

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        palette_presentation,
        lambda payload: _persisted_item(payload, SHAPE_ITEM_ID).get("backgroundColor") == persisted_value,
        description=f"{color_key}: заливка фигуры применена",
    )
    assert _persisted_users_colors(saved) == baseline, "Выбор системного цвета изменил дополнительные цвета"

    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{SHAPE_ITEM_ID}"]')).to_have_count(
        1, timeout=10_000
    )
    reloaded = get_presentation_json(api_client, auth_token, palette_presentation)
    assert _persisted_users_colors(reloaded) == baseline, "После перезагрузки состав палитры изменился"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor palette")
@allure.story("явное добавление цвета без дублей")
def test_system_color_cancels_explicit_addition(
    authed_page: Page, ui_base_url: str, api_client, auth_token,
    palette_presentation: int,
) -> None:
    """Выбор системного цвета после «+» не записывает черновик нового цвета."""
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    panel, _, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    panel.get_by_role("button", name="Добавить цвет", exact=True).click()
    panel.locator('[class*="input_hex"] input').fill("123456")
    panel.get_by_role("radio", name="Select color accent3", exact=True).click()
    saved = wait_for_presentation_json(
        authed_page, api_client, auth_token, palette_presentation,
        lambda data: _persisted_item(data, SHAPE_ITEM_ID).get("backgroundColor") == "accent3",
        description="Системный цвет применён вместо черновика добавления",
    )
    assert _persisted_users_colors(saved) == baseline
    panel, _, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    expect(_user_color_bubbles(panel)).to_have_count(len(baseline))


@allure.feature("Editor palette")
@allure.story("явное добавление цвета без дублей")
def test_explicit_add_stores_single_duplicate_free_entry(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    palette_presentation: int,
) -> None:
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    expected_total = len(baseline) + 1
    popover, failures, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert failures == [], f"5xx при открытии редактора: {failures}"

    _add_explicit_color(popover, EXPLICIT_COLOR)

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        palette_presentation,
        lambda payload: len(_persisted_users_colors(payload)) == expected_total,
        description="явное добавление записало ровно один цвет",
    )
    assert [color.lower() for color in _persisted_users_colors(saved)] == [*_lower(baseline), EXPLICIT_COLOR]
    assert _persisted_item(saved, SHAPE_ITEM_ID).get("backgroundColor") == EXPLICIT_COLOR
    popover = _reopen_palette(authed_page)
    expect(_user_color_bubbles(popover)).to_have_count(expected_total, timeout=10_000)

    _add_explicit_color(popover, EXPLICIT_COLOR)
    authed_page.wait_for_timeout(1_000)
    repeated = get_presentation_json(api_client, auth_token, palette_presentation)
    assert len(_persisted_users_colors(repeated)) == expected_total, "Повторное добавление цвета создало дубликат"
    popover = _reopen_palette(authed_page)
    expect(_user_color_bubbles(popover)).to_have_count(expected_total, timeout=10_000)


@allure.feature("Editor palette")
@allure.story("совпадение с системным цветом не блокирует явное добавление")
@pytest.mark.parametrize("system_key", (
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "background2", "text2", "hlink", "folHlink",
))
def test_explicit_add_allows_value_equal_to_system_color(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    palette_presentation: int,
    system_key: str,
) -> None:
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    original = get_presentation_json(api_client, auth_token, palette_presentation)
    system_hex = original["colors"][system_key].lower()
    assert system_hex not in _lower(baseline), "Для явного добавления нужен ещё не добавленный цвет"
    popover, failures, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert failures == [], f"5xx при открытии редактора: {failures}"

    _add_explicit_color(popover, system_hex)
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        palette_presentation,
        lambda payload: len(_persisted_users_colors(payload)) == len(baseline) + 1,
        description=f"{system_key}: системный цвет добавлен явно",
    )
    added = [color.lower() for color in _persisted_users_colors(saved)]
    assert len(added) == len(baseline) + 1, "Явное добавление системного цвета не создало запись"
    assert added == [*_lower(baseline), system_hex]
    popover = _reopen_palette(authed_page)
    _add_explicit_color(popover, system_hex.upper())
    popover = _reopen_palette(authed_page)
    expect(_user_color_bubbles(popover)).to_have_count(len(baseline) + 1)
    _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    repeated = get_presentation_json(api_client, auth_token, palette_presentation)
    assert _lower(_persisted_users_colors(repeated)) == added
    assert _persisted_item(repeated, SHAPE_ITEM_ID).get("backgroundColor", "").lower() == system_hex


@allure.feature("Editor palette")
@allure.story("палитра и заливка переживают перезагрузку")
def test_palette_entry_and_fill_survive_reload(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    palette_presentation: int,
) -> None:
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    expected_total = len(baseline) + 1
    popover, failures, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert failures == [], f"5xx при открытии редактора: {failures}"

    _add_explicit_color(popover, EXPLICIT_COLOR)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        palette_presentation,
        lambda payload: len(_persisted_users_colors(payload)) == expected_total,
        description="цвет добавлен перед перезагрузкой",
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{SHAPE_ITEM_ID}"]')).to_have_count(
        1, timeout=10_000
    )
    reopened, _, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    expect(_user_color_bubbles(reopened)).to_have_count(expected_total, timeout=10_000)
    persisted = get_presentation_json(api_client, auth_token, palette_presentation)
    assert [color.lower() for color in _persisted_users_colors(persisted)] == [*_lower(baseline), EXPLICIT_COLOR]
    assert _persisted_item(persisted, SHAPE_ITEM_ID).get("backgroundColor") == EXPLICIT_COLOR


@allure.feature("Editor palette")
@allure.story("тултипы свотчей палитры соответствуют макету")
def test_palette_swatch_tooltips_match_figma(
    browser_name, browser_type_launch_args, browser_context_args,
    ui_base_url, api_client, auth_token, qa_owned_resources, qa_artifact_dir,
) -> None:
    """29024: два независимых документа на один авторизованный профиль браузера."""
    primary = [("background", "Цвет фона"), ("text", "Цвет текста")]
    cases = {
        "TC-01": primary,
        "TC-02": [("accent1", "Акцент 1"), ("background2", "Доп. цвет 1"),
                  (EXPLICIT_COLOR, "123456"), *primary],
    }

    documents = {}

    def check_case(case):
        directory = qa_artifact_dir / case
        directory.mkdir()
        facts = {"start": monotonic(), "labels": []}
        # Объекты sync Playwright нельзя передавать между потоками.
        with sync_playwright() as runtime, APIClient() as client:
            browser = getattr(runtime, browser_name).launch(**browser_type_launch_args)
            context = browser.new_context(**browser_context_args)
            page = context.new_page()
            try:
                login(page, ui_base_url)
                doc = create_ui_document(page, ui_base_url, client, auth_token,
                                         template_group="Мои шаблоны")
                documents[case] = doc
                facts["document"] = doc.id
                if case == "TC-02":
                    # «Цвет текста» среди свотчей фигуры не проверяет text caller.
                    page.set_viewport_size({"width": 1680, "height": 1050})
                    for theme, index in (("light", 0), ("dark", 1)):
                        page.goto(ui_base_url.rstrip("/") + "/dashboard/presentations",
                                  wait_until="domcontentloaded")
                        themes = page.get_by_role("banner").get_by_role("radio")
                        expect(themes).to_have_count(2)
                        if themes.nth(index).get_attribute("aria-checked") != "true":
                            themes.nth(index).click()
                        open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={doc.id}")
                        page.locator(f'#editorLayer #item_parent[data-id="{doc.text_id}"]').click()
                        toggle = page.get_by_role("menuitem", name="Toggle color", exact=True)
                        toggle.click()
                        add = page.get_by_role("button", name="Добавить цвет", exact=True)
                        _capture_add_control(add, directory, f"text-{theme}-opened")
                        add.hover()
                        _capture_add_control(add, directory, f"text-{theme}-hovered")
                        page.mouse.down()
                        try:
                            _capture_add_control(add, directory, f"text-{theme}-pressed")
                        finally:
                            page.mouse.up()
                        choose = page.get_by_role("button", name="Выбрать", exact=True)
                        expect(choose).to_be_visible()
                        _capture_add_control(add, directory, f"text-{theme}-adding")
                        add.click()
                        expect(choose).to_have_count(0)
                        add.click()
                        expect(choose).to_be_visible()
                        _capture_add_control(add, directory, f"text-{theme}-reopened")
                        page.locator('input:not([type="number"]):visible').fill(EXPLICIT_COLOR[1:])
                        choose.click()
                        expect(page.get_by_role("radio", name=f"Select color {EXPLICIT_COLOR}",
                                                exact=True)).to_have_count(1)
                        toggle.click()
                click_content_tool(page, "shape")
                click_first_shape_variant(page)
                place_pending_item_on_board(page)
                palette = _reopen_palette(page)
                if case == "TC-02":
                    _add_explicit_color(palette, EXPLICIT_COLOR)
                    expect(palette).to_be_hidden()
                    wait_for_presentation_json(
                        page, client, auth_token, doc.id,
                        lambda data: EXPLICIT_COLOR in _lower(_persisted_users_colors(data)),
                        description="Пользовательский цвет сохранён до наведения",
                    )
                    palette = _reopen_palette(page)
                    expect(palette.get_by_role("button", name=f"Select color {EXPLICIT_COLOR}", exact=True)).to_be_visible()
                for key, label in cases[case]:
                    # Между рядами выводим курсор из-под подсказки верхнего ряда.
                    if key in ("background2", EXPLICIT_COLOR):
                        page.mouse.move(5, 5)
                        expect(page.locator(".tooltip-box")).to_have_count(0)
                    swatch = palette.get_by_role("button", name=f"Select color {key}", exact=True)
                    swatch.hover()
                    tip = page.locator(".tooltip-box").filter(has_text=re.compile(rf"^{re.escape(label)}$"))
                    expect(tip).to_be_visible()
                    expect(tip).to_have_css("opacity", "1")
                    expect(tip).to_be_in_viewport(ratio=1)
                    # У кнопки заливки своя подсказка: важны пересечение и подпись свотча.
                    assert tip.evaluate("""tip => {
                        const a = tip.getBoundingClientRect()
                        return [...document.querySelectorAll('.tooltip-box')].every(other => {
                            if (other === tip || getComputedStyle(other).opacity === '0') return true
                            const b = other.getBoundingClientRect()
                            return a.bottom <= b.top || b.bottom <= a.top || a.right <= b.left || b.right <= a.left
                        })
                    }"""), f"Подсказка перекрыта: {label}"
                    assert tip.evaluate("t => t.scrollWidth <= t.clientWidth && t.scrollHeight <= t.clientHeight"), label
                    facts["labels"].append(tip.inner_text())
                    page.screenshot(path=directory / f"{key}.png")
                page.mouse.move(5, 5)
                expect(page.locator(".tooltip-box")).to_have_count(0)
                facts["left"] = True
            except Exception:
                page.screenshot(path=directory / "failure.png")
                raise
            finally:
                facts["end"] = monotonic()
                (directory / "steps.json").write_text(json.dumps(facts, ensure_ascii=False))
                context.close()
                browser.close()

    # Дедлайн очистки использует системный таймер основного потока.
    with ExitStack() as cleanup:
        with ThreadPoolExecutor(max_workers=1) as pool:
            runs = {case: pool.submit(check_case, case) for case in cases}
        for doc in documents.values():
            qa_owned_resources.created("presentation", doc.id)
            doc.client = api_client
            cleanup.callback(qa_owned_resources.cleanup, "presentation", doc.id,
                             lambda _, owned=doc: dispose_ui_document(owned))
        failures = [f"{case}: {run.exception()}" for case, run in runs.items() if run.exception()]
        assert not failures, "\n".join(failures)


def _capture_add_control(button, directory, state):
    """Проверить сам значок: видимость кнопки не исключает чёрный круг внутри."""
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    expect(button.locator("svg")).to_have_count(1)
    # Завершить CSS-переход до измерения, иначе сравниваются разные кадры.
    button.screenshot(path=str(directory / f"{state}.png"), animations="disabled")
    facts = button.evaluate("""button => {
        const svg = button.querySelector('svg');
        const path = svg.querySelector('path') || svg;
        const rgba = value => value.match(/[\\d.]+/g).map(Number);
        let background = [255, 255, 255];
        const parents = [];
        for (let e = svg; e; e = e.parentElement) parents.unshift(e);
        for (const e of parents) {
            const c = rgba(getComputedStyle(e).backgroundColor);
            const alpha = c.length === 4 ? c[3] : 1;
            background = background.map((v, i) => c[i] * alpha + v * (1 - alpha));
        }
        const style = getComputedStyle(path);
        const fill = rgba(style.fill);
        const alpha = (fill.length === 4 ? fill[3] : 1)
            * Number(style.opacity) * Number(getComputedStyle(svg).opacity);
        const foreground = background.map((v, i) => fill[i] * alpha + v * (1 - alpha));
        const luminance = rgb => rgb.map(v => {
            v /= 255;
            return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
        }).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
        const a = luminance(foreground), b = luminance(background);
        const box = svg.getBoundingClientRect();
        return {width: box.width, height: box.height, fill: style.fill,
            background, contrast: (Math.max(a, b) + .05) / (Math.min(a, b) + .05)};
    }""")
    (directory / f"{state}.json").write_text(json.dumps(facts, ensure_ascii=False))
    assert 12 <= facts["width"] <= 24 and 12 <= facts["height"] <= 24, facts
    assert facts["contrast"] >= 3, f"Значок добавления сливается с фоном: {facts}"


@allure.feature("Editor palette")
@allure.story("полная палитра акцентов, дополнительных цветов и кнопок")
def test_palette_extended_swatch_tooltips(
    authed_page: Page,
    ui_base_url: str,
    palette_presentation: int,
    palette_directory: Path,
) -> None:
    popover, failures, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert failures == [], f"5xx при открытии редактора: {failures}"

    tooltip = authed_page.locator(".tooltip-box")
    for color_key, expected in (
        ("accent1", "Акцент 1"),
        ("accent2", "Акцент 2"),
        ("accent3", "Акцент 3"),
        ("accent4", "Акцент 4"),
        ("accent5", "Акцент 5"),
        ("accent6", "Акцент 6"),
        ("background2", "Доп. цвет 1"),
        ("text2", "Доп. цвет 2"),
        ("hlink", "Доп. цвет 3"),
        ("folHlink", "Доп. цвет 4"),
    ):
        swatch = popover.get_by_role("radio", name=f"Select color {color_key}", exact=True)
        swatch.hover()
        current = tooltip.filter(has_text=re.compile(rf"^{expected}$"))
        expect(current).to_have_count(1, timeout=10_000)
        # fade-out предыдущего тултипа даёт второй .tooltip-box: проверяем opacity
        # только у текущего, иначе strict mode violation.
        expect(current).to_have_css("opacity", "1", timeout=10_000)
        authed_page.screenshot(path=str(palette_directory / f"tooltip-{color_key}.png"), animations="disabled")
        authed_page.mouse.move(5, 5)
        expect(tooltip).to_have_count(0, timeout=10_000)

    for label in ("Добавить цвет", "Пипетка"):
        popover.get_by_role("button", name=label, exact=True).hover()
        current = tooltip.filter(has_text=re.compile(rf"^{label}$"))
        expect(current).to_have_count(1, timeout=10_000)
        # fade-out предыдущего тултипа даёт второй .tooltip-box: проверяем текущий.
        expect(current).to_have_css("opacity", "1", timeout=10_000)
        authed_page.screenshot(path=str(palette_directory / f"tooltip-{label}.png"), animations="disabled")
        authed_page.mouse.move(5, 5)
        expect(tooltip).to_have_count(0, timeout=10_000)
    # Для HEX-свотча и «Без цвета» тултипы не входят в требования карточки
    # (подписи положения касаются 12 системных цветов, обязательные тултипы —
    # «Заливка цветом»/«Граница» на плавающей панели над фигурой). Проверяем
    # только наличие элемента тултипа: у пользовательского цвета он есть в DOM,
    # но остаётся неотображаемым (opacity 0), у гаснущего предыдущего тултипа
    # в DOM бывает второй элемент — поэтому берём совпавшие по тексту.
    for label, screenshot in (("D6D6D6", "tooltip-hex.png"), ("Без цвета", "tooltip-no-color.png")):
        if label == "D6D6D6":
            _user_color_bubbles(popover).first.hover()
        else:
            popover.locator('[class*="shape_no_color_icon"]').hover()
        matched = tooltip.filter(has_text=re.compile(rf"^{re.escape(label)}$"))
        expect(matched.first).to_be_attached(timeout=10_000)
        authed_page.screenshot(path=str(palette_directory / screenshot), animations="disabled")


@allure.feature("Editor palette")
@allure.story("отмена изменения палитры сохраняет исходный цвет")
def test_settings_palette_cancel_preserves_saved_color(
    authed_page, ui_base_url, api_client, auth_token, palette_presentation,
):
    page = authed_page
    before = get_presentation_json(api_client, auth_token, palette_presentation)
    _open_style_settings(page, ui_base_url, palette_presentation)
    bubble, panel = _open_palette_row(page, "Акцент 1")
    original = bubble.evaluate("el => getComputedStyle(el).backgroundColor")
    panel.get_by_role("radio", name="Select color accent2", exact=True).click()
    expect(bubble).not_to_have_css("background-color", original)
    page.get_by_role("button", name="Отмена", exact=True).click()
    expect(bubble).to_have_css("background-color", original)
    page.get_by_role("button", name="Назад", exact=True).click()
    expect(page.locator(SETTINGS_PAGE)).to_have_count(0)
    _open_style_settings(page, ui_base_url, palette_presentation)
    expect(page.locator('.setting-page div[title="Акцент 1"] .color_bubble_big')).to_have_css("background-color", original)
    after = get_presentation_json(api_client, auth_token, palette_presentation)
    assert after["colors"] == before["colors"]
    assert after.get("usersColors") == before.get("usersColors")


SETTINGS_PAGE = ".setting-page"
SETTINGS_PANEL = '[class*="pannel_color_container"]'


def _open_palette_row(page: Page, row_title: str):
    bubble = page.locator(f'{SETTINGS_PAGE} div[title="{row_title}"] .color_bubble_big')
    expect(bubble).to_have_count(1, timeout=SLOW)
    bubble.click()
    panel = page.locator(SETTINGS_PANEL)
    expect(panel).to_have_count(1, timeout=SLOW)
    expect(panel.first.get_by_role("button", name="Выбрать", exact=True)).to_be_visible(timeout=SLOW)
    return bubble, panel.first


def _expect_panel_user_colors(panel, expected: int) -> None:
    expect(_user_color_bubbles(panel)).to_have_count(expected, timeout=SLOW)


def _expect_system_palette(panel, colors) -> None:
    """Независимый oracle: сохранённые HEX и согласованный порядок 12 пунктов."""
    radios = panel.locator('[role="radio"][aria-label^="Select color "]:not([aria-label^="Select color #"])')
    expected_keys = [key for key, _, _ in SYSTEM_COLOR_CASES]
    expect(radios).to_have_count(12, timeout=SLOW)
    assert radios.evaluate_all("els => els.map(el => el.getAttribute('aria-label'))") == [
        f"Select color {key}" for key in expected_keys
    ], "Состав или порядок системных цветов не соответствует настройкам палитры"
    for key in expected_keys:
        value = colors[key].lstrip("#")
        assert len(value) == 6, f"Нужен сохранённый HEX6 для {key}: {value}"
        red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
        bubble = panel.get_by_role("radio", name=f"Select color {key}", exact=True).locator(".color_bubble_small")
        expect(bubble).to_have_css("background-color", f"rgb({red}, {green}, {blue})", timeout=SLOW)


@allure.feature("Editor palette")
@allure.story("смена цвета строки палитры в настройках стиля не пополняет доп. цвета")
@pytest.mark.parametrize(
    ("row_title", "source_key", "key", "save_route"),
    [pytest.param(title, source, key, "back", id=f"row-{key}") for title, source, key in (
        ("Цвета фона", "accent3", "background"), ("Цвет текста", "accent3", "text"),
        ("Акцент 1", "accent2", "accent1"), ("Акцент 2", "accent3", "accent2"),
        ("Акцент 3", "accent2", "accent3"), ("Акцент 4", "accent2", "accent4"),
        ("Акцент 5", "accent2", "accent5"), ("Акцент 6", "accent2", "accent6"),
        ("Доп. цвет 1", "accent2", "background2"), ("Доп. цвет 2", "accent3", "text2"),
        ("Доп. цвет 3", "accent2", "hlink"), ("Доп. цвет 4", "accent2", "folHlink"),
    )] + [
        pytest.param("Акцент 1", "accent2", "accent1", "refresh", id="refresh-accent1"),
        pytest.param("Доп. цвет 1", "accent2", "background2", "refresh", id="refresh-background2"),
    ],
)
def test_settings_palette_row_applies_color_without_new_palette_entry(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token: str,
    palette_presentation: int,
    palette_directory: Path,
    row_title: str,
    source_key: str,
    key: str,
    save_route: str,
) -> None:
    """Реальный путь карточки: Настройки стиля → Цветовая палитра → строка цвета."""
    page = authed_page
    original = get_presentation_json(api_client, auth_token, palette_presentation)
    baseline = _lower(_persisted_users_colors(original))
    failures, console = _open_style_settings(page, ui_base_url, palette_presentation)

    bubble, panel = _open_palette_row(page, row_title)
    _expect_system_palette(panel, original["colors"])
    before = bubble.evaluate("el => getComputedStyle(el).backgroundColor")
    _expect_panel_user_colors(panel, len(baseline))

    source = panel.get_by_role("radio", name=f"Select color {source_key}", exact=True)
    value = original["colors"][source_key].lstrip("#")
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    expected = f"rgb({red}, {green}, {blue})"
    expect(source).to_be_visible(timeout=SLOW)
    source.click()
    expect(page.locator(SETTINGS_PANEL)).to_have_count(0, timeout=SLOW)
    expect(bubble).to_have_css("background-color", expected, timeout=SLOW)
    applied = bubble.evaluate("el => getComputedStyle(el).backgroundColor")
    assert applied != before

    _, panel_again = _open_palette_row(page, row_title)
    changed_colors = {**original["colors"], key: original["colors"][source_key]}
    _expect_system_palette(panel_again, changed_colors)
    _expect_panel_user_colors(panel_again, len(baseline))
    back = page.locator(".backlayer_pannel_color")
    if back.count():
        back.first.click(position={"x": 10, "y": 10})

    persisted = _lower(_persisted_users_colors(get_presentation_json(api_client, auth_token, palette_presentation)))
    assert persisted == baseline, f"Палитра дополнительных цветов изменилась: {persisted} != {baseline}"

    # Завершаем пользовательский цикл: сохранение настроек, возврат в редактор,
    # независимое чтение документа и повторное открытие страницы настроек.
    expected_hex = original["colors"][source_key].lower()
    _confirm(page, "changed", palette_directory)
    if save_route == "refresh":
        # «Сохранить» обещает сохранность и при обновлении текущей страницы.
        # Не выполняем «Назад»: это другой пользовательский маршрут.
        page.screenshot(path=str(palette_directory / "before-reload.png"), animations="disabled")
        page.reload(wait_until="domcontentloaded")
        _open_style_settings(page, ui_base_url, palette_presentation)
        page.screenshot(path=str(palette_directory / "after-reload.png"), animations="disabled")
        expect(page.locator(f'{SETTINGS_PAGE} div[title="{row_title}"] .color_bubble_big')).to_have_css(
            "background-color", expected, timeout=SLOW,
        )
        saved = wait_for_presentation_json(
            page, api_client, auth_token, palette_presentation,
            lambda payload: payload.get("colors", {}).get(key, "").lower() == expected_hex,
            description=f"Сохранение строки {row_title} после reload", timeout_ms=SAVE_WAIT_MS,
        )
        assert _lower(_persisted_users_colors(saved)) == baseline
        return
    _back(page, palette_presentation)
    saved = wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation,
        lambda payload: payload.get("colors", {}).get(key, "").lower() == expected_hex,
        description=f"Сохранение строки {row_title} после возврата в редактор",
    )
    assert _lower(_persisted_users_colors(saved)) == baseline
    _open_style_settings(page, ui_base_url, palette_presentation)
    expect(page.locator(f'{SETTINGS_PAGE} div[title="{row_title}"] .color_bubble_big')).to_have_css(
        "background-color", expected, timeout=SLOW,
    )


@allure.feature("Editor palette")
@allure.story("ограниченная палитра сохраняет последние четыре цвета без дублей HEX")
def test_palette_capacity_and_short_hex_duplicate(
    authed_page: Page, ui_base_url: str, api_client, auth_token, palette_presentation: int,
) -> None:
    page = authed_page
    # Фиксируем только результат операции, без токенов и содержимого документа.
    def observe_save(response):
        if "/api/rest_presentation" not in response.url or response.request.method != "POST":
            return
        request_data = response.request.post_data_json or {}
        if request_data.get("mode") != "set":
            return
        try:
            result = response.json()
            success = result.get("success") if isinstance(result, dict) else None
        except Exception:
            success = "не-JSON"
        print(f"Сохранение презентации: HTTP {response.status}, success={success}", flush=True)

    page.on("response", observe_save)
    expected = _lower(_baseline_colors(api_client, auth_token, palette_presentation))
    panel, _, _ = _open_shape_popover(page, ui_base_url, palette_presentation)
    for color in ("#aabbcc", "#123456", "#234567", "#345678", "#456789"):
        _add_explicit_color(panel, color)
        expected = [*expected, color][-4:]
        print(f"Добавлен {color}; ожидаемая палитра {expected}", flush=True)
        panel = _reopen_palette(page)
        expect(_user_color_bubbles(panel)).to_have_count(len(expected), timeout=SLOW)
        print("Цвета UI:", _user_color_bubbles(panel).evaluate_all("els => els.map(el => getComputedStyle(el).backgroundColor)"), flush=True)
        print("Цвета сервера:", _persisted_users_colors(get_presentation_json(api_client, auth_token, palette_presentation)), flush=True)
        saved = wait_for_presentation_json(
            page, api_client, auth_token, palette_presentation,
            lambda payload: _lower(_persisted_users_colors(payload)) == expected,
            description=f"Палитра после добавления {color}",
        )
        assert _persisted_item(saved, SHAPE_ITEM_ID)["backgroundColor"].lower() == color
        panel = _reopen_palette(page)
        expect(_user_color_bubbles(panel)).to_have_count(len(expected), timeout=SLOW)
    # Возвращаем ABC в палитру и пробуем тот же цвет в короткой верхнерегистровой записи.
    _add_explicit_color(panel, "#aabbcc")
    expected = [*expected, "#aabbcc"][-4:]
    wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation,
        lambda payload: _lower(_persisted_users_colors(payload)) == expected,
        description="Подготовлен цвет AABBCC для проверки короткой записи",
    )
    _add_explicit_color(_reopen_palette(page), "#ABC")
    panel = _reopen_palette(page)
    expect(_user_color_bubbles(panel)).to_have_count(4, timeout=SLOW)
    page.reload(wait_until="domcontentloaded")
    panel, _, _ = _open_shape_popover(page, ui_base_url, palette_presentation)
    expect(_user_color_bubbles(panel)).to_have_count(4, timeout=SLOW)
    assert _lower(_persisted_users_colors(get_presentation_json(api_client, auth_token, palette_presentation))) == expected


@allure.feature("Editor palette")
@allure.story("настройки цвета фигуры и границы сохраняются без пополнения палитры")
@pytest.mark.parametrize("save_route", ("back", "refresh"))
@pytest.mark.parametrize("section", ("Цвет фигуры", "Цвет границы фигуры"))
def test_global_shape_color_survives_save_and_reload(
    authed_page: Page, ui_base_url: str, api_client, auth_token, palette_presentation: int, section: str,
    save_route: str, palette_directory: Path,
) -> None:
    page = authed_page
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    _open_style_settings(page, ui_base_url, palette_presentation)
    selector = f'{SETTINGS_PAGE} div[title="{section}"] div[title="Цвет"] .color_bubble_big'
    bubble = page.locator(selector)
    bubble.click()
    panel = page.locator(SETTINGS_PANEL)
    source = panel.get_by_role("radio", name="Select color accent3", exact=True)
    expected = source.locator(".color_bubble_small").evaluate("el => getComputedStyle(el).backgroundColor")
    source.click()
    expect(bubble).to_have_css("background-color", expected, timeout=SLOW)
    _confirm(page, "changed", palette_directory)

    def stored_color(payload):
        shape = payload.get("shape", {})
        return shape.get("shapeBackgroundColor") if section == "Цвет фигуры" else shape.get("shapeStroke", {}).get("color")

    if save_route == "refresh":
        # AC9 проверяет пользовательский результат после reload, а не успешность
        # скрытого серверного precondition до выполнения самого reload.
        page.screenshot(path=str(palette_directory / "before-reload.png"), animations="disabled")
        page.reload(wait_until="domcontentloaded")
        _open_style_settings(page, ui_base_url, palette_presentation)
        page.screenshot(path=str(palette_directory / "after-reload.png"), animations="disabled")
        expect(page.locator(selector)).to_have_css("background-color", expected, timeout=SLOW)
        saved = wait_for_presentation_json(
            page, api_client, auth_token, palette_presentation,
            lambda payload: stored_color(payload) == "accent3",
            description=f"{section}: сохранение после reload", timeout_ms=SAVE_WAIT_MS,
        )
        assert _persisted_users_colors(saved) == baseline
        return
    _back(page, palette_presentation)

    saved = wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation,
        lambda payload: stored_color(payload) == "accent3",
        description=f"{section}: запись настройки на сервер", timeout_ms=60_000,
    )
    assert _persisted_users_colors(saved) == baseline
    _open_style_settings(page, ui_base_url, palette_presentation)
    expect(page.locator(selector)).to_have_css("background-color", expected, timeout=SLOW)


@allure.feature("Editor palette")
@allure.story("явное и неявное применение HEX в настройках стиля")
@pytest.mark.parametrize("explicit", (False, True), ids=("without-add", "with-add"))
@pytest.mark.parametrize("context", ("Акцент 1", "Цвет фигуры", "Цвет границы фигуры"))
def test_settings_hex_addition_requires_explicit_action(
    authed_page: Page, ui_base_url: str, api_client, auth_token,
    palette_presentation: int, context: str, explicit: bool, palette_directory: Path,
) -> None:
    """3.2/AC8: применение HEX не равно явному пополнению usersColors."""
    page = authed_page
    baseline = _lower(_baseline_colors(api_client, auth_token, palette_presentation))
    _open_style_settings(page, ui_base_url, palette_presentation)
    selector = f'{SETTINGS_PAGE} div[title="{context}"]'
    if context != "Акцент 1":
        selector += ' div[title="Цвет"]'
    bubble = page.locator(selector + ' .color_bubble_big')
    bubble.click()
    panel = page.locator(SETTINGS_PANEL)
    expect(panel).to_have_count(1)
    if explicit:
        # be4d84cc: «Добавить цвет» — явный toggle (setIsColorPeaker(nextAdding)),
        # первое нажатие открывает HEX-пикер. Pre-collapse-шаг legacy-кандидата
        # невыполним: SET-семантика не даёт закрыть пикер первым нажатием.
        _add_explicit_color(panel, EXPLICIT_COLOR)
    else:
        # be4d84cc (ColorPickerPanel.jsx:23,157,177): пикер открыт по умолчанию
        # (showPickerInitially=true), поле HEX доступно и без явного «[+]».
        # setUserColor при requireExplicitColorAddition=true и isAddingColor=false
        # НЕ вызывает addUserColor, но применяет цвет через callback → AC3:
        # цвет применяется, пользовательский ряд не пополняется.
        field = panel.locator('[class*="input_hex"] input')
        expect(field).to_be_visible()
        field.fill(EXPLICIT_COLOR.lstrip("#"))
        field.press("Enter")
        panel.get_by_role("button", name="Выбрать", exact=True).click()
    expect(bubble).to_have_css("background-color", "rgb(18, 52, 86)", timeout=SLOW)
    backlayer = page.locator(".backlayer_pannel_color")
    if backlayer.count():
        backlayer.click(position={"x": 10, "y": 10})
    _confirm(page, "changed", palette_directory)
    _back(page, palette_presentation)

    def applied(payload):
        if context == "Акцент 1":
            value = payload.get("colors", {}).get("accent1")
        elif context == "Цвет фигуры":
            value = payload.get("shape", {}).get("shapeBackgroundColor")
        else:
            value = payload.get("shape", {}).get("shapeStroke", {}).get("color")
        return str(value).lower() == EXPLICIT_COLOR

    saved = wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation, applied,
        description=f"{context}: HEX применён и сохранён", timeout_ms=SAVE_WAIT_MS,
    )
    expected = [*baseline, EXPLICIT_COLOR] if explicit else baseline
    print(f"{context}; явное={explicit}; usersColors={saved.get('usersColors')}", flush=True)
    _open_style_settings(page, ui_base_url, palette_presentation)
    expect(page.locator(selector + ' .color_bubble_big')).to_have_css("background-color", "rgb(18, 52, 86)")
    page.locator(selector + ' .color_bubble_big').click()
    page.screenshot(path=str(palette_directory / "settings-hex-palette.png"), animations="disabled")
    assert _lower(_persisted_users_colors(saved)) == expected
    _expect_panel_user_colors(page.locator(SETTINGS_PANEL), len(expected))


@allure.feature("Editor palette")
@allure.story("HEX в поле цвета фигуры не пополняет пользовательскую палитру")
def test_settings_shape_hex_applies_without_palette_entry(
    authed_page: Page, ui_base_url: str, api_client, auth_token,
    palette_presentation: int, palette_directory: Path,
) -> None:
    """AC3/AC4: HEX без «[+]» применяется к фигуре, но usersColors не пополняется.

    Маршрут карточки (шаги 4–8): «Настройки» → «Настройки стиля» → «Цвет фигуры» →
    всегда доступное поле HEX (PickColor.tsx:38 → HexColorTextInput). Значение уходит
    в цвет напрямую, без GlobalSettingsStore.addUserColor, поэтому новая запись
    в пользовательском ряду не появляется.
    """
    page = authed_page
    baseline = _lower(_baseline_colors(api_client, auth_token, palette_presentation))
    _open_style_settings(page, ui_base_url, palette_presentation)
    section = f'{SETTINGS_PAGE} div[title="Цвет фигуры"] div[title="Цвет"]'
    hex_input = page.locator(section + ' input[type="text"]')
    expect(hex_input).to_have_count(1)
    hex_input.fill(EXPLICIT_COLOR.lstrip("#"))
    bubble = page.locator(section + ' .color_bubble_big')
    expect(bubble).to_have_css("background-color", "rgb(18, 52, 86)", timeout=SLOW)
    _confirm(page, "changed", palette_directory)
    _back(page, palette_presentation)

    def applied(payload):
        return str(payload.get("shape", {}).get("shapeBackgroundColor")).lower() == EXPLICIT_COLOR

    saved = wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation, applied,
        description="Цвет фигуры: HEX применён и сохранён",
    )
    print(f"Цвет фигуры; HEX без [+]; usersColors={saved.get('usersColors')}", flush=True)
    assert _lower(_persisted_users_colors(saved)) == baseline
    _open_style_settings(page, ui_base_url, palette_presentation)
    expect(page.locator(section + ' .color_bubble_big')).to_have_css("background-color", "rgb(18, 52, 86)")
    page.screenshot(path=str(palette_directory / "settings-shape-hex.png"), animations="disabled")


@pytest.mark.parametrize("border,label", [(False, "Заливка цветом"), (True, "Граница")])
def test_shape_toolbar_color_tooltips_match_design(authed_page, ui_base_url, palette_presentation, border, label, palette_directory: Path):
    """Figma Tooltip 1–2: подсказка у кнопки заливки/границы доступна при наведении."""
    page = authed_page
    _open_shape_popover(page, ui_base_url, palette_presentation)
    page.get_by_role("radio", name="Select color accent1", exact=True).click()
    expect(page.locator(POPOVER)).to_have_count(0)
    page.mouse.move(5, 5)
    selector = ('#editContent:has(> [class*="border_color_center_space"]) .color_bubble_small'
                if border else '#editContent:not(:has([class*="border_color_center_space"])) .color_bubble_small')
    trigger = page.locator(selector)
    expect(trigger).to_be_visible()
    trigger.hover()
    print("TOOLTIP", label, "native titles", trigger.evaluate("el => { const a=[]; for(let p=el;p;p=p.parentElement) if(p.title) a.push(p.title); return a; }"))
    print("SYSTEM_SWATCHES", page.get_by_role("radio").evaluate_all("els => els.map(e=>e.getAttribute('aria-label'))"))
    # Тултип контрола намеренно гасится кликом по нему (ColorTooltip dismissed,
    # восстановление onMouseLeave): первый hover после выбора цвета не показывает
    # подсказку — делаем полный цикл «уход-возврат» и проверяем восстановление.
    page.mouse.move(5, 5)
    page.wait_for_timeout(300)
    trigger.hover()
    try:
        expect(page.locator(".tooltip-box").filter(has_text=label)).to_be_visible(timeout=3000)
    finally:
        page.screenshot(path=str(palette_directory / "toolbar-tooltip.png"), animations="disabled")


@allure.feature("Editor palette")
@allure.story("сохранённые палитра и стили не меняются при выборе цвета фигуры")
def test_saved_palette_and_style_remain_compatible(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token: str,
    palette_presentation: int,
    palette_directory: Path,
) -> None:
    """Существующие данные документа читаются и переживают целевое редактирование."""
    before = get_presentation_json(api_client, auth_token, palette_presentation)
    protected = {key: before.get(key) for key in ("colors", "fonts", "shape", "usersColors")}
    assert len(protected["colors"]) >= 12
    assert protected["fonts"], "Исходный документ должен содержать сохранённые стили"
    panel, failures, console = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    assert_editor_health(authed_page, failures, console)
    expect(_user_color_bubbles(panel)).to_have_count(len(protected["usersColors"]), timeout=SLOW)
    panel.get_by_role("radio", name="Select color accent3", exact=True).click()
    saved = wait_for_presentation_json(
        authed_page, api_client, auth_token, palette_presentation,
        lambda payload: _persisted_item(payload, SHAPE_ITEM_ID).get("backgroundColor") == "accent3",
        description="выбор цвета сохранён без изменения палитры и стилей",
    )
    (palette_directory / "style-readback.json").write_text(json.dumps({
        "before": protected,
        "after": {key: saved.get(key) for key in protected},
    }, ensure_ascii=False, indent=2))
    assert {key: saved.get(key) for key in protected} == protected
    _open_style_settings(authed_page, ui_base_url, palette_presentation)
    authed_page.locator(SETTINGS_PAGE).get_by_role("button", name="Назад", exact=True).click()
    expect(authed_page.locator(SETTINGS_PAGE)).to_have_count(0, timeout=SLOW)
    reopened, _, _ = _open_shape_popover(authed_page, ui_base_url, palette_presentation)
    expect(_user_color_bubbles(reopened)).to_have_count(len(protected["usersColors"]), timeout=SLOW)
    actual = get_presentation_json(api_client, auth_token, palette_presentation)
    assert {key: actual.get(key) for key in protected} == protected
    assert _persisted_item(actual, SHAPE_ITEM_ID)["backgroundColor"] == "accent3"


def _assert_compact_grid(panel, expected_labels, evidence_path):
    grid = panel.get_by_role("radiogroup", name="Цвета", exact=True)
    expect(grid).to_be_visible(timeout=SLOW)
    radios = grid.get_by_role("radio")
    expect(radios).to_have_count(len(expected_labels), timeout=SLOW)
    points = []
    for radio in radios.all():
        expect(radio).to_be_visible()
        rect = radio.bounding_box()
        assert rect is not None
        points.append({
            "label": radio.get_attribute("aria-label"),
            "x": round(rect["x"] + rect["width"] / 2, 2),
            "y": round(rect["y"] + rect["height"] / 2, 2),
        })
    evidence_path.with_suffix(".json").write_text(json.dumps(points, ensure_ascii=False, indent=2))
    grid.screenshot(path=str(evidence_path.with_suffix(".png")), animations="disabled")
    assert [point["label"].casefold() for point in points] == [
        label.casefold() for label in expected_labels
    ]
    first_row = points[:6]
    assert all(a["x"] < b["x"] for a, b in zip(first_row, first_row[1:]))
    for index, point in enumerate(points):
        row, column = divmod(index, 6)
        assert abs(point["x"] - first_row[column]["x"]) <= 2, (index, points)
        assert abs(point["y"] - points[row * 6]["y"]) <= 2, (index, points)
        if row:
            assert point["y"] > points[(row - 1) * 6]["y"], (index, points)


@pytest.mark.parametrize(
    ("entry", "user_count"),
    [
        pytest.param("fill", 0, id="fill-empty"),
        pytest.param("fill", 1, id="fill-one"),
        pytest.param("fill", 4, id="fill-limit"),
        pytest.param("border", 1, id="border-one"),
        pytest.param("style", 4, id="style-limit"),
    ],
)
def test_palette_colors_pack_into_visible_rows(
    authed_page, ui_base_url, api_client, auth_token, palette_presentation,
    palette_directory, entry, user_count,
):
    """Свотчи занимают все ячейки по порядку, включая границы строк и групп."""
    page = authed_page
    baseline = ["#123456", "#345678", "#56789A", "#789ABC"][:user_count]
    document = get_presentation_json(api_client, auth_token, palette_presentation)
    document["usersColors"] = baseline
    set_presentation_json(api_client, auth_token, palette_presentation, document)
    if entry == "style":
        _open_style_settings(page, ui_base_url, palette_presentation)
        _, panel = _open_palette_row(page, "Акцент 1")
    else:
        panel, _, _ = _open_shape_popover(page, ui_base_url, palette_presentation)
        if entry == "border":
            panel.get_by_role("radio", name="Select color accent1", exact=True).click()
            page.locator('#editContent:has(> [class*="border_color_center_space"]) .color_bubble_small').click()
            panel = page.locator(POPOVER)
    system = [f"Select color {key}" for key, _, _ in SYSTEM_COLOR_CASES]
    prefix = ["Без цвета"] if entry == "fill" else []
    labels = prefix + system + [f"Select color {color}" for color in baseline]
    _assert_compact_grid(panel, labels, palette_directory / f"grid-{entry}")


def test_palette_gradient_switch_and_no_fill(
    authed_page, ui_base_url, api_client, auth_token, palette_presentation,
):
    """После возврата из градиента доступны сетка, пипетка и прозрачная заливка."""
    page = authed_page
    panel, _, _ = _open_shape_popover(page, ui_base_url, palette_presentation)
    panel.get_by_role("button", name="Градиент", exact=True).click()
    expect(panel.locator('[class*="shape_gradient_panel"]')).to_be_visible()
    panel.get_by_role("button", name="Цвет", exact=True).click()
    expect(panel.get_by_role("button", name="Пипетка", exact=True)).to_be_enabled()
    panel.get_by_role("radio", name="Без цвета", exact=True).click()
    wait_for_presentation_json(
        page, api_client, auth_token, palette_presentation,
        lambda payload: _persisted_item(payload, SHAPE_ITEM_ID).get("backgroundColor") == "transparent",
        description="Применение «Без цвета» после переключения вкладок",
    )


def test_side_panel_fill_and_border_use_compact_palette(
    authed_page, ui_base_url, api_client, auth_token, palette_presentation, palette_directory,
):
    """Палитры боковой панели сохраняют порядок и заполняют общую сетку."""
    page = authed_page
    baseline = _baseline_colors(api_client, auth_token, palette_presentation)
    popover, _, _ = _open_shape_popover(page, ui_base_url, palette_presentation)
    popover.get_by_role("radio", name="Select color accent3", exact=True).click()
    expect(popover).to_have_count(0)
    page.locator('[class*="right_button"]:visible').first.click()
    sidebar = page.locator(".dropdown-side-menu:visible")
    bubbles = sidebar.locator('[title="Цвет"] .color_bubble_big:visible')
    expect(bubbles).to_have_count(2, timeout=SLOW)
    system = [f"Select color {key}" for key, _, _ in SYSTEM_COLOR_CASES]
    labels = system + [f"Select color {color}" for color in baseline]
    panel = page.locator(SETTINGS_PANEL)
    bubbles.nth(0).click()
    _assert_compact_grid(panel, ["Без цвета", *labels], palette_directory / "grid-side-fill")
    panel.get_by_role("radio", name="Select color accent4", exact=True).click()
    expect(panel).to_have_count(0, timeout=SLOW)
    bubbles.nth(1).click()
    _assert_compact_grid(panel, labels, palette_directory / "grid-side-border")
    panel.get_by_role("radio", name="Select color folHlink", exact=True).click()
    expect(panel).to_have_count(0, timeout=SLOW)
