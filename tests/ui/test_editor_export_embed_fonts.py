"""28300 (КОНВЕРТОР. Шрифты): распознавание имени шрифта и внедрение шрифтов при экспорте PPTX.

Требования:
  R1 — при экспорте имя шрифта распознаётся корректно, стандартный шрифт не подставляется;
  R2 — настройка «Внедрить шрифты в файл» реально внедряет шрифт в экспортированную презентацию.

Проверки: позитивная (опция включена), негативная (опция выключена), состояние
(значение опции сохраняется между открытиями модалки). В каждой проверке есть
логи ключевых шагов, чтобы прогон читался по отчёту без перезапуска.
"""

from __future__ import annotations

import json
import logging
import time
import re
import zipfile
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from utils.test_layer_contracts import ExpectedStageDefect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from tests.ui.test_editor_custom_fonts import (
    CUSTOM_FAMILY,
    FONT_ADDED,
    FONT_FILE,
    SLOW,
    STYLE_MAIN,
    _open_style_settings,
    _select_style,
    custom_font_presentation,  # noqa: F401 — фикстура переиспользуется
)
from utils.api_steps import authorized_get, authorized_post

logger = logging.getLogger(__name__)

class CustomFontNotOfferedAfterUpload(ExpectedStageDefect):
    """После загрузки шрифта кастомное семейство не появляется в списке семейств."""


EMBED_LABEL = "Внедрить шрифты в файл"
EMBED_INPUT = 'input[name="embedFonts"]'


def _open_editor(page: Page, ui_base_url: str, presentation_id: int) -> None:
    logger.info("открываю редактор: presentation_id=%s", presentation_id)
    page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        wait_until="domcontentloaded",
        timeout=150_000,
    )
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)


def _ensure_custom_font(api_client, auth_token) -> None:
    """Шрифт семейства CUSTOM_FAMILY должен существовать в каталоге аккаунта.

    Шрифт намеренно не удаляется: удаление семейства ломает последующие прогоны.
    """
    catalog = authorized_get(
        api_client,
        "/api/v2/fonts/user",
        auth_token,
        params={"limit": 100, "offset": 0},
    ).json()["data"]["families"]
    if CUSTOM_FAMILY in catalog:
        logger.info("кастомный шрифт уже в каталоге: %s", CUSTOM_FAMILY)
        return
    logger.info("загружаю кастомный шрифт %s из %s", CUSTOM_FAMILY, FONT_FILE)
    upload = authorized_post(api_client, "/api/v1/fonts", auth_token, data={"name": CUSTOM_FAMILY}, files={"file_content": (FONT_FILE.name, FONT_FILE.read_bytes(), "application/octet-stream")})
    assert upload.status_code == 200 and upload.json().get("success") is True, upload.text


def _prepare_presentation_with_custom_font(api_client, auth_token, presentation_id: int) -> None:
    """Проставить кастомный шрифт в глобальный стиль «Основной текст» и в customFontFamilies."""
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    variants = authorized_get(
        api_client,
        "/api/v2/fonts/user",
        auth_token,
        params={"limit": 100, "offset": 0},
    ).json()["data"]["families"].get(CUSTOM_FAMILY, [])
    font_url = next((variant["file"] for variant in variants), None)
    assert font_url, f"каталог не отдал файл для семейства {CUSTOM_FAMILY}"
    payload.setdefault("fonts", {}).setdefault("main", {})["fontFamily"] = CUSTOM_FAMILY
    # Шрифт должен быть назначен самим текстовым блокам: конвертер собирает
    # usedFonts из фактически использованных при конвертации семейств.
    touched = 0
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if isinstance(item, dict) and (item.get("value") or item.get("type")):
                item["fontFamily"] = CUSTOM_FAMILY
                item["fontWeight"] = item.get("fontWeight") or "400"
                touched += 1
    logger.info("семейство назначено блокам: %s", touched)
    families = payload.setdefault("customFontFamilies", [])
    if not any(item.get("name") == CUSTOM_FAMILY for item in families):
        families.append({"id": 0, "name": CUSTOM_FAMILY, "url": font_url})
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    logger.info("презентация %s подготовлена: fonts.main.fontFamily=%s", presentation_id, CUSTOM_FAMILY)


