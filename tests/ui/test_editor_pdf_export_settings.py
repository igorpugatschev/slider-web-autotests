"""Regular UI regression for PDF export settings in Editor.

Coverage:
- PDF-SET-001..008: export settings menu, modal, defaults, presets,
  save/reopen and cancel/close.
- PDF-SET-011: modal copy explains global export preferences scope.
- PDF-VIS-001: checked safety checkbox and primary save button use accepted visual state.
- PDF-EXP-001/003/008: toolbar PDF export reaches print-flow instead of
  browser download for vector/source-quality/bitmap settings.
- PDF-REG-001/002/004/005/007: no 5xx/critical console errors, repeated
  print-flow, reload persistence and zoom-stability smoke.

Итоговый PDF проверяется через печать Chromium и независимый разбор документа.
Системный диалог печати не автоматизируется.
"""

from __future__ import annotations

import re
import json
import os
import shutil
import subprocess
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from typing import Any

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect
from pypdf import PdfReader
from PIL import Image, ImageDraw, ImageChops, ImageStat

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    click_content_tool,
    upload_local_image,
    assert_media_upload_popover_closed,
)
from tests.ui.test_editor_smoke import EDITOR_NOISE
from utils.test_layer_contracts import ExpectedStageDefect
from utils.api_steps import authorized_get, expect_status


PDF_QUALITY_LABELS = {
    1200: "Высокой четкости (максимальное значение пикселей на дюйм)",
    330: "HD (330 точек на дюйм)",
    220: "Для печати (220 точек на дюйм)",
    150: "Для просмотра на экране (150 точек на дюйм)",
    96: "Для отправки по электронной почте (96 точек на дюйм)",
    "Infinity": "Использовать исходное качество",
}
PDF_EXPORT_NOISE = EDITOR_NOISE + (
    "[fonts-sync] failed to fetch google font",
)
PDF_EXPORT_GLOBAL_COPY_LINES = (
    "Выбранные параметры сжатия",
    "сохранятся и будут автоматически",
    "применяться при экспорте всех презентаций.",
)
PDF_EXPORT_OBSOLETE_PRESENTATION_COPY = "Они сохранятся только для этой презентации"
PDF_EXPORT_PRIMARY_COLOR = "rgb(0, 91, 255)"


class OriginalQualityReloadDefect(ExpectedStageDefect):
    """Подтверждённый 27904: только переход Исходное качество → 220 после reload."""


@pytest.fixture
def pdf_export_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_editor_with_clean_preferences(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
) -> tuple[list[str], list[str]]:
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
    page.evaluate("window.localStorage.removeItem('preferences')")

    failures: list[str] = []
    console: list[str] = []
    page.on(
        "response",
        lambda response: failures.append(f"{response.status} {response.url}")
        if response.status >= 500
        else None,
    )
    page.on("console", lambda message: console.append(message.text) if message.type == "error" else None)

    with page.expect_response(lambda response: "/api/rest_presentation" in response.url, timeout=20_000):
        response = page.goto(
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
            wait_until="domcontentloaded",
        )
    assert response is not None and response.status == 200
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    page.wait_for_function(
        "() => document.title && !document.title.includes('Slider')",
        timeout=20_000,
    )
    return failures, console


def _open_export_menu(page: Page):
    export_button = page.get_by_test_id("export-btn")
    expect(export_button).to_be_visible(timeout=10_000)
    expect(export_button).to_be_enabled(timeout=10_000)
    dropdown = page.locator("#sample_for_screen:visible")

    for _ in range(3):
        export_button.click()
        try:
            expect(dropdown).to_be_visible(timeout=3_000)
            expect(dropdown.get_by_text("Настройки экспорта", exact=True)).to_be_visible(
                timeout=3_000
            )
            return dropdown
        except AssertionError:
            page.keyboard.press("Escape")

    expect(dropdown).to_be_visible(timeout=10_000)
    return dropdown


def _open_export_settings_modal(page: Page) -> None:
    dropdown = _open_export_menu(page)
    dropdown.get_by_text("Настройки экспорта", exact=True).click()
    _expect_export_settings_modal(page)


def _expect_export_settings_modal(page: Page) -> None:
    expect(page.get_by_text("Настройки экспорта", exact=True).first).to_be_visible(timeout=10_000)
    body_text = page.locator("body").inner_text(timeout=10_000)
    for line in PDF_EXPORT_GLOBAL_COPY_LINES:
        assert line in body_text
    assert PDF_EXPORT_OBSOLETE_PRESENTATION_COPY not in body_text
    expect(page.get_by_text("Качество сжатия изображения", exact=True)).to_be_visible(
        timeout=10_000
    )
    expect(page.get_by_text("Безопасность", exact=True)).to_be_visible(timeout=10_000)
    expect(page.locator('input[name="imageQuality"]')).to_be_attached(timeout=10_000)
    expect(page.locator('input[name="isSafety"]')).to_be_attached(timeout=10_000)
    _expect_save_button_visual_state(page)


def _expect_save_button_visual_state(page: Page) -> None:
    save_button = page.locator('form:has(input[name="imageQuality"])').get_by_role(
        "button", name="Сохранить"
    )
    expect(save_button).to_be_visible(timeout=10_000)
    style = save_button.evaluate(
        """element => {
            const computed = getComputedStyle(element);
            return { backgroundColor: computed.backgroundColor };
        }"""
    )
    assert style["backgroundColor"] == PDF_EXPORT_PRIMARY_COLOR


def _read_modal_values(page: Page) -> tuple[str | None, str | None]:
    image_quality = page.locator('input[name="imageQuality"]').get_attribute("value")
    is_safety = page.locator('input[name="isSafety"]').get_attribute("value")
    return image_quality, is_safety


def _read_export_preferences(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """() => {
            const raw = window.localStorage.getItem('preferences');
            return raw ? JSON.parse(raw).exportPreferences ?? {} : {};
        }"""
    )


def _wait_for_export_preferences(
    page: Page,
    *,
    image_quality: int | str,
    is_safety: bool,
    presentation_id: int | None = None,
) -> dict[str, Any]:
    page.wait_for_function(
        """([quality, safety, presId]) => {
            const raw = window.localStorage.getItem('preferences');
            if (!raw) return false;
            const preferences = JSON.parse(raw).exportPreferences;
            if (!preferences) return false;
            const expectedQuality = quality === 'Infinity' ? 'Infinity' : Number(quality);
            const qualityOk = quality === 'Infinity'
                ? preferences.imageQuality === 'Infinity'
                : preferences.imageQuality === expectedQuality;
            const safetyOk = preferences.isSafety === safety;
            const presOk = presId === null || preferences.presId === presId;
            return qualityOk && safetyOk && presOk;
        }""",
        arg=[str(image_quality), is_safety, presentation_id],
        timeout=10_000,
    )
    return _read_export_preferences(page)


def _select_quality(page: Page, value: int | str) -> None:
    page.locator("#image-quality").click()
    option = page.get_by_text(PDF_QUALITY_LABELS[value], exact=True)
    expect(option.first).to_be_visible(timeout=10_000)
    option.first.click()


def _set_safety(page: Page, enabled: bool) -> None:
    _, current = _read_modal_values(page)
    if (current == "true") != enabled:
        page.get_by_text("Преобразовать текст", exact=False).click()
    _, updated = _read_modal_values(page)
    assert updated == str(enabled).lower()
    if enabled:
        _expect_safety_checked_visual_state(page)


def _expect_safety_checked_visual_state(page: Page) -> None:
    checkbox_input = page.locator("input[name='isSafety']")
    checkbox = page.locator("input[name='isSafety'] + div")
    label = page.locator("input[name='isSafety'] + div + span")
    expect(checkbox_input).to_be_checked(timeout=10_000)
    expect(checkbox).to_have_count(1)
    expect(checkbox).to_be_visible()
    page.get_by_text("Безопасность", exact=True).hover()
    expect(checkbox).to_have_css("background-color", PDF_EXPORT_PRIMARY_COLOR)
    style = checkbox.evaluate(
        """element => {
            const computed = getComputedStyle(element);
            return {
                backgroundColor: computed.backgroundColor,
                borderRadius: computed.borderRadius,
            };
        }"""
    )
    label_style = label.evaluate(
        """element => {
            const computed = getComputedStyle(element);
            return {
                color: computed.color,
                opacity: computed.opacity,
            };
        }"""
    )
    assert style["backgroundColor"] == PDF_EXPORT_PRIMARY_COLOR
    assert style["borderRadius"] == "8px"
    assert label_style["opacity"] == "1"


def _save_export_settings(page: Page) -> None:
    page.locator('form:has(input[name="imageQuality"])').get_by_role(
        "button", name="Сохранить"
    ).click()
    expect(page.get_by_text("Настройки экспорта", exact=True).first).to_be_hidden(
        timeout=10_000
    )


def _cancel_export_settings(page: Page) -> None:
    page.locator('form:has(input[name="imageQuality"])').get_by_role(
        "button", name="Отмена"
    ).click()
    expect(page.get_by_text("Настройки экспорта", exact=True).first).to_be_hidden(
        timeout=10_000
    )


