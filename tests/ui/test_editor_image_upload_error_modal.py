"""Окно ошибки загрузки изображения (задача 28394).

Oracle из карточки Bitrix 28394 «WEB. Окно ошибки вставки изображений»:
(1) окно ошибки соответствует макету Figma 14969:136674;
(2) окно выходит при загрузке в библиотеку при неподдерживаемом формате;
(3) окно выходит при обычной загрузке изображения.

Проверяется пользовательский сценарий: Медиа -> Загрузить -> файл
неподдерживаемого формата. Пользователь должен получить явное окно ошибки
с перечнем поддерживаемых форматов; содержимое слайда при этом не меняется.
Источник ожидания в кандидате: src/lib/Images/useLoadImage.ts (showImageUploadError),
src/components/Header/HeaderEditorItems/Media/Library/errors.ts,
src/components/Header/HeaderEditorItems/Media/MediaTypes/LocalResourcePopover.tsx.

Сценарий открывает собственный браузерный контекст и авторизуется через UI:
контекст из storage_state не отдаёт шапку редактора (страница схлопывается в
about:blank), поэтому здесь используется явный логин в том же контексте.
"""

from __future__ import annotations

import os
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Browser, Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.helpers.editor_entry import login, open_presentation

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

ERROR_MODAL_TITLE = "Ошибка загрузки"
ERROR_MODAL_TITLE_ALT = "Ошибка загрузки файла"
SUPPORTED_FORMATS_HINT = "PNG"
UNSUPPORTED_FILE_NAME = "unsupported_qa.txt"


class ImageUploadErrorModalMissing(AssertionError):
    """Пользователь не получил окно ошибки загрузки изображения."""


class ImageUploadControlUnavailable(AssertionError):
    """Не удалось открыть контрол загрузки файла — это не дефект окна ошибки."""


def _evidence_path(name: str) -> Path:
    directory = Path(os.getenv("QA_EVIDENCE_DIR", "."))
    directory.mkdir(parents=True, exist_ok=True)
    return directory / name


def _wait_for_media_button(page: Page) -> None:
    """Кнопка «Медиа» — маркер готовности редактора для этих сценариев."""
    expect(page.locator('[data-modal-type="media"]').first).to_be_visible(timeout=60_000)


def _open_media_panel(page: Page) -> None:
    page.locator('[data-modal-type="media"]').first.click()
    expect(page.get_by_text("Загрузить", exact=True).first).to_be_visible(timeout=20_000)


def _upload_local_file(page: Page, file_name: str, content: str) -> None:
    """Медиа -> Загрузить -> передать файл в локальный upload-контрол."""
    upload_item = page.get_by_text("Загрузить", exact=True).locator("visible=true").first
    expect(upload_item).to_be_visible(timeout=20_000)
    upload_item.click()
    file_input = page.locator("#img_load_button")
    try:
        expect(file_input.first).to_be_attached(timeout=20_000)
    except Exception as exc:
        raise ImageUploadControlUnavailable(
            "Локальный upload-контрол #img_load_button не появился после клика «Загрузить»"
        ) from exc
    file_input.first.set_input_files(
        {"name": file_name, "mimeType": "image/png" if file_name.endswith(".png") else "text/plain", "buffer": content.encode("utf-8")}
    )


def _wait_for_error_modal(page: Page, timeout_s: int = 20_000) -> None:
    heading = page.get_by_role("heading", name=ERROR_MODAL_TITLE)
    heading_alt = page.get_by_role("heading", name=ERROR_MODAL_TITLE_ALT)
    try:
        expect(heading.or_(heading_alt).first).to_be_visible(timeout=timeout_s)
    except Exception:
        try:
            page.screenshot(path=str(_evidence_path("28394-no-error-modal.png")))
        except Exception:
            pass
        raise ImageUploadErrorModalMissing(
            "После загрузки неподдерживаемого файла окно «Ошибка загрузки» не показано"
        )

    # Панель окна в макете 14969:136674, размеры в CSS-пикселях.
    panel = heading.or_(heading_alt).first.locator("xpath=../../..")
    expect(panel).to_have_css("border-radius", "32px")
    bounds = panel.bounding_box()
    assert bounds is not None
    assert bounds["width"] == 350
    assert bounds["height"] == pytest.approx(236, abs=2)