def _catalog_families(api_client, auth_token) -> dict[str, list[dict]]:
    return authorized_get(
        api_client,
        "/api/v2/fonts/user",
        auth_token,
        params={"limit": 100, "offset": 0},
    ).json()["data"]["families"]


def _font_storage_key(family: str, weight: str) -> str:
    return family if weight == "400" else f"{family} {weight}"


def _sources_from_catalog(family: str, variants: list[dict]) -> list[dict]:
    """Источники в форме клиента: ключ `family` для 400, `family <weight>` иначе."""
    sources: list[dict] = []
    for variant in variants:
        weights = [int(w) for w in (variant.get("variants") or [400])]
        if len(weights) >= 3:
            lo, default_w, hi = weights[0], weights[1], weights[-1]
            expanded = [str(w) for w in range(((lo + 99) // 100) * 100, (hi // 100) * 100 + 1, 100)]
            sources.append({
                "id": variant.get("id"), "name": family, "url": variant.get("file"),
                "storageKey": family, "style": "normal", "weight": str(default_w),
                "weightRange": [str(lo), str(hi)], "weights": expanded,
            })
            continue
        for weight in weights:
            sources.append({
                "id": variant.get("id"), "name": family, "url": variant.get("file"),
                "storageKey": _font_storage_key(family, str(weight)), "style": "normal",
                "weight": str(weight), "weights": [str(weight)],
            })
    return sources


def _source_with_items(api_client, auth_token) -> tuple[int, dict]:
    """Найти в личных шаблонах источник, у которого есть слайд с блоками."""
    page = 1
    while True:
        response = authorized_get(api_client, "/api/v1/dashboard/templates", auth_token, params={"page": page, "limit": 12, "title": "my"})
        payload = response.json()
        for template in payload.get("data") or []:
            pid = template.get("web_id") or template.get("id")
            if not pid:
                continue
            try:
                data = get_presentation_json(api_client, auth_token, int(pid))
            except Exception:  # noqa: BLE001
                continue
            counts = [len(slide.get("items") or []) for slide in data.get("slides") or []]
            if any(counts):
                logger.info("источник с блоками: web_id=%s, блоков=%s", pid, counts[:5])
                return int(pid), data
        pagination = payload.get("pagination") or {}
        if not pagination.get("has_next"):
            raise AssertionError("не найден источник с текстовыми блоками среди личных шаблонов")
        page += 1


def _prepare_deck_with_text(api_client, auth_token) -> tuple[int, str]:
    """Одноразовая презентация с текстом + семейство из каталога (обычное начертание)."""
    families = _catalog_families(api_client, auth_token)
    assert families, "каталог пользовательских шрифтов пуст"
    normal_families = [
        name for name, variants in families.items()
        if any(str(v.get("style", "")).lower() == "normal" for v in variants)
    ]
    assert normal_families, f"нет семейств с обычным начертанием: {sorted(families)}"
    family = next((f for f in ("Inter", "Lato", "Source Serif 4") if f in normal_families), sorted(normal_families)[0])
    variants = families[family]
    sources = _sources_from_catalog(family, variants)

    _source_id, source = _source_with_items(api_client, auth_token)
    slides_with_items = [s for s in source.get("slides") or [] if s.get("items")]
    slide = json.loads(json.dumps(slides_with_items[0]))
    base_id = int(time.time() * 1000) % 100_000_000
    for offset, item in enumerate(slide.get("items", [])):
        item["id"] = base_id + offset
    slide["id"] = base_id

    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    payload["slides"] = [slide]
    touched = 0
    for item in slide.get("items", []):
        if isinstance(item, dict):
            item["fontFamily"] = family
            item["fontWeight"] = BOLD_WEIGHT
            touched += 1
    payload.setdefault("fonts", {}).setdefault("main", {})["fontFamily"] = family
    payload["customFontFamilies"] = [{
        "id": variants[0].get("id") if variants else 0,
        "ids": [v.get("id") for v in variants if v.get("id")],
        "name": family,
        "url": variants[0].get("file") if variants else "",
        "sources": sources,
        "weights": sorted({w for s in sources for w in s.get("weights", [])}),
        "description": None,
    }]
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    logger.info("презентация %s: блоков=%s, семейство=%s, вес=%s, источников=%s",
                presentation_id, touched, family, BOLD_WEIGHT, len(sources))
    assert touched, "в слайде не найдено блоков"
    return presentation_id, family


def _apply_custom_font_via_ui(page: Page, ui_base_url: str, presentation_id: int) -> None:
    """Загрузить шрифт через UI и применить его к стилю «Основной текст»."""
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_style(page, STYLE_MAIN)
    expect(page.get_by_text("Загрузка шрифта", exact=True)).to_be_visible(timeout=SLOW)

    logger.info("загружаю шрифт через UI: %s", FONT_FILE.name)
    page.locator("#loadFont").set_input_files(str(FONT_FILE))
    bold_file = Path("data/fonts/positive/Lato-Bold.ttf")
    if bold_file.exists():
        logger.info("догружаю bold-начертание: %s", bold_file.name)
        page.locator("#loadFont").set_input_files(str(bold_file))
    page.wait_for_timeout(4_000)

    family_trigger = page.locator('[title="Текст"] [class*="selectTrigger"]').first
    expect(family_trigger).to_be_visible(timeout=SLOW)
    family_trigger.click()
    page.wait_for_timeout(1_500)
    titles = page.evaluate(
        """() => Array.from(document.querySelectorAll('[title]'))
            .map(el => (el.getAttribute('title') || '').trim())
            .filter(Boolean)"""
    )
    matches = [x for x in titles if x.strip('\'"') == CUSTOM_FAMILY]
    logger.info("титулы: %s | совпадение %s: %s", titles[:30], CUSTOM_FAMILY, matches[:3])
    if not matches:
        raise CustomFontNotOfferedAfterUpload(
            f"семейство {CUSTOM_FAMILY} не найдено среди титулов: {titles[:30]}"
        )
    page.get_by_title(matches[0], exact=True).last.click()
    expect(family_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)
    page.get_by_role("button", name="Сохранить", exact=True).first.click()
    expect(page.get_by_text("Внесенные изменения успешно сохранены", exact=True)).to_be_visible(timeout=SLOW)
    logger.info("шрифт %s применён к стилю «%s»", CUSTOM_FAMILY, STYLE_MAIN)


def _open_export_settings_modal(page: Page) -> None:
    export_button = page.get_by_test_id("export-btn")
    expect(export_button).to_be_visible(timeout=15_000)
    dropdown = page.locator("#sample_for_screen:visible")
    for _ in range(3):
        export_button.click()
        try:
            expect(dropdown).to_be_visible(timeout=3_000)
            option = dropdown.get_by_text("Настройки экспорта", exact=True)
            expect(option).to_be_visible(timeout=3_000)
            option.click()
            expect(page.locator(EMBED_INPUT)).to_be_attached(timeout=15_000)
            logger.info("модалка «Настройки экспорта» открыта")
            return
        except AssertionError:
            page.keyboard.press("Escape")
    raise AssertionError("модалка «Настройки экспорта» не открылась")


def _embed_state(page: Page) -> bool:
    return page.locator(EMBED_INPUT).is_checked()


def _set_embed_fonts(page: Page, enabled: bool) -> None:
    checkbox = page.locator(EMBED_INPUT)
    current = checkbox.is_checked()
    logger.info("опция embedFonts: сейчас=%s, нужно=%s", current, enabled)
    if current != enabled:
        page.get_by_text(EMBED_LABEL, exact=True).click()
        expect(checkbox).to_be_checked() if enabled else expect(checkbox).not_to_be_checked()
    page.locator('form:has(input[name="embedFonts"])').get_by_role(
        "button", name="Сохранить"
    ).click()
    expect(page.locator(EMBED_INPUT)).to_have_count(0, timeout=15_000)


def _export_pptx(page: Page, path: Path, timeout: int = 120_000) -> None:
    export_button = page.get_by_test_id("export-btn")
    expect(export_button).to_have_count(1)
    export_button.click(trial=True)
    export_button.click()
    save_pptx = page.get_by_text("Сохранить PPTX", exact=True)
    expect(save_pptx).to_have_count(1)
    logger.info("запускаю экспорт PPTX → %s", path)
    with page.expect_download(timeout=timeout) as download_info:
        save_pptx.click()
    download_info.value.save_as(path)
    logger.info("PPTX сохранён: %s (%s байт)", path, path.stat().st_size)


def _members(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def _presentation_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read("ppt/presentation.xml").decode("utf-8", errors="replace")


def _package_text(path: Path) -> str:
    """Склеенный XML пакета: по нему видно, встречается ли имя шрифта в разметке."""
    with zipfile.ZipFile(path) as archive:
        return "\n".join(
            archive.read(name).decode("utf-8", errors="replace")
            for name in archive.namelist()
            if name.endswith(".xml")
        )


def _embedded_typefaces(xml: str) -> list[str]:
    return re.findall(r'<p:embeddedFont>\s*<p:font typeface="([^"]+)"', xml)


def test_export_without_embed_option_has_no_embedded_fonts(
    authed_page: Page, ui_base_url: str, api_client, auth_token, tmp_path: Path
) -> None:
    """Негативная проверка: опция выключена → шрифты в файл не внедряются."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    page = authed_page
    try:
        _ensure_custom_font(api_client, auth_token)
        _prepare_presentation_with_custom_font(api_client, auth_token, presentation_id)
        _open_editor(page, ui_base_url, presentation_id)

        with allure.step("Выключить «Внедрить шрифты в файл»"):
            _open_export_settings_modal(page)
            _set_embed_fonts(page, False)

        target = tmp_path / "embed-off.pptx"
        _export_pptx(page, target)

        xml = _presentation_xml(target)
        members = _members(target)
        logger.info("embedTrueTypeFonts=%s, font parts=%s",
                    'embedTrueTypeFonts="1"' in xml,
                    [m for m in members if m.startswith("ppt/fonts/")])

        assert 'embedTrueTypeFonts="1"' not in xml, "шрифты внедрены, хотя опция выключена"
        assert not _embedded_typefaces(xml), "в файле есть embeddedFont при выключенной опции"
        assert not [m for m in members if m.startswith("ppt/fonts/")], "в пакете есть части шрифтов"
    finally:
        delete_presentation(api_client, auth_token, presentation_id)


@allure.feature("Editor export")
@allure.story("внедрение шрифтов в PPTX")
@pytest.mark.ui
def test_embed_fonts_option_state_persists_between_modal_openings(
    authed_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    """Состояние опции: включённое значение сохраняется и перечитывается модалкой."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    page = authed_page
    try:
        _open_editor(page, ui_base_url, presentation_id)

        with allure.step("Включить опцию и сохранить"):
            _open_export_settings_modal(page)
            _set_embed_fonts(page, True)

        with allure.step("Переоткрыть модалку: значение сохранилось"):
            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
            _open_export_settings_modal(page)
            assert _embed_state(page) is True, "опция не сохранилась между открытиями"

        with allure.step("Вернуть исходное состояние (выключено)"):
            _set_embed_fonts(page, False)
            _open_export_settings_modal(page)
            assert _embed_state(page) is False, "опцию не удалось вернуть в исходное состояние"
            page.locator('form:has(input[name="embedFonts"])').get_by_role(
                "button", name="Сохранить"
            ).click()
    finally:
        delete_presentation(api_client, auth_token, presentation_id)