def _close_export_settings(page: Page) -> None:
    page.locator('[class*="button_close_box"] button').click()
    expect(page.get_by_text("Настройки экспорта", exact=True).first).to_be_hidden(
        timeout=10_000
    )


def _save_preferences(page: Page, image_quality: int | str, is_safety: bool) -> None:
    _open_export_settings_modal(page)
    _select_quality(page, image_quality)
    _set_safety(page, is_safety)
    _save_export_settings(page)


def _expect_saved_preferences(
    page: Page,
    *,
    image_quality: int | str,
    is_safety: bool,
    presentation_id: int,
) -> None:
    _open_export_settings_modal(page)
    expected_quality = str(image_quality)
    image_value, safety_value = _read_modal_values(page)
    assert image_value == expected_quality
    assert safety_value == str(is_safety).lower()
    expect(page.get_by_text(PDF_QUALITY_LABELS[image_quality], exact=True).first).to_be_visible(
        timeout=10_000
    )

    preferences = _wait_for_export_preferences(
        page,
        image_quality=image_quality,
        is_safety=is_safety,
        presentation_id=presentation_id,
    )
    expected_stored_quality = image_quality
    assert preferences.get("imageQuality") == expected_stored_quality
    assert preferences.get("isSafety") is is_safety
    assert preferences.get("presId") == presentation_id
    _cancel_export_settings(page)


def _install_print_spy(page: Page) -> None:
    page.evaluate(
        """() => {
            window.__qaPdfPrintCalls = 0;
            window.__qaPdfWindowOpenCalls = 0;
            const markPrint = () => {
                window.__qaPdfPrintCalls += 1;
                window.dispatchEvent(new Event('afterprint'));
            };
            window.print = markPrint;
            window.open = () => {
                window.__qaPdfWindowOpenCalls += 1;
                const printDocument = document.implementation.createHTMLDocument('qa-print-page');
                return {
                    document: printDocument,
                    focus: () => undefined,
                    print: markPrint,
                    close: () => undefined,
                    addEventListener: (eventName, callback) => {
                        if (eventName === 'afterprint') setTimeout(callback, 0);
                    },
                    removeEventListener: () => undefined,
                };
            };
        }"""
    )


def _click_save_pdf(page: Page) -> None:
    dropdown = _open_export_menu(page)
    dropdown.get_by_text("Сохранить PDF", exact=True).click()


def _capture_exported_pdf(page: Page, observations: dict | None = None) -> bytes:
    """Сохранить штатный print DOM; системный диалог заменён печатью Chromium."""
    page.evaluate(r"""() => {
        window.__qaOriginalPrint = window.print;
        window.__qaPdfReady = false;
        window.print = () => { window.__qaPdfReady = true; };
        window.__qaPdfProgress = [];
        window.__qaPdfProgressObserver = new MutationObserver(() => {
            const loader = document.querySelector('[data-testid="modalLoader"]');
            if (!loader) return;
            const match = loader.textContent.match(/(\d+)\s*%/);
            if(match && window.__qaPdfProgress.at(-1) !== Number(match[1]))
                window.__qaPdfProgress.push(Number(match[1]));
        });
        window.__qaPdfProgressObserver.observe(document.body, {
            childList:true, subtree:true, characterData:true
        });
    }""")
    try:
        _click_save_pdf(page)
        page.wait_for_function("() => window.__qaPdfReady === true", timeout=60_000)
        expect(page.locator("div.print")).to_be_attached()
        page.emulate_media(media="print")
        if observations is not None:
            observations.update(page.evaluate("""() => ({progress:window.__qaPdfProgress,
            loaderVisible:[...document.querySelectorAll('[data-testid="modalLoader"]')]
                .some(e=>e.getBoundingClientRect().width > 0),pageSize: {
                width: getComputedStyle(document.documentElement).getPropertyValue('--page-size-w'),
                height: getComputedStyle(document.documentElement).getPropertyValue('--page-size-h')
            }, images: [...document.querySelectorAll('div.print img')].map(i => ({
                width: i.naturalWidth, height: i.naturalHeight,
                rect: i.getBoundingClientRect().toJSON(),
                filter: getComputedStyle(i).filter,
                sourceType: i.src.startsWith('data:') ? i.src.split(';')[0] : 'url',
                ancestors: (() => {
                    const result = [];
                    for (let node = i; node && node !== document.body; node = node.parentElement) {
                        const style = getComputedStyle(node);
                        result.push({tag: node.tagName, className: node.className,
                            filter: style.filter, transform: style.transform,
                            opacity: style.opacity, clipPath: style.clipPath,
                            overflow: style.overflow, boxShadow: style.boxShadow});
                    }
                    return result;
                })()
            }))})"""))
        return page.pdf(print_background=True, prefer_css_page_size=True)
    finally:
        page.evaluate("""() => {
            window.dispatchEvent(new Event('afterprint'));
            window.print = window.__qaOriginalPrint;
            delete window.__qaOriginalPrint;
            delete window.__qaPdfReady;
            window.__qaPdfProgressObserver?.disconnect();
            delete window.__qaPdfProgressObserver;
            delete window.__qaPdfProgress;
        }""")
        page.emulate_media(media="screen")


@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-EXP-009: итоговый PDF содержит текст либо растровую страницу")
def test_pdf_export_artifact_text_and_raster_contract(
    authed_page: Page, ui_base_url, pdf_export_presentation, safety, tmp_path,
):
    from tests.ui.test_editor_text_blocks import _create_text_block

    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    editor = authed_page.locator(f'#editorLayer [role="textbox"][data-text-id="{text_id}"]')
    expect(editor).to_have_count(1)
    marker = "PDF export regression sample"
    authed_page.keyboard.insert_text(marker)
    expect(editor).to_have_text(marker)
    _save_preferences(authed_page, image_quality=150, is_safety=safety)

    pdf_bytes = _capture_exported_pdf(authed_page)
    artifact = tmp_path / ("bitmap.pdf" if safety else "vector.pdf")
    artifact.write_bytes(pdf_bytes)
    allure.attach(pdf_bytes, name=artifact.name, attachment_type=allure.attachment_type.PDF)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) >= 1
    text = "\n".join(page.extract_text() for page in reader.pages)
    dimensions = [[image.image.size for image in page.images] for page in reader.pages]
    print({"mode": "bitmap" if safety else "vector", "pages": len(reader.pages), "images": dimensions, "bytes": len(pdf_bytes)})
    if safety:
        assert not text.strip(), "Растровый PDF содержит настоящий текстовый слой"
        assert all(dimensions), "В растровом PDF есть страница без изображения"
    else:
        assert marker in text, "Векторный PDF потерял введённый пользователем текст"
    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("quality", [96, 150, 220, 330, 1200, "Infinity"], ids=["email", "screen", "print", "hd", "high", "original"])
@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-EXP-010: все качества проверяются по изображениям итогового PDF")
def test_pdf_export_image_quality_artifact(
    authed_page: Page, ui_base_url, pdf_export_presentation, quality, safety, tmp_path,
):
    image = Image.new("RGB", (1920, 1080), "#2455b7")
    draw = ImageDraw.Draw(image)
    draw.rectangle((200, 200, 800, 800), fill="#efba42")
    draw.rectangle((1100, 300, 1700, 900), fill="#44a86f")
    image_path = tmp_path / "pdf-quality-reference.png"
    image.save(image_path)
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    click_content_tool(authed_page, "media")
    upload_local_image(authed_page, image_path)
    assert_media_upload_popover_closed(authed_page)
    authed_page.wait_for_function("""() => [...document.querySelectorAll('#editorLayer img')]
        .some(image => image.complete && image.naturalWidth === 1920 && image.naturalHeight === 1080)""", timeout=30_000)
    _save_preferences(authed_page, image_quality=quality, is_safety=safety)
    observations = {}
    pdf_bytes = _capture_exported_pdf(authed_page, observations)
    artifact = tmp_path / f"quality-{quality}-bitmap-{safety}.pdf"
    artifact.write_bytes(pdf_bytes)
    print({"artifact": str(artifact), "print_dom": observations})
    allure.attach(pdf_bytes, name=artifact.name, attachment_type=allure.attachment_type.PDF)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    images = [entry.image for entry in reader.pages[0].images]
    assert images, "Экспорт потерял загруженное изображение"
    dimensions = [item.size for item in images]
    print({"quality": quality, "bitmap": safety, "dimensions": dimensions, "bytes": len(pdf_bytes)})
    if safety:
        expected = {96: (960, 540), 150: (1500, 843)}.get(quality, (1920, 1080))
        assert dimensions == [expected], "Разрешение растровой страницы не соответствует выбранному качеству"
    else:
        # CSS filter родителя заставляет Chromium повторно растрировать изображение.
        # Размер XObject не равен разрешению, подготовленному алгоритмом сжатия.
        expected = {96: (960, 540), 150: (1500, 843)}.get(quality, (1920, 1080))
        prepared = [(item["width"], item["height"]) for item in observations["images"]]
        assert prepared == [expected], "К печати подготовлено неверное разрешение изображения"
    assert len(images) == 1, "Простой тестовый слайд должен содержать один растровый объект"
    exported = images[0].convert("RGB")
    for x, y, expected_color in [(0.25, 0.4, (239, 186, 66)), (0.8, 0.6, (68, 168, 111))]:
        actual = exported.getpixel((int(exported.width * x), int(exported.height * y)))
        assert max(abs(a - b) for a, b in zip(actual, expected_color)) <= 5, (
            f"PDF изменил контрольный цвет: {actual} вместо {expected_color}"
        )
    _assert_pdf_editor_health(authed_page, failures, console)