@allure.feature("Редактор: загрузка изображений")
@allure.story("Загрузка изображений: окно ошибки при обычной вставке")
@pytest.mark.parametrize("file_name", [UNSUPPORTED_FILE_NAME, "corrupted_qa.png"])
def test_local_image_upload_shows_error_modal(
    browser: Browser, api_client, auth_token, ui_base_url, file_name
) -> None:
    """Обычная загрузка изображения: неподдерживаемый формат -> окно ошибки (критерий 3)."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    before_counts = [len(slide.get("items", [])) for slide in get_presentation_json(api_client, auth_token, presentation_id).get("slides", [])]
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _wait_for_media_button(page)
        _open_media_panel(page)
        _upload_local_file(page, file_name, "not an image")
        _wait_for_error_modal(page)
        after_counts = [len(slide.get("items", [])) for slide in get_presentation_json(api_client, auth_token, presentation_id).get("slides", [])]
        assert after_counts == before_counts, "Отклонённый файл не должен менять содержимое слайда"
        expect(page.get_by_text("PNG, JPG, JPEG, SVG, GIF, WEBP", exact=False)).to_be_visible()
        page.screenshot(path=str(_evidence_path(f"28394-local-{file_name}-error-modal.png")))
        page.get_by_role("button", name="Хорошо", exact=True).click()
        expect(page.get_by_role("heading", name=ERROR_MODAL_TITLE, exact=True)).to_be_hidden()
        if not page.get_by_text("Загрузить", exact=True).locator("visible=true").first.is_visible():
            _open_media_panel(page)
        _upload_local_file(page, file_name, "not an image")
        _wait_for_error_modal(page)
        expect(page.get_by_text("PNG, JPG, JPEG, SVG, GIF, WEBP", exact=False)).to_be_visible()
        page.get_by_role("button", name="Хорошо", exact=True).click()
        expect(page.get_by_role("heading", name=ERROR_MODAL_TITLE, exact=True)).to_be_hidden()
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: загрузка изображений")
@allure.story("Загрузка изображений: окно ошибки при загрузке в библиотеку")
def test_library_image_upload_shows_error_modal(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Загрузка через библиотеку: неподдерживаемый формат -> окно ошибки (критерий 2)."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    before_counts = [len(slide.get("items", [])) for slide in get_presentation_json(api_client, auth_token, presentation_id).get("slides", [])]
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _wait_for_media_button(page)
        page.locator('[data-modal-type="media"]').first.click()
        expect(page.get_by_text("Библиотека", exact=True).first).to_be_visible(timeout=20_000)
        library_requests = []
        page.on("request", lambda request: library_requests.append("tree: request")
                if "/api/v3/library/tree" in request.url else None)
        page.on("response", lambda response: library_requests.append(f"tree: HTTP {response.status}")
                if "/api/v3/library/tree" in response.url else None)
        page.on("requestfailed", lambda request: library_requests.append(f"tree: {request.failure}")
                if "/api/v3/library/tree" in request.url else None)
        page.get_by_text("Библиотека", exact=True).first.click()
        library = page.locator(".file-explorer")
        try:
            expect(library).to_be_visible(timeout=20_000)
        except Exception:
            print("Library readiness:", library_requests)
            page.screenshot(path=str(_evidence_path("28394-library-unavailable.png")))
            raise
        # Облако в шапке библиотеки открывает отдельный file chooser;
        # вкладка «Загрузить» проверяла бы обычную вставку повторно.
        with page.expect_file_chooser() as chooser:
            library.locator('[class*="box_top_buttons"] > div').nth(1).click()
        chooser.value.set_files(
            {"name": UNSUPPORTED_FILE_NAME, "mimeType": "text/plain", "buffer": b"not an image"}
        )
        _wait_for_error_modal(page)
        expect(page.get_by_text("PNG, JPG, JPEG, SVG, GIF, WEBP", exact=False)).to_be_visible()
        page.screenshot(path=str(_evidence_path("28394-library-error-modal.png")))
        close_ok = page.get_by_role("button", name="Хорошо", exact=True)
        if close_ok.count():
            close_ok.first.click()
        else:
            page.get_by_role("button", name="Закрыть", exact=True).click()
        expect(page.get_by_role("heading", name=ERROR_MODAL_TITLE, exact=True)).to_be_hidden()
        after_counts = [len(slide.get("items", [])) for slide in get_presentation_json(api_client, auth_token, presentation_id).get("slides", [])]
        assert after_counts == before_counts, "Отклонённый файл не должен менять содержимое слайда"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