def _expect_print_flow(page: Page) -> None:
    page.wait_for_function("() => window.__qaPdfPrintCalls > 0", timeout=45_000)
    assert page.evaluate("() => window.__qaPdfPrintCalls") >= 1


@allure.feature("Editor PDF export settings")
@allure.story("PDF-QUALITY-PAIR-001: качество и размер файла на одном детализированном изображении")
def test_pdf_export_quality_pair_and_progress(
    authed_page: Page, ui_base_url, pdf_export_presentation, tmp_path,
):
    """Размер файла сравнивается только на контролируемом одинаковом содержимом."""
    reference = Image.new("RGB", (1920, 1080), "white")
    draw = ImageDraw.Draw(reference)
    for x in range(0, 1920, 4):
        draw.line((x, 0, x, 1079), fill=(x % 251, (x * 17) % 251, (x * 31) % 251))
    for y in range(0, 1080, 7):
        draw.line((0, y, 1919, y), fill=(y % 251, (y * 13) % 251, (y * 29) % 251))
    image_path = tmp_path / "detailed-reference.png"
    reference.save(image_path)
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation,
    )
    click_content_tool(authed_page, "media")
    upload_local_image(authed_page, image_path)
    assert_media_upload_popover_closed(authed_page)
    authed_page.wait_for_function("""() => [...document.querySelectorAll('#editorLayer img')]
        .some(i => i.complete && i.naturalWidth === 1920 && i.naturalHeight === 1080)""", timeout=30_000)
    results = {}
    for quality in (96, 1200):
        _save_preferences(authed_page, image_quality=quality, is_safety=True)
        observation = {}
        pdf_bytes = _capture_exported_pdf(authed_page, observation)
        allure.attach(pdf_bytes, name=f"detail-{quality}", attachment_type=allure.attachment_type.PDF)
        reader = PdfReader(BytesIO(pdf_bytes))
        assert len(reader.pages) == 1
        images = list(reader.pages[0].images)
        assert len(images) == 1
        results[quality] = {"bytes": len(pdf_bytes), "pixels": images[0].image.size,
                            "progress": observation["progress"], "loaderVisible": observation["loaderVisible"]}
        reconstructed = images[0].image.convert("RGB").resize(reference.size, Image.Resampling.BILINEAR)
        results[quality]["detail_error"] = sum(ImageStat.Stat(ImageChops.difference(reference, reconstructed)).mean)
        assert observation["progress"], "Подготовка PDF не показала индикатор процентов"
        assert all(0 <= value <= 100 for value in observation["progress"])
        assert not observation["loaderVisible"], "Индикатор подготовки остался поверх готовой печати"
    allure.attach(json.dumps(results), name="quality-pair", attachment_type=allure.attachment_type.JSON)
    assert results[96]["pixels"] == (960, 540)
    assert results[1200]["pixels"] == (1920, 1080)
    # PNG-сжатие может сделать исходный регулярный рисунок компактнее уменьшенного.
    # Качество оценивается потерей деталей, размер файла остаётся наблюдением.
    assert results[1200]["detail_error"] < results[96]["detail_error"], (
        "Максимальное качество не сохранило больше деталей исходного изображения", results,
    )
    _assert_pdf_editor_health(authed_page, failures, console)


def _assert_pdf_editor_health(page: Page, failures: list[str], console: list[str]) -> None:
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=10_000)
    body_text = page.locator("body").inner_text(timeout=10_000).strip()
    assert body_text, "Редактор стал пустой страницей"
    assert not failures, f"5xx в редакторе: {failures}"
    critical = [error for error in console if not any(noise in error for noise in PDF_EXPORT_NOISE)]
    assert not critical, f"Неотфильтрованные console.error в редакторе: {critical}"


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SET-001..004/011: menu, modal, defaults, quality presets and global copy")
def test_pdf_export_settings_modal_contract(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )

    _open_export_settings_modal(authed_page)
    image_quality, is_safety = _read_modal_values(authed_page)
    assert image_quality == "150"
    assert is_safety == "false"

    authed_page.locator("#image-quality").click()
    for label in PDF_QUALITY_LABELS.values():
        expect(authed_page.get_by_text(label, exact=True).first).to_be_visible(timeout=10_000)
    authed_page.get_by_text(PDF_QUALITY_LABELS[150], exact=True).first.click()

    _cancel_export_settings(authed_page)
    _assert_pdf_editor_health(authed_page, failures, console)


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SET-005/006 + PDF-REG-005: save, reopen and reload persistence")
def test_pdf_export_settings_save_reopen_and_reload(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )

    _save_preferences(authed_page, image_quality=96, is_safety=True)
    _expect_saved_preferences(
        authed_page,
        image_quality=96,
        is_safety=True,
        presentation_id=pdf_export_presentation,
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    _expect_saved_preferences(
        authed_page,
        image_quality=96,
        is_safety=True,
        presentation_id=pdf_export_presentation,
    )
    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("quality", [
    pytest.param("Infinity", id="original"),
    pytest.param(1200, id="high-definition"),
])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-SET-012: выбранное качество остаётся выбранным после перезагрузки")
def test_pdf_export_quality_selection_survives_reload(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
    quality,
):
    """Проверяем пользовательский выбор, не формат сериализации localStorage."""
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    _save_preferences(authed_page, image_quality=quality, is_safety=False)
    _open_export_settings_modal(authed_page)
    assert _read_modal_values(authed_page) == (str(quality), "false")
    _cancel_export_settings(authed_page)

    authed_page.reload(wait_until="domcontentloaded")
    _open_export_settings_modal(authed_page)
    observed = _read_modal_values(authed_page)
    if quality == "Infinity" and observed == ("220", "false"):
        expect(authed_page.locator("#image-quality")).to_contain_text(PDF_QUALITY_LABELS[220])
        _cancel_export_settings(authed_page)
        _assert_pdf_editor_health(authed_page, failures, console)
        raise OriginalQualityReloadDefect("Исходное качество сменилось на220 после перезагрузки")
    assert observed == (str(quality), "false")
    expect(authed_page.locator("#image-quality")).to_contain_text(PDF_QUALITY_LABELS[quality])
    _cancel_export_settings(authed_page)
    _assert_pdf_editor_health(authed_page, failures, console)


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SET-013: настройки общие для разных презентаций")
def test_pdf_export_preferences_apply_to_another_presentation(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    _save_preferences(authed_page, image_quality=330, is_safety=True)
    second_id = create_disposable_presentation(api_client, auth_token)
    try:
        authed_page.goto(f"{ui_base_url}/dashboard/edit_pres?presentation_id={second_id}")
        _open_export_settings_modal(authed_page)
        assert _read_modal_values(authed_page) == ("330", "true")
        _cancel_export_settings(authed_page)
        _save_preferences(authed_page, image_quality=96, is_safety=False)
        authed_page.goto(f"{ui_base_url}/dashboard/edit_pres?presentation_id={pdf_export_presentation}")
        _open_export_settings_modal(authed_page)
        assert _read_modal_values(authed_page) == ("96", "false")
        _cancel_export_settings(authed_page)
        _assert_pdf_editor_health(authed_page, failures, console)
    finally:
        delete_presentation(api_client, auth_token, second_id)


@allure.feature("Editor PDF export settings")
@allure.story("PDF-ACCESS-001: бесплатный аккаунт не открывает настройки экспорта")
def test_pdf_export_free_account_is_guarded(
    browser, browser_name, browser_context_args, tmp_path_factory,
    api_client, ui_base_url,
):
    from tests.ui.conftest import FALLBACK_TEST_ACCOUNT, build_role_auth_storage_state
    from utils.auth import login_access_token

    free_token = login_access_token(
        api_client,
        email_variable="TEST_EMAIL",
        password_variable="TEST_PASSWORD",
        role_label="Free TEST_ACCOUNT",
        on_missing="skip",
    )
    profile = authorized_get(api_client, "/api/v1/user", free_token)
    expect_status(profile, (200,))
    assert profile.json()["data"]["license"]["name"] == "Free", "Тестовые данные: TEST_ACCOUNT должен иметь бесплатный тариф"
    state = build_role_auth_storage_state(
        browser, browser_name, tmp_path_factory,
        role_spec=FALLBACK_TEST_ACCOUNT, directory_name="pdf_free_auth",
    )
    context = None
    presentation_id = None
    try:
        presentation_id = create_disposable_presentation(api_client, free_token)
        context = browser.new_context(**{**browser_context_args, "storage_state": state})
        page = context.new_page()
        _open_editor_with_clean_preferences(page, ui_base_url, presentation_id)
        dropdown = _open_export_menu(page)
        settings = dropdown.get_by_text("Настройки экспорта", exact=True)
        link = dropdown.get_by_role("link").filter(has_text="Настройки экспорта")
        expect(link).to_have_count(1)
        expect(link).to_have_attribute("href", re.compile(r"plans|pricing|tariff"))
        settings.click()
        expect(page.locator('input[name="imageQuality"]')).not_to_be_attached()
    finally:
        if context is not None:
            context.close()
        Path(state).unlink(missing_ok=True)
        if presentation_id is not None:
            delete_presentation(api_client, free_token, presentation_id)


@allure.feature("Editor PDF export settings")
@allure.story("PDF-EXP-011: порядок слайдов и содержимое многостраничного PDF")
def test_pdf_export_multiple_slides_preserves_text_order(
    authed_page: Page, ui_base_url, pdf_export_presentation, tmp_path,
):
    from tests.ui.test_editor_text_blocks import _create_text_block
    from tests.ui.test_editor_release_candidate_features import _add_slide_from_available_template

    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    first_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("PDF FIRST PAGE MARKER")
    expect(authed_page.locator(f'[role="textbox"][data-text-id="{first_id}"]')).to_have_text("PDF FIRST PAGE MARKER")
    _add_slide_from_available_template(authed_page)
    second_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("PDF SECOND PAGE MARKER")
    expect(authed_page.locator(f'[role="textbox"][data-text-id="{second_id}"]')).to_have_text("PDF SECOND PAGE MARKER")
    _save_preferences(authed_page, image_quality=150, is_safety=False)
    pdf_bytes = _capture_exported_pdf(authed_page)
    (tmp_path / "multiple-slides.pdf").write_bytes(pdf_bytes)
    allure.attach(pdf_bytes, name="multiple-slides", attachment_type=allure.attachment_type.PDF)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 2
    assert "PDF FIRST PAGE MARKER" in reader.pages[0].extract_text()
    assert "PDF SECOND PAGE MARKER" in reader.pages[1].extract_text()
    assert "PDF SECOND PAGE MARKER" not in reader.pages[0].extract_text()
    assert "PDF FIRST PAGE MARKER" not in reader.pages[1].extract_text()
    assert reader.pages[0].mediabox == reader.pages[1].mediabox
    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-SIZE-001: физический размер PDF соответствует размеру слайда из Wiki ФТ.05")
def test_pdf_export_custom_slide_physical_size(
    authed_page: Page, ui_base_url, pdf_export_presentation, safety, api_client, auth_token,
):
    from tests.ui.editor_content_helpers import wait_for_presentation_json
    from tests.ui.test_editor_release_candidate_features import (
        _open_slide_size_modal,
        _set_custom_slide_size,
    )
    from tests.ui.test_editor_text_blocks import _create_text_block

    _open_editor_with_clean_preferences(authed_page, ui_base_url, pdf_export_presentation)
    _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("PDF CUSTOM SIZE 10 CM")
    _open_slide_size_modal(authed_page)
    _set_custom_slide_size(authed_page, "10", "10")
    authed_page.get_by_role("button", name="Не изменять масштаб", exact=True).click()
    # 27904, image (43).png: cm = px * 2.54 / 192.
    # Допуск половины внутреннего пикселя учитывает округление при сохранении.
    expected_editor_px = 10 * 192 / 2.54
    wait_for_presentation_json(
        authed_page, api_client, auth_token, pdf_export_presentation,
        lambda payload: all(
            payload["slides"][0].get(axis) == pytest.approx(expected_editor_px, abs=0.5)
            for axis in ("width", "height")
        ),
        description="размер 10×10 см сохранён с коэффициентом 192 px/in",
    )
    _save_preferences(authed_page, image_quality=150, is_safety=safety)
    observations = {}
    pdf_bytes = _capture_exported_pdf(authed_page, observations)
    allure.attach(pdf_bytes, name="custom-size-10cm", attachment_type=allure.attachment_type.PDF)
    allure.attach(json.dumps(observations), name="native-print-css", attachment_type=allure.attachment_type.JSON)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    pdf_page = reader.pages[0]
    media = pdf_page.mediabox
    # PDF использует пункты, не пиксели Editor. UserUnit задаёт масштаб 1/72 in.
    actual_cm = [float(size) * float(pdf_page.user_unit) * 2.54 / 72
                 for size in (media.width, media.height)]
    allure.attach(json.dumps({"editor_px_per_inch":192,
                              "expected_editor_px":expected_editor_px,
                              "pdf_user_unit":float(pdf_page.user_unit),
                              "mediabox":list(map(float, media))}),
                  name="physical-size-unit-contract", attachment_type=allure.attachment_type.JSON)
    allure.attach(json.dumps(actual_cm), name="page-dimensions-cm", attachment_type=allure.attachment_type.JSON)
    assert actual_cm == pytest.approx([10, 10], abs=0.01), (
        f"В интерфейсе задано 10×10 см, PDF имеет {actual_cm} см"
    )


@allure.feature("Editor PDF export settings")
@allure.story("PDF-OFFLINE-001: локальный PDF доступен платному пользователю без сети")
def test_pdf_export_is_available_offline(
    authed_page: Page, ui_base_url, pdf_export_presentation,
):
    _open_editor_with_clean_preferences(authed_page, ui_base_url, pdf_export_presentation)
    authed_page.context.set_offline(True)
    try:
        authed_page.wait_for_function("() => navigator.onLine === false")
        # Editor проверяет сеть по таймеру; browser offline ещё не означает
        # завершённый переход приложения в офлайн-режим.
        continue_offline = authed_page.get_by_role("button", name="Продолжить офлайн", exact=True)
        expect(continue_offline).to_be_visible(timeout=30_000)
        continue_offline.click()
        expect(continue_offline).to_be_hidden()
        dropdown = _open_export_menu(authed_page)
        pdf_action = dropdown.get_by_text("Сохранить PDF", exact=True)
        expect(pdf_action).to_be_visible()
        authed_page.evaluate("""async () => {
            await Promise.all(document.getAnimations()
                .filter(a => a.effect?.getComputedTiming().iterations !== Infinity)
                .map(a => a.finished.catch(() => {})));
        }""")
        allure.attach(authed_page.screenshot(), name="offline-menu", attachment_type=allure.attachment_type.PNG)
        blocked = pdf_action.evaluate("""e => {
            for (let n=e; n && n!==document.body; n=n.parentElement) {
                if (n.disabled || n.getAttribute('aria-disabled')==='true' ||
                    getComputedStyle(n).pointerEvents==='none') return true;
            }
            return false;
        }""")
        assert not blocked, "Локальный PDF-экспорт платного пользователя заблокирован без сети"
        authed_page.keyboard.press("Escape")
        pdf_bytes = _capture_exported_pdf(authed_page)
        allure.attach(pdf_bytes, name="offline-export", attachment_type=allure.attachment_type.PDF)
        allure.attach(json.dumps({"bytes": len(pdf_bytes), "pages": len(PdfReader(BytesIO(pdf_bytes)).pages)}),
                      name="offline-observation", attachment_type=allure.attachment_type.JSON)
        assert len(PdfReader(BytesIO(pdf_bytes)).pages) > 0
    finally:
        authed_page.context.set_offline(False)


def _seed_native_gradient_presentation(
    authed_page: Page, ui_base_url, pdf_export_presentation,
    api_client, auth_token, tmp_path, *, solid_fill=False, cross_slide=False,
):
    from tests.ui.editor_content_helpers import set_presentation_json
    from tests.ui.test_editor_pptx_fidelity import _gradient_matrix_presentation
    from tests.ui.test_editor_layers import _create_content_and_readback

    payload = _gradient_matrix_presentation()
    payload["title"] = "PDF grouped gradient regression"
    # Editor создаёт объект с maxId, затем увеличивает счётчик.
    # Конвертерная заготовка не выполняла последующих UI-операций.
    payload["maxId"] = max(int(item["id"]) for item in payload["slides"][0]["items"]) + 1
    seed_id = create_disposable_presentation(api_client, auth_token)
    try:
        _open_editor_with_clean_preferences(authed_page, ui_base_url, seed_id)
        native_shape = _create_content_and_readback(
            authed_page, api_client, auth_token, seed_id, "shape", tmp_path,
        )
    finally:
        authed_page.goto("about:blank")
        delete_presentation(api_client, auth_token, seed_id)
    for index, item in enumerate(payload["slides"][0]["items"]):
        native = deepcopy(native_shape)
        native.update({key: item[key] for key in (
            "id", "left", "top", "width", "height", "zIndex", "gradient",
        )})
        native["isFilled"] = True
        native["layerNumber"] = index + 1
        native["newItem"] = False
        native["stroke"]["width"] = 0
        if solid_fill:
            native["gradient"]["isGradient"] = False
            native["backgroundColor"] = "#00a060"
            native["backgroundColorOpacity"] = 1
            native["stroke"]["width"] = 0
        payload["slides"][0]["items"][index] = native
    if cross_slide:
        from tests.ui.test_editor_release_candidate_features import _slide

        radial = deepcopy(payload["slides"][0]["items"][1])
        slides = []
        for index, (start, end) in enumerate((("#FF0000","#0000FF"),("#00FF00","#FFFF00")), start=1):
            shape = deepcopy(radial)
            shape.update(id=2834100+index,slideId=index,left=120,top=120,zIndex=1,layerNumber=1)
            gradient = shape["gradient"]
            gradient.update(startColor=start,endColor=end,startColorOpacity=1,endColorOpacity=1)
            for stop, color in zip(gradient["newGradientConfig"]["gradientStops"], (start,end)):
                stop["color"] = dict(zip(("r","g","b"), (int(color[i:i+2],16)/255 for i in (1,3,5))))
                stop["color"]["a"] = 1
            slide = _slide(index,index,shape_id=shape["id"],shape_top=120,shape_left=120)
            slide["items"] = [shape]
            slides.append(slide)
        payload["slides"] = slides
        payload["slideMaxId"] = 2
        payload["maxId"] = 2834103
    set_presentation_json(api_client, auth_token, pdf_export_presentation, payload)
    _open_editor_with_clean_preferences(authed_page, ui_base_url, pdf_export_presentation)
    return payload


@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@pytest.mark.parametrize("group_objects", [True, False], ids=["grouped", "separate"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-GRADIENT-001: группа четырёх градиентов сохраняет заливки в PDF")
def test_pdf_export_grouped_gradients_preserve_rendered_colors(
    authed_page: Page, ui_base_url, pdf_export_presentation,
    api_client, auth_token, safety, group_objects, tmp_path,
):
    from tests.ui.editor_content_helpers import wait_for_presentation_json
    from tests.ui.test_editor_layers import _clear_selection_on_board, _group_selection_toolbar_button

    renderer = shutil.which("pdftoppm")
    if renderer is None:
        pytest.skip("Для независимого рендеринга PDF нужен Poppler (pdftoppm)")
    payload = _seed_native_gradient_presentation(
        authed_page, ui_base_url, pdf_export_presentation, api_client, auth_token, tmp_path,
    )
    board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(board).to_be_visible(timeout=30_000)
    for item in payload["slides"][0]["items"]:
        expect(board.locator(f'#item_parent[data-id="{item["id"]}"]')).to_have_count(1)
    _clear_selection_on_board(authed_page)
    child_ids = {int(item["id"]) for item in payload["slides"][0]["items"]}
    if group_objects:
        authed_page.keyboard.press("ControlOrMeta+a")
        _group_selection_toolbar_button(authed_page).click()
        _clear_selection_on_board(authed_page)
        grouped = wait_for_presentation_json(
            authed_page, api_client, auth_token, pdf_export_presentation,
            lambda saved: any(
                item.get("type") == "msoGroup"
                for item in saved["slides"][0]["items"]
            ), description="все четыре фигуры объединены в сохранённую группу",
        )
        group = next(item for item in grouped["slides"][0]["items"] if item.get("type") == "msoGroup")
        observed_ids = {int(child["id"]) for child in group.get("shape_container", [])}
        assert observed_ids == child_ids, (observed_ids, child_ids)
        allure.attach(json.dumps({"group_id": group["id"], "child_ids": sorted(observed_ids)}),
                      name="group-server-readback", attachment_type=allure.attachment_type.JSON)
    actual_editor = board.screenshot()
    allure.attach(actual_editor, name="editor-grouped-gradients", attachment_type=allure.attachment_type.PNG)
    source = Image.open(BytesIO(actual_editor)).convert("RGB")
    assert source.width / source.height == pytest.approx(16 / 9, abs=0.01)
    _save_preferences(authed_page, image_quality=1200, is_safety=safety)
    pdf_bytes = _capture_exported_pdf(authed_page)
    assert len(PdfReader(BytesIO(pdf_bytes)).pages) == 1
    pdf_path = tmp_path / "grouped-gradients.pdf"
    pdf_path.write_bytes(pdf_bytes)
    allure.attach(pdf_bytes, name="grouped-gradients", attachment_type=allure.attachment_type.PDF)
    rendered_path = tmp_path / "rendered-gradients"
    subprocess.run(
        [renderer, "-png", "-singlefile", "-r", "96", str(pdf_path), str(rendered_path)],
        check=True, capture_output=True, timeout=30,
    )
    rendered_bytes = rendered_path.with_suffix(".png").read_bytes()
    allure.attach(rendered_bytes, name="pdf-rendered-gradients", attachment_type=allure.attachment_type.PNG)
    rendered = Image.open(BytesIO(rendered_bytes)).convert("RGB")
    measurements = []
    for item in payload["slides"][0]["items"]:
        for fraction in (0.2, 0.5, 0.8):
            x = (item["left"] + item["width"] * fraction) / 1920
            y = (item["top"] + item["height"] * 0.5) / 1080
            expected = source.getpixel((int(source.width * x), int(source.height * y)))
            observed = rendered.getpixel((int(rendered.width * x), int(rendered.height * y)))
            assert min(expected) < 230, "Контрольная точка не попала в заливку исходной фигуры"
            measurements.append({"shape": item["id"], "fraction": fraction, "editor": expected, "pdf": observed})
    allure.attach(json.dumps(measurements), name="gradient-control-colors", attachment_type=allure.attachment_type.JSON)
    assert all(max(abs(a-b) for a,b in zip(row["editor"],row["pdf"])) <= 25 for row in measurements), (
        "Цвета внутренних контрольных точек группы отличаются от Editor", measurements
    )


@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-MIXED-001: текст, изображение и градиентные фигуры на одном слайде")
def test_pdf_export_mixed_content(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token, safety, tmp_path,
):
    from tests.ui.test_editor_text_blocks import _create_text_block
    from tests.ui.test_editor_layers import _clear_selection_on_board

    _seed_native_gradient_presentation(
        authed_page, ui_base_url, pdf_export_presentation, api_client, auth_token, tmp_path,
    )
    image_path = tmp_path / "mixed-image.png"
    # Маленькое изображение не перекрывает весь слайд с фигурами.
    Image.new("RGB", (160, 90), "#00a060").save(image_path)
    click_content_tool(authed_page, "media")
    upload_local_image(authed_page, image_path)
    assert_media_upload_popover_closed(authed_page)
    _clear_selection_on_board(authed_page)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    marker = "PDF СМЕШАННЫЙ СЛАЙД Mixed 0123"
    authed_page.keyboard.insert_text(marker)
    expect(authed_page.locator(f'[role="textbox"][data-text-id="{text_id}"]')).to_have_text(marker)
    _clear_selection_on_board(authed_page)
    board = authed_page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(board.locator('#item_parent')).to_have_count(6)
    allure.attach(board.screenshot(), name="mixed-editor", attachment_type=allure.attachment_type.PNG)
    _save_preferences(authed_page, image_quality=1200, is_safety=safety)
    pdf_bytes = _capture_exported_pdf(authed_page)
    allure.attach(pdf_bytes, name="mixed-content", attachment_type=allure.attachment_type.PDF)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    page = reader.pages[0]
    assert list(page.images), "Из PDF пропало изображение"
    if safety:
        assert not page.extract_text().strip()
    else:
        assert marker in page.extract_text()
    renderer = shutil.which("pdftoppm")
    if renderer is None:
        pytest.skip("Для проверки смешанного PDF нужен Poppler")
    pdf_path = tmp_path / "mixed.pdf"
    pdf_path.write_bytes(pdf_bytes)
    rendered_path = tmp_path / "mixed"
    subprocess.run([renderer, "-png", "-singlefile", "-r", "96", str(pdf_path), str(rendered_path)],
                   check=True, capture_output=True, timeout=30)
    rendered = Image.open(rendered_path.with_suffix(".png")).convert("RGB")
    allure.attach(rendered_path.with_suffix(".png").read_bytes(), name="mixed-rendered",
                  attachment_type=allure.attachment_type.PNG)
    # Каждая из четырёх разнесённых фигур должна оставлять цветную область.
    for x, y in ((0.15, 0.20), (0.65, 0.20), (0.15, 0.65), (0.65, 0.65)):
        rgb = rendered.getpixel((int(rendered.width*x), int(rendered.height*y)))
        assert max(rgb)-min(rgb) > 30, f"Пропала цветная фигура в области {(x,y)}: {rgb}"


@pytest.mark.parametrize("safety", [False, True], ids=["vector", "bitmap"])
@pytest.mark.parametrize("solid_fill", [True, False], ids=["solid", "gradient"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-EDGE-001: фигуры без обводки не приобретают краевые артефакты")
def test_pdf_export_borderless_shape_edges(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token, safety, solid_fill, tmp_path,
):
    renderer = shutil.which("pdftoppm")
    if renderer is None:
        pytest.skip("Проверка краёв PDF требует Poppler")
    payload = _seed_native_gradient_presentation(
        authed_page, ui_base_url, pdf_export_presentation, api_client, auth_token, tmp_path, solid_fill=solid_fill,
    )
    _save_preferences(authed_page, image_quality=1200, is_safety=safety)
    pdf_bytes = _capture_exported_pdf(authed_page)
    pdf_path = tmp_path / "borderless.pdf"
    pdf_path.write_bytes(pdf_bytes)
    allure.attach(pdf_bytes, name="borderless-shapes", attachment_type=allure.attachment_type.PDF)
    destination = tmp_path / "borderless"
    subprocess.run([renderer,"-png","-singlefile","-r","96",str(pdf_path),str(destination)],
                   check=True,capture_output=True,timeout=30)
    image = Image.open(destination.with_suffix(".png")).convert("RGB")
    differences = []
    for item in payload["slides"][0]["items"]:
        left, top, width, height = [item[k] for k in ("left","top","width","height")]
        # 99 позиций на каждой стороне, не только три центральных точки.
        # Для градиента проверяется внешний край; цвет внутри — отдельным тестом.
        samples = ((-3,(255,255,255)),(3,(0,160,96))) if solid_fill else ((-3,(255,255,255)),)
        for fraction in (position / 100 for position in range(1, 100)):
            for offset, expected in samples:
                points = [(left+width*fraction,top+offset),
                          (left+width*fraction,top+height-offset),
                          (left+offset,top+height*fraction),
                          (left+width-offset,top+height*fraction)]
                for x,y in points:
                    actual = image.getpixel((int(x/1920*image.width),int(y/1080*image.height)))
                    if max(abs(a-b) for a,b in zip(actual,expected)) > 12:
                        differences.append({"shape":item["id"],"xy":[x,y],"actual":actual,"expected":expected})
    allure.attach(json.dumps(differences),name="edge-differences",attachment_type=allure.attachment_type.JSON)
    assert not differences, differences


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SVG-001: заливки SVG не смешиваются между страницами")
def test_pdf_export_svg_colors_remain_page_local(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token, tmp_path,
):
    renderer = shutil.which("pdftoppm")
    if renderer is None:
        pytest.skip("Независимая проверка страниц требует Poppler")
    _seed_native_gradient_presentation(
        authed_page, ui_base_url, pdf_export_presentation, api_client, auth_token, tmp_path, cross_slide=True,
    )
    _save_preferences(authed_page, image_quality=1200, is_safety=False)
    pdf_bytes = _capture_exported_pdf(authed_page)
    assert len(PdfReader(BytesIO(pdf_bytes)).pages) == 2
    pdf_path = tmp_path / "page-local-gradients.pdf"
    pdf_path.write_bytes(pdf_bytes)
    allure.attach(pdf_bytes, name="page-local-gradients", attachment_type=allure.attachment_type.PDF)
    centers = []
    for page_number in (1,2):
        output = tmp_path / f"gradient-page-{page_number}"
        subprocess.run([renderer,"-f",str(page_number),"-l",str(page_number),"-png","-singlefile",
                        "-r","96",str(pdf_path),str(output)],check=True,capture_output=True,timeout=30)
        data = output.with_suffix(".png").read_bytes()
        allure.attach(data,name=f"gradient-page-{page_number}",attachment_type=allure.attachment_type.PNG)
        image = Image.open(BytesIO(data)).convert("RGB")
        centers.append(image.getpixel((int(image.width*480/1920),int(image.height*270/1080))))
    allure.attach(json.dumps(centers),name="page-centers",attachment_type=allure.attachment_type.JSON)
    for actual, expected in zip(centers,((255,0,0),(0,255,0))):
        assert max(abs(a-b) for a,b in zip(actual,expected)) < 20, (centers,expected)


@pytest.mark.parametrize("font_family", ["Montserrat", "Manrope", "Roboto"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-FONT-001: семейство шрифта и кириллица сохраняются в векторном PDF")
def test_pdf_export_embeds_selected_font_family(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token, font_family,
):
    from tests.ui.editor_content_helpers import set_presentation_json
    from tests.ui.test_editor_release_candidate_features import _release_candidate_presentation_json
    from tests.ui.test_editor_text_blocks import _create_text_block
    from tests.ui.test_editor_layers import _clear_selection_on_board

    payload = _release_candidate_presentation_json()
    payload["slides"] = payload["slides"][:1]
    payload["slideMaxId"] = 1
    payload["slides"][0].update(items=[],itemCount=0,maxLayer=0)
    payload["maxId"] = 1
    payload["fonts"]["main"]["fontFamily"] = font_family
    set_presentation_json(api_client,auth_token,pdf_export_presentation,payload)
    font_network = []
    authed_page.on("response", lambda response: font_network.append({
        "url":response.url.split("?")[0], "status":response.status,
    }) if "font" in response.url.lower() else None)
    authed_page.on("requestfailed", lambda request: font_network.append({
        "url":request.url.split("?")[0], "status":"REQUEST_FAILED",
    }) if "font" in request.url.lower() else None)
    _open_editor_with_clean_preferences(authed_page,ui_base_url,pdf_export_presentation)
    text_id = _create_text_block(authed_page,"Основной текст","main")
    marker = "Проверка шрифта Font 0123456789"
    authed_page.keyboard.insert_text(marker)
    editor = authed_page.locator(f'[role="textbox"][data-text-id="{text_id}"]')
    expect(editor).to_have_text(marker)
    _clear_selection_on_board(authed_page)
    authed_page.evaluate("() => document.fonts.ready")
    font_observation = editor.evaluate("""e => ({
        nodes:[e,...e.querySelectorAll('*')].filter(n=>n.textContent.trim()).map(n=>({
            tag:n.tagName,font:getComputedStyle(n).fontFamily,size:getComputedStyle(n).fontSize})),
        loaded:[...document.fonts].map(f=>({family:f.family,status:f.status}))
    })""")
    allure.attach(json.dumps(font_observation),name="editor-font-precondition",attachment_type=allure.attachment_type.JSON)
    try:
        authed_page.wait_for_function("""family => [...document.fonts].some(f =>
            f.family.replace(/[\"']/g,'').toLowerCase() === family.toLowerCase() && f.status === 'loaded')""",
            arg=font_family,timeout=15_000)
    except PlaywrightTimeoutError:
        allure.attach(json.dumps(font_network),name="font-network-precondition",attachment_type=allure.attachment_type.JSON)
        pytest.skip(f"FONT_LOAD_PRECONDITION: {font_family} не загружен в Editor; PDF oracle недоступен")
    _save_preferences(authed_page,image_quality=1200,is_safety=False)
    pdf_bytes = _capture_exported_pdf(authed_page)
    allure.attach(pdf_bytes,name=f"font-{font_family}",attachment_type=allure.attachment_type.PDF)
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    assert marker in reader.pages[0].extract_text()
    fonts = reader.pages[0]["/Resources"].get_object()["/Font"].get_object()
    names = [str(ref.get_object()["/BaseFont"]) for ref in fonts.values()]
    allure.attach(json.dumps(names),name="pdf-font-families",attachment_type=allure.attachment_type.JSON)
    assert any(font_family.casefold() in name.casefold() for name in names), (font_family,names)


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SHARE-001: ссылка на просмотр работает после изменения настроек PDF")
def test_pdf_export_preferences_do_not_break_share_link(
    authed_page: Page, ui_base_url, pdf_export_presentation, api_client, auth_token,
):
    from tests.ui.editor_content_helpers import wait_for_presentation_json
    from tests.ui.test_editor_text_blocks import _create_text_block, _tree_contains_text
    from tests.ui.test_editor_layers import _clear_selection_on_board

    _open_editor_with_clean_preferences(authed_page, ui_base_url, pdf_export_presentation)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    marker = "PDF SETTINGS SHARE REGRESSION"
    authed_page.keyboard.insert_text(marker)
    _clear_selection_on_board(authed_page)
    wait_for_presentation_json(
        authed_page, api_client, auth_token, pdf_export_presentation,
        lambda payload: any(
            str(item.get("id")) == str(text_id) and _tree_contains_text(item.get("value"), marker)
            for slide in payload.get("slides", []) for item in slide.get("items", [])
        ), description="контрольный текст сохранён перед проверкой ссылки",
    )
    _save_preferences(authed_page, image_quality=96, is_safety=True)
    dropdown = _open_export_menu(authed_page)
    with authed_page.expect_popup(timeout=30_000) as popup_info:
        dropdown.get_by_text("Ссылка", exact=True).click()
    popup = popup_info.value
    try:
        popup.wait_for_load_state("domcontentloaded")
        expect(popup.locator("iframe.PresentationFrame__iframe")).to_be_visible(timeout=30_000)
        viewer = popup.frame_locator("iframe.PresentationFrame__iframe")
        expect(viewer.locator("body")).to_contain_text(marker, timeout=30_000)
        allure.attach(popup.screenshot(), name="share-viewer", attachment_type=allure.attachment_type.PNG)
    finally:
        popup.close()


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("state", ["menu", "default", "dropdown", "tooltip", "checked"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-VIS-002: десять состояний, геометрия и снимки для сверки Figma")
def test_pdf_export_design_state_contract(
    authed_page: Page, ui_base_url, pdf_export_presentation, theme, state, tmp_path,
):
    """Семантика и критичные свойства; не подмена одобренного visual baseline."""
    from tests.ui.test_editor_format_painter_visual import _switch_theme

    authed_page.set_viewport_size({"width": 1728, "height": 900})
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    _switch_theme(authed_page, theme)
    authed_page.wait_for_function(
        "() => [...document.fonts].some(f => f.family.replace(/[\"']/g, '') === 'Manrope' && f.status === 'loaded')",
        timeout=15_000,
    )
    if state == "menu":
        _open_export_menu(authed_page)
        target = authed_page.locator("#sample_for_screen:visible")
        target.get_by_text("Настройки экспорта", exact=True).hover()
    else:
        _open_export_settings_modal(authed_page)
        target = authed_page.locator('form:has(input[name="imageQuality"])')
        if state == "dropdown":
            _select_quality(authed_page, 1200)
            authed_page.locator("#image-quality").click()
            for label in PDF_QUALITY_LABELS.values():
                expect(authed_page.get_by_text(label, exact=True).first).to_be_visible()
            authed_page.get_by_text(PDF_QUALITY_LABELS[220], exact=True).first.hover()
        elif state == "tooltip":
            authed_page.locator('input[name="isSafety"] ~ span').last.hover()
            expect(authed_page.get_by_text("При включении этого параметра текст и изображения станут картинкой. Это затруднит копирование текста.", exact=True)).to_be_visible()
        elif state == "checked":
            before = authed_page.locator("input[name='isSafety'] + div").bounding_box()
            _set_safety(authed_page, True)
            after = authed_page.locator("input[name='isSafety'] + div").bounding_box()
            assert before == after, "Чекбокс переместился при переключении"
    authed_page.evaluate("""async () => {
        await document.fonts.ready;
        await Promise.all(document.getAnimations()
            .filter(a => a.effect?.getComputedTiming().iterations !== Infinity)
            .map(a => a.finished.catch(() => {})));
    }""")
    geometry = target.evaluate("""e => {
        if(e.tagName === 'FORM' || e.id === 'sample_for_screen') {
            for(let a=e.parentElement;a;a=a.parentElement) {
                if(parseFloat(getComputedStyle(a).borderRadius) >= 16) {e=a;break;}
            }
        }
        const style = getComputedStyle(e);
        const heading = [...e.querySelectorAll('*')].find(x =>
            !x.children.length && x.textContent.trim() === 'Настройки экспорта');
        const hs = heading ? getComputedStyle(heading) : null;
        return {rect:e.getBoundingClientRect().toJSON(),font:style.fontFamily,
            color:style.color,background:style.backgroundColor,
            radius:style.borderRadius,padding:style.padding,gap:style.gap,
            borderWidth:style.borderWidth,borderColor:style.borderColor,
            blur:style.backdropFilter,
            heading:hs ? {font:hs.fontFamily,size:hs.fontSize,weight:hs.fontWeight,
                lineHeight:hs.lineHeight,color:hs.color} : null,
            children:[...e.querySelectorAll('button,label,h1,h2,h3,p,span')].filter(x => !x.children.length).map(x => {
                const s=getComputedStyle(x);
                return {text:x.textContent,rect:x.getBoundingClientRect().toJSON(),
                    font:s.fontFamily,size:s.fontSize,weight:s.fontWeight,
                    lineHeight:s.lineHeight,color:s.color,opacity:s.opacity};
            })};
    }""")
    rect = geometry["rect"]
    assert 0 <= rect["left"] < rect["right"] <= 1728
    assert 0 <= rect["top"] < rect["bottom"] <= 900
    screenshot = authed_page.screenshot(path=str(tmp_path / f"pdf-{theme}-{state}.png"))
    allure.attach(screenshot, name=f"actual-{theme}-{state}", attachment_type=allure.attachment_type.PNG)
    allure.attach(json.dumps(geometry), name="geometry", attachment_type=allure.attachment_type.JSON)
    if state in ("menu", "dropdown"):
        label = "Настройки экспорта" if state == "menu" else PDF_QUALITY_LABELS[220]
        row = authed_page.get_by_text(label, exact=True).first
        values = row.evaluate("""e => {
            const text=getComputedStyle(e);
            let box=e;
            for(let n=e;n && n!==document.body;n=n.parentElement) {
                if(parseFloat(getComputedStyle(n).borderRadius)>=16) {box=n;break;}
            }
            const s=getComputedStyle(box);
            return {radius:s.borderRadius,padding:s.padding,background:s.backgroundColor,
                font:text.fontFamily,size:text.fontSize,weight:text.fontWeight,
                lineHeight:text.lineHeight,color:text.color,
                rect:box.getBoundingClientRect().toJSON(),html:box.outerHTML};
        }""")
        # Figma: Menu light11860-275812/dark12881-92353;
        # Select drop light11860-276901/dark12881-92377, строка 220 Hover.
        expected = {"radius":"24px", "size":"14px", "weight":"400", "lineHeight":"14px"}
        if state == "menu":
            expected.update(padding="14px 16px", background=(
                "rgba(26, 26, 27, 0.04)" if theme == "light" else "rgba(242, 243, 245, 0.05)"
            ))
        differences = {k:{"figma":v,"editor":values[k]} for k,v in expected.items() if values[k] != v}
        if "Manrope" not in values["font"]:
            differences["font"] = {"figma":"Manrope", "editor":values["font"]}
        allure.attach(json.dumps(values), name=f"actual-{state}-row-properties", attachment_type=allure.attachment_type.JSON)
        allure.attach(json.dumps(differences), name=f"figma-{state}-row-differences", attachment_type=allure.attachment_type.JSON)
        assert not differences, differences
    if state == "tooltip":
        tooltip = authed_page.get_by_text("При включении этого параметра текст и изображения станут картинкой. Это затруднит копирование текста.", exact=True)
        values = tooltip.evaluate("""e => {
            const text=getComputedStyle(e);
            let box=e;
            for(let n=e;n && n!==document.body;n=n.parentElement) {
                if(parseFloat(getComputedStyle(n).borderRadius)>=8) {box=n;break;}
            }
            const s=getComputedStyle(box);
            return {radius:s.borderRadius,padding:s.padding,background:s.backgroundColor,
                font:text.fontFamily,size:text.fontSize,weight:text.fontWeight,
                lineHeight:text.lineHeight,color:text.color,textAlign:text.textAlign,
                rect:box.getBoundingClientRect().toJSON()};
        }""")
        # Figma Tooltip/Default: light11860-277455, dark12881-92403.
        expected = {"radius":"16px","padding":"8px 9px 10px","size":"12px","weight":"400",
                    "lineHeight":"12px","textAlign":"center",
                    "background":"rgb(26, 26, 27)" if theme == "light" else "rgb(242, 243, 245)",
                    "color":"rgb(242, 243, 245)" if theme == "light" else "rgb(26, 26, 27)"}
        differences = {k:{"figma":v,"editor":values[k]} for k,v in expected.items() if values[k] != v}
        allure.attach(json.dumps(values), name="actual-tooltip-properties", attachment_type=allure.attachment_type.JSON)
        allure.attach(json.dumps(differences), name="figma-tooltip-differences", attachment_type=allure.attachment_type.JSON)
        assert "Manrope" in values["font"]
        # Уточнение 07.09: не pixel-perfect. Эти измерения остаются evidence,
        # но без согласованного допуска не являются самостоятельным дефектом.
        blocking = {k:v for k,v in differences.items() if k not in {"padding", "lineHeight"}}
        assert not blocking, blocking
        assert 0 <= values["rect"]["left"] < values["rect"]["right"] <= 1728
        assert 0 <= values["rect"]["top"] < values["rect"]["bottom"] <= 900
    if state == "checked":
        # Figma light11860-277021/dark12881-92389, Checkbox Active=True.
        checkbox = authed_page.locator("input[name='isSafety'] + div")
        values = checkbox.evaluate("""e => {
            const s=getComputedStyle(e); return {width:s.width,height:s.height,
                radius:s.borderRadius,padding:s.padding,border:s.borderWidth,
                borderColor:s.borderColor,background:s.backgroundColor};
        }""")
        expected = {"width":"32px","height":"32px","radius":"8px","padding":"6px",
                    "border":"1px","background":"rgb(0, 91, 255)",
                    "borderColor":"rgba(26, 26, 27, 0.02)" if theme == "light" else "rgba(242, 243, 245, 0.02)"}
        differences = {k:{"figma":v,"editor":values[k]} for k,v in expected.items() if values[k] != v}
        allure.attach(json.dumps(differences), name="figma-checkbox-differences", attachment_type=allure.attachment_type.JSON)
        assert not differences, differences
    if state == "default":
        # Figma Properties, 2026-09-04: light11860-276067/dark12881-92365.
        # Габариты записываются отдельно: pixel-perfect не является критерием.
        expected_properties = {
            "radius": "32px", "padding": "32px", "borderWidth": "1px",
            # Figma Inspect image34/35, комментарии 27904 от 07.09.2026:
            # эффект Blur 40 экспортируется как CSS blur(20px), Main4 зависит от темы.
            "borderColor": "rgba(26, 26, 27, 0.04)" if theme == "light"
            else "rgba(242, 243, 245, 0.05)", "blur": "blur(20px)",
            "background": "rgba(242, 243, 245, 0.96)" if theme == "light"
            else "rgba(26, 26, 27, 0.96)",
        }
        differences = {
            key: {"figma": value, "editor": geometry[key]}
            for key, value in expected_properties.items() if geometry[key] != value
        }
        allure.attach(json.dumps(differences), name="figma-property-differences",
                      attachment_type=allure.attachment_type.JSON)
        assert not differences, f"Отличия свойств окна от Figma: {differences}"
    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("section", ["description", "dropdown"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-VIS-003: описательный текст и внешнее оформление списка")
def test_pdf_export_description_and_dropdown_properties(
    authed_page: Page, ui_base_url, pdf_export_presentation, theme, section,
):
    from tests.ui.test_editor_format_painter_visual import _switch_theme

    authed_page.set_viewport_size({"width":1728,"height":900})
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation,
    )
    _switch_theme(authed_page, theme)
    authed_page.wait_for_function(
        "() => [...document.fonts].some(f => f.family.replace(/[\"']/g, '') === 'Manrope' && f.status === 'loaded')",
        timeout=15_000,
    )
    _open_export_settings_modal(authed_page)
    if section == "description":
        targets = {
            "description":authed_page.get_by_text("Выбранные параметры сжатия", exact=False).first,
            "format_note":authed_page.get_by_text("Все изображения будут преобразованы", exact=False).first,
        }
    else:
        _select_quality(authed_page, 1200)
        authed_page.locator("#image-quality").click()
        targets = {"hover_row":authed_page.get_by_text(PDF_QUALITY_LABELS[220], exact=True).first}
        targets["hover_row"].hover()
    measurements = {}
    for name, target in targets.items():
        expect(target).to_be_visible()
        measurements[name] = target.evaluate("""e => {
            const chain=[];
            for(let n=e;n && n!==document.body && chain.length<7;n=n.parentElement){
                const s=getComputedStyle(n);
                chain.push({tag:n.tagName,className:n.className,text:n.innerText,
                    font:s.fontFamily,size:s.fontSize,weight:s.fontWeight,lineHeight:s.lineHeight,
                    letterSpacing:s.letterSpacing,color:s.color,opacity:s.opacity,
                    background:s.backgroundColor,border:s.borderWidth,borderColor:s.borderColor,
                    radius:s.borderRadius,padding:s.padding,gap:s.gap,shadow:s.boxShadow,
                    rect:n.getBoundingClientRect().toJSON()});
            } return chain;
        }""")
    if section == "dropdown":
        outer = authed_page.locator('[class*="boxDropdownList-"]:visible')
        expect(outer).to_have_count(1)
        measurements["layout"] = outer.evaluate("""outer => {
            const inner=outer.querySelector('[class*="dropdownList-"]');
            const rows=[...inner.querySelectorAll('[class*="dropdownOption-"]')];
            const box=inner.getBoundingClientRect();
            const rects=rows.map(r=>r.getBoundingClientRect());
            const s=getComputedStyle(outer),inside=getComputedStyle(inner);
            return {count:rows.length,radius:s.borderRadius,border:s.borderWidth,
                borderColor:s.borderColor,background:s.backgroundColor,shadow:s.boxShadow,
                innerBackground:inside.backgroundColor,
                topInset:rects[0].top-box.top,bottomInset:box.bottom-rects.at(-1).bottom,
                leftInset:rects[0].left-box.left,rightInset:box.right-rects[0].right,
                rowHeights:rects.map(r=>r.height),
                rowGaps:rects.slice(1).map((r,i)=>r.top-rects[i].bottom)};
        }""")
    allure.attach(json.dumps(measurements,ensure_ascii=False),name="description-dropdown-properties",
                  attachment_type=allure.attachment_type.JSON)
    allure.attach(authed_page.screenshot(),name=f"detail-{section}-{theme}",
                  attachment_type=allure.attachment_type.PNG)
    _assert_pdf_editor_health(authed_page, failures, console)
    differences = {}
    if section == "description":
        expected_color = "rgba(26, 26, 27, 0.6)" if theme == "light" else "rgba(242, 243, 245, 0.64)"
        for name, size, spacing, lines, text in (
            ("description",14,0,3," ".join(PDF_EXPORT_GLOBAL_COPY_LINES)),
            ("format_note",12,0.12,1,"Все изображения будут преобразованы в форматы JPEG и WebP"),
        ):
            value = measurements[name][0]
            expected = {"size":f"{size}px","weight":"400","lineHeight":f"{size}px",
                        "color":expected_color,"opacity":"1"}
            for key, wanted in expected.items():
                if value[key] != wanted:
                    differences[f"{name}.{key}"] = {"figma":wanted,"editor":value[key]}
            assert "Manrope" in value["font"]
            assert " ".join(value["text"].split()) == text
            assert value["rect"]["height"] == pytest.approx(size*lines,abs=0.5)
            letter_spacing = value["letterSpacing"]
            actual_spacing = (0 if letter_spacing == "normal" else
                float(letter_spacing[:-1])*size/100 if letter_spacing.endswith("%") else
                float(letter_spacing.removesuffix("px")))
            assert actual_spacing == pytest.approx(spacing,abs=0.01)
    else:
        value = measurements["layout"]
        # Figma Select drop11860-276901/12881-92377 и дочерний Items.
        expected = {"count":6,"radius":"24px","border":"1px",
                    "borderColor":"rgba(26, 26, 27, 0.24)" if theme == "light" else "rgba(242, 243, 245, 0.24)",
                    "background":"rgb(242, 243, 245)" if theme == "light" else "rgb(26, 26, 27)",
                    "innerBackground":"rgba(26, 26, 27, 0.04)" if theme == "light" else "rgba(242, 243, 245, 0.05)",
                    "shadow":"rgba(0, 0, 0, 0.08) 0px 4px 4px 0px"}
        for key, wanted in expected.items():
            if value[key] != wanted:
                differences[key] = {"figma":wanted,"editor":value[key]}
        for key in ("topInset","bottomInset","leftInset","rightInset"):
            if abs(value[key]-4) > 0.5:
                differences[key] = {"figma":4,"editor":value[key]}
        for key, wanted in (("rowHeights",40),("rowGaps",2)):
            if any(abs(actual-wanted)>0.5 for actual in value[key]):
                differences[key] = {"figma":wanted,"editor":value[key]}
    allure.attach(json.dumps(differences,ensure_ascii=False),name="figma-detail-differences",
                  attachment_type=allure.attachment_type.JSON)
    # Небольшие отличия отступов списка — наблюдение для visual review,
    # а не автоматический FAIL по точному числу CSS-пикселей.
    advisory = {"topInset", "bottomInset", "leftInset", "rightInset"}
    blocking = {k:v for k,v in differences.items() if k not in advisory}
    assert not blocking, blocking
    if section == "dropdown":
        assert all(value[key] >= 0 for key in advisory), "Пункты выходят за границы списка"
        assert all(gap >= 0 for gap in value["rowGaps"]), "Пункты списка перекрываются"


@allure.feature("Editor PDF export settings")
@allure.story("PDF-SET-007/008: cancel and close do not persist draft values")
def test_pdf_export_settings_cancel_and_close_do_not_persist_drafts(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    _save_preferences(authed_page, image_quality=96, is_safety=True)

    _open_export_settings_modal(authed_page)
    _select_quality(authed_page, 1200)
    _set_safety(authed_page, False)
    _cancel_export_settings(authed_page)
    _expect_saved_preferences(
        authed_page,
        image_quality=96,
        is_safety=True,
        presentation_id=pdf_export_presentation,
    )

    _open_export_settings_modal(authed_page)
    _select_quality(authed_page, 330)
    _set_safety(authed_page, False)
    _close_export_settings(authed_page)
    _expect_saved_preferences(
        authed_page,
        image_quality=96,
        is_safety=True,
        presentation_id=pdf_export_presentation,
    )
    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize(
    ("image_quality", "is_safety"),
    [
        pytest.param(150, False, id="vector-default-150"),
        pytest.param(96, True, id="bitmap-email-96"),
        pytest.param("Infinity", False, id="source-quality-vector"),
    ],
)
@allure.feature("Editor PDF export settings")
@allure.story("PDF-EXP-001/003/008 + PDF-REG-004: PDF export reaches print-flow")
def test_pdf_export_uses_print_flow_for_saved_preferences(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
    image_quality,
    is_safety,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    _save_preferences(authed_page, image_quality=image_quality, is_safety=is_safety)

    for _ in range(2):
        _install_print_spy(authed_page)
        _click_save_pdf(authed_page)
        _expect_print_flow(authed_page)

    _assert_pdf_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("zoom", [0.8, 1, 1.25], ids=["zoom-80", "zoom-100", "zoom-125"])
@allure.feature("Editor PDF export settings")
@allure.story("PDF-REG-007: export settings modal remains usable under browser zoom")
def test_pdf_export_settings_modal_is_usable_under_zoom(
    authed_page: Page,
    ui_base_url,
    pdf_export_presentation,
    zoom,
):
    failures, console = _open_editor_with_clean_preferences(
        authed_page, ui_base_url, pdf_export_presentation
    )
    authed_page.evaluate("(zoom) => { document.body.style.zoom = String(zoom); }", zoom)

    _open_export_settings_modal(authed_page)
    expect(authed_page.get_by_role("button", name="Сохранить")).to_be_visible(timeout=10_000)
    expect(authed_page.get_by_role("button", name="Отмена")).to_be_visible(timeout=10_000)
    _select_quality(authed_page, 220)
    _set_safety(authed_page, True)
    _save_export_settings(authed_page)

    _assert_pdf_editor_health(authed_page, failures, console)
