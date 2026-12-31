"""UI-регрессии для ошибок поверх поповеров редактора Slider AI.

Проверки сфокусированы на задаче WEB "Баг поведения окон":
- ошибка oversized video должна быть видна поверх открытого Media popover;
- после закрытия ошибки пользователь остается в том же popover;
- ошибки 3D upload не должны оставаться только в console/devtools.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect
from tests.ui.helpers.error_requests import _record_stale_library_tree_request

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    click_menu_item_by_text,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)


OVERSIZED_VIDEO_BYTES = 50 * 1024 * 1024 + 1
OFFLINE_EXPECTED_CONSOLE = (
    "TypeError: Failed to fetch",
    "[fonts-sync] failed to sync fonts from zip",
    "[fonts-sync] failed to sync user fonts",
)
SKETCHFAB_THUMBNAIL = (
    "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///"
    "ywAAAAAAQABAAACAUwAOw=="
)
LIBRARY_TREE_ROUTE = "**/api/v3/library/tree"
CONSOLE_PHASE_ALLOWLISTS: dict[str, tuple[str, ...]] = {
    "error-report-fallback": (
        "/api/v1/error",
        "status of 500",
        "net::ERR_FAILED",
        "Presentation not screenshots",
    ),
    "sketchfab-search-500": (
        "status of 500",
        "Presentation not screenshots",
    ),
}


@pytest.fixture(scope="function")
def editor_error_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_error_editor(page: Page, ui_base_url: str, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _write_sparse_file(path: Path, size: int) -> Path:
    with path.open("wb") as file:
        file.truncate(size)
    return path


def _assert_control_is_not_obscured(control) -> None:
    is_topmost = control.evaluate(
        """element => {
            const box = element.getBoundingClientRect();
            const x = box.left + box.width / 2;
            const y = box.top + box.height / 2;
            const top = document.elementFromPoint(x, y);
            return element === top || element.contains(top);
        }"""
    )
    assert is_topmost, "Кнопка модалки перекрыта другим UI-слоем"


def _assert_console_matches_phase(console: list[str], phase: str) -> None:
    allowed_patterns = CONSOLE_PHASE_ALLOWLISTS[phase]
    unexpected = [
        message
        for message in console
        if not any(pattern in message for pattern in allowed_patterns)
    ]
    assert not unexpected, (
        f"Неожиданные console.error в фазе {phase}: {unexpected}"
    )


def _alert_close_button(page: Page):
    return page.get_by_role("button", name=re.compile(r"^(Понятно|ОК|OK)$")).first


def _error_support_button(page: Page):
    return page.get_by_role("button", name=re.compile(r"^Написать в поддержку$")).first


def _force_business_license(page: Page) -> None:
    page.route(
        "**/api/v1/user",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "success": True,
                    "data": {
                        "avatar": "",
                        "cards": None,
                        "email": "qa-business@example.com",
                        "last_name": "",
                        "license": {
                            "name": "Business",
                            "next_payment": None,
                            "valid_until": "31.12.2099",
                        },
                        "name": "QA",
                        "role": "",
                        "tokens": 0,
                        "volume": {"available": 0, "total": 0, "used": 0},
                    },
                },
                ensure_ascii=False,
            ),
        ),
    )


def _route_error_report_success(page: Page, error_id: int = 9001) -> None:
    page.route(
        "**/api/v1/error",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "data": {"id": error_id}}),
        ),
    )


def _route_error_report_failure(page: Page, status: int = 500) -> None:
    page.route(
        "**/api/v1/error",
        lambda route: route.fulfill(
            status=status,
            content_type="application/json",
            body=json.dumps({"success": False, "error": "QA forced error report failure"}),
        ),
    )


def _route_sketchfab_service_key(page: Page) -> None:
    page.route(
        "**/api/services_users",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "key": "qa-sketchfab-key"}),
        ),
    )


def _expect_error_modal(page: Page, title: str, message: str):
    expect(page.get_by_text(title, exact=True)).to_be_visible(timeout=10_000)
    expect(page.get_by_text(message, exact=True)).to_be_visible(timeout=10_000)
    support_button = _error_support_button(page)
    expect(support_button).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(support_button)
    return support_button


def _expect_error_report_fallback(page: Page):
    expect(page.get_by_text("Не получилось отправить ошибку", exact=True)).to_be_visible(
        timeout=25_000
    )
    retry_button = page.get_by_role("button", name="Попробовать еще раз").first
    expect(retry_button).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(retry_button)
    return retry_button


def _trigger_3d_upload(
    page: Page,
    model_path: Path,
    ui_base_url: str,
    presentation_id: int,
):
    failures, console = _open_error_editor(page, ui_base_url, presentation_id)
    click_content_tool(page, "3d")
    click_menu_item_by_text(page, "Загрузить")
    expect(page.get_by_text("Перетащите сюда", exact=False)).to_be_visible(timeout=10_000)

    file_input = page.locator('input[type="file"][name="media_img"]')
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(model_path))
    return failures, console


def _fake_sketchfab_search_body() -> str:
    model = {
        "uid": "qa-model-uid",
        "embedUrl": "qa-model-uid-embed",
        "isDownloadable": True,
        "thumbnails": {
            "images": [
                {"url": SKETCHFAB_THUMBNAIL},
                {"url": SKETCHFAB_THUMBNAIL},
                {"url": SKETCHFAB_THUMBNAIL},
            ]
        },
        "user": {
            "profileUrl": "qa-author-profile",
            "displayName": "QA User",
        },
    }
    return json.dumps({"results": [model], "next": None, "cursors": {}})


def _open_sketchfab_search(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = _open_error_editor(page, ui_base_url, presentation_id)
    click_content_tool(page, "3d")
    expect(page.locator('input[placeholder="Искать на sketchfab"]')).to_be_visible(timeout=15_000)
    return failures, console



@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-014: offline connection warning allows continuing work")
def test_editor_offline_connection_warning_allows_continuing_work(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    failures, console = _open_error_editor(
        authed_page,
        ui_base_url,
        editor_error_presentation,
    )

    try:
        authed_page.context.set_offline(True)

        expect(authed_page.get_by_text("Нет подключения", exact=False)).to_be_visible(
            timeout=35_000
        )
        expect(
            authed_page.get_by_text(
                "Вы можете продолжить работу над презентацией",
                exact=False,
            )
        ).to_be_visible(timeout=10_000)

        continue_button = authed_page.get_by_role("button", name="Продолжить офлайн")
        expect(continue_button).to_be_visible(timeout=10_000)
        _assert_control_is_not_obscured(continue_button)
        continue_button.click()

        expect(continue_button).to_be_hidden(timeout=10_000)
        expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=10_000)
    finally:
        authed_page.context.set_offline(False)

    unexpected_console = [
        message
        for message in console
        if not any(expected in message for expected in OFFLINE_EXPECTED_CONSOLE)
    ]
    assert_editor_health(authed_page, failures, unexpected_console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-001: oversized video error is shown above Media popover")
def test_editor_oversized_video_error_is_visible_above_media_popover(
    authed_page: Page, ui_base_url, editor_error_presentation, tmp_path
):
    video_path = _write_sparse_file(tmp_path / "oversized-video.mp4", OVERSIZED_VIDEO_BYTES)
    browser_dialogs: list[str] = []
    authed_page.on("dialog", lambda dialog: browser_dialogs.append(dialog.message))
    failures, console = _open_error_editor(authed_page, ui_base_url, editor_error_presentation)

    click_content_tool(authed_page, "media")
    click_menu_item_by_text(authed_page, "Видео")
    expect(authed_page.get_by_text("Максимальный размер файла", exact=False)).to_be_visible(
        timeout=10_000
    )

    file_input = authed_page.locator('input[type="file"][name="media_img"]')
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(video_path))

    expect(authed_page.get_by_text("Слишком большой файл", exact=True)).to_be_visible(timeout=10_000)
    expect(authed_page.get_by_text("Сожмите файл перед загрузкой", exact=False)).to_be_visible(
        timeout=10_000
    )
    close_button = _alert_close_button(authed_page)
    expect(close_button).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(close_button)

    close_button.click()

    expect(authed_page.get_by_text("Слишком большой файл", exact=True)).to_be_hidden(timeout=10_000)
    expect(authed_page.get_by_text("Максимальный размер файла", exact=False)).to_be_visible(
        timeout=10_000
    )
    expect(authed_page.get_by_text("Выберите файл", exact=True)).to_be_visible(timeout=10_000)
    assert not browser_dialogs, f"Ошибка oversized video открылась браузерным alert: {browser_dialogs}"
    assert_editor_health(authed_page, failures, console)

@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-002: 3D upload network error opens user-visible ErrorModal")
def test_editor_3d_upload_network_error_is_visible_to_user(
    authed_page: Page, ui_base_url, editor_error_presentation, tmp_path
):
    model_path = _write_sparse_file(tmp_path / "broken-model.zip", 1024)
    browser_dialogs: list[str] = []
    authed_page.on("dialog", lambda dialog: browser_dialogs.append(dialog.message))
    authed_page.route("**/v3/models", lambda route: route.abort())
    failures, console = _trigger_3d_upload(
        authed_page,
        model_path,
        ui_base_url,
        editor_error_presentation,
    )

    _expect_error_modal(
        authed_page,
        "Не удалось сохранить модель",
        "Не удалось сохранить модель. Попробуйте снова.",
    )

    assert not browser_dialogs, f"Ошибка 3D upload открылась браузерным alert: {browser_dialogs}"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-003: error-report failure opens retry fallback instead of hanging")
def test_editor_error_report_failure_shows_retry_fallback(
    authed_page: Page, ui_base_url, editor_error_presentation, tmp_path
):
    model_path = _write_sparse_file(tmp_path / "error-report-failure-model.zip", 1024)
    authed_page.route("**/v3/models", lambda route: route.abort())
    _route_error_report_failure(authed_page, status=500)

    failures, console = _trigger_3d_upload(
        authed_page,
        model_path,
        ui_base_url,
        editor_error_presentation,
    )

    _expect_error_report_fallback(authed_page)
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=10_000)

    unexpected_failures = [failure for failure in failures if "/api/v1/error" not in failure]
    assert not unexpected_failures, f"Неожиданные 5xx в редакторе: {unexpected_failures}"
    _assert_console_matches_phase(console, "error-report-fallback")


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-004: library GET_TREE failure opens ErrorModal above Library popover")
def test_editor_library_get_tree_error_is_visible_above_library_popover(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    browser_dialogs: list[str] = []
    get_tree_requests: list[str] = []
    stale_tree_requests: list[str] = []
    authed_page.on("dialog", lambda dialog: browser_dialogs.append(dialog.message))
    authed_page.on(
        "request",
        lambda request: _record_stale_library_tree_request(
            request.url,
            stale_tree_requests,
        ),
    )
    _force_business_license(authed_page)

    def abort_library_tree(route):
        get_tree_requests.append(route.request.url)
        route.abort()

    authed_page.route(LIBRARY_TREE_ROUTE, abort_library_tree)
    failures, console = _open_error_editor(authed_page, ui_base_url, editor_error_presentation)

    click_content_tool(authed_page, "media")
    click_menu_item_by_text(authed_page, "Библиотека")

    _expect_error_modal(
        authed_page,
        "Не удалось загрузить библиотеку",
        "Не удалось загрузить библиотеку. Попробуйте снова.",
    )
    expect(authed_page.get_by_text("Библиотека", exact=True).first).to_be_visible(timeout=10_000)

    assert get_tree_requests, "Library popover не вызвал GET /api/v3/library/tree"
    assert not stale_tree_requests, (
        f"Library popover вызвал устаревший /api/v2/library/tree: {stale_tree_requests}"
    )
    assert not browser_dialogs, f"Ошибка библиотеки открылась браузерным alert: {browser_dialogs}"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-005: support modal keeps error context and returns back to ErrorModal")
def test_editor_error_support_modal_prefills_error_id_and_returns_to_error(
    authed_page: Page, ui_base_url, editor_error_presentation, tmp_path
):
    model_path = _write_sparse_file(tmp_path / "support-context-model.zip", 1024)
    authed_page.route("**/v3/models", lambda route: route.abort())
    failures, console = _trigger_3d_upload(
        authed_page,
        model_path,
        ui_base_url,
        editor_error_presentation,
    )

    support_button = _expect_error_modal(
        authed_page,
        "Не удалось сохранить модель",
        "Не удалось сохранить модель. Попробуйте снова.",
    )
    support_button.click()

    expect(authed_page.get_by_text("Написать в службу поддержки", exact=True)).to_be_visible(
        timeout=10_000
    )
    expect(authed_page.locator("#description")).to_have_value(
        re.compile(r"^Столкнулся с ошибкой \d+$"),
        timeout=10_000,
    )

    authed_page.get_by_role("button", name="Отмена").click()
    _expect_error_modal(
        authed_page,
        "Не удалось сохранить модель",
        "Не удалось сохранить модель. Попробуйте снова.",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-006: critical user sync failure opens critical ErrorModal")
def test_editor_critical_user_error_opens_support_context(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    _route_error_report_success(authed_page, error_id=9011)
    authed_page.route("**/api/v1/user", lambda route: route.abort())

    response = authed_page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_error_presentation}",
        wait_until="domcontentloaded",
    )
    assert response is not None and response.status == 200

    support_button = _expect_error_modal(
        authed_page,
        "Не удалось синхронизировать информацию о пользователе",
        "Не удалось синхронизировать информацию о пользователе. Попробуйте обновить страницу.",
    )
    exit_button = authed_page.get_by_role("button", name="Выход").first
    expect(exit_button).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(exit_button)

    support_button.click()
    expect(authed_page.get_by_text("Написать в службу поддержки", exact=True)).to_be_visible(
        timeout=10_000
    )
    expect(authed_page.locator("#description")).to_have_value(
        "Столкнулся с ошибкой 9011",
        timeout=10_000,
    )
    authed_page.get_by_role("button", name="Отмена").click()
    _expect_error_modal(
        authed_page,
        "Не удалось синхронизировать информацию о пользователе",
        "Не удалось синхронизировать информацию о пользователе. Попробуйте обновить страницу.",
    )


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-007: library tree=null reaches visible ERROR state")
def test_editor_library_tree_null_shows_error_state_without_loader(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    _force_business_license(authed_page)
    authed_page.route(
        LIBRARY_TREE_ROUTE,
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"success": True, "data": {"tree": None, "user_cloud": ""}}),
        ),
    )
    failures, console = _open_error_editor(authed_page, ui_base_url, editor_error_presentation)

    click_content_tool(authed_page, "media")
    click_menu_item_by_text(authed_page, "Библиотека")

    expect(authed_page.get_by_text("Не удалось получить данные библиотеки", exact=True)).to_be_visible(
        timeout=10_000
    )
    expect(authed_page.get_by_text("Библиотека", exact=True).first).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-009: Sketchfab search network error opens GET_MODELS ErrorModal")
def test_editor_sketchfab_search_network_error_is_visible_to_user(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    _route_error_report_success(authed_page, error_id=9021)
    _route_sketchfab_service_key(authed_page)
    authed_page.route("**/v3/search**", lambda route: route.abort())
    failures, console = _open_sketchfab_search(authed_page, ui_base_url, editor_error_presentation)

    _expect_error_modal(
        authed_page,
        "Не удалось получить модели",
        "Не удалось получить модели. Попробуйте снова.",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-010: Sketchfab search 500 opens GET_MODELS ErrorModal")
def test_editor_sketchfab_search_500_is_visible_to_user(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    _route_error_report_success(authed_page, error_id=9022)
    _route_sketchfab_service_key(authed_page)
    authed_page.route(
        "**/v3/search**",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"detail": "QA forced Sketchfab 500"}),
        ),
    )
    failures, console = _open_sketchfab_search(authed_page, ui_base_url, editor_error_presentation)

    _expect_error_modal(
        authed_page,
        "Не удалось получить модели",
        "Не удалось получить модели. Попробуйте снова.",
    )
    unexpected_failures = [failure for failure in failures if "api.sketchfab.com" not in failure]
    assert not unexpected_failures, f"Неожиданные 5xx в редакторе: {unexpected_failures}"
    _assert_console_matches_phase(console, "sketchfab-search-500")


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-012: Sketchfab download 401 opens NO_VALID_API_TOKEN ErrorModal")
def test_editor_sketchfab_download_401_shows_invalid_token_error(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    _route_error_report_success(authed_page, error_id=9024)
    _route_sketchfab_service_key(authed_page)
    authed_page.route(
        "**/v3/search**",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=_fake_sketchfab_search_body(),
        ),
    )
    authed_page.route(
        "**/v3/models/qa-model-uid/download",
        lambda route: route.fulfill(
            status=401,
            content_type="application/json",
            body=json.dumps({"detail": "Invalid token"}),
        ),
    )
    _open_sketchfab_search(authed_page, ui_base_url, editor_error_presentation)

    model_preview = authed_page.locator('img[alt="123"]').first
    expect(model_preview).to_be_visible(timeout=10_000)
    model_preview.hover()
    authed_page.get_by_role("button", name="Вставить через Slider").click()

    _expect_error_modal(
        authed_page,
        "Не удалось получить доступ к API",
        "Не удалось получить доступ к API. Попробуйте обновить токен.",
    )


@allure.feature("Editor error modals")
@allure.story("EDIT-ERROR-013: primary editor popover controls are not obscured")
def test_editor_primary_popover_controls_are_not_obscured(
    authed_page: Page, ui_base_url, editor_error_presentation
):
    failures, console = _open_error_editor(authed_page, ui_base_url, editor_error_presentation)

    click_content_tool(authed_page, "media")
    media_video = authed_page.locator('[class*="menu_item"]').filter(has_text="Видео").first
    expect(media_video).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(media_video)

    click_content_tool(authed_page, "3d")
    upload_3d = authed_page.locator('[class*="menu_item"]').filter(has_text="Загрузить").first
    expect(upload_3d).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(upload_3d)

    ai_tool = authed_page.locator('[data-modal-type="ai"]')
    expect(ai_tool).to_be_visible(timeout=10_000)
    ai_tool.click()
    ai_presentation = authed_page.get_by_text("Презентацию", exact=True).first
    expect(ai_presentation).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(ai_presentation)

    authed_page.keyboard.press("Escape")
    export_button = authed_page.get_by_test_id("export-btn")
    expect(export_button).to_be_visible(timeout=10_000)
    export_button.click()
    export_pdf = authed_page.get_by_text("Сохранить PDF", exact=True).first
    expect(export_pdf).to_be_visible(timeout=10_000)
    _assert_control_is_not_obscured(export_pdf)

    authed_page.keyboard.press("Escape")
    templates_button = authed_page.get_by_test_id("show-templates-btn")
    expect(templates_button).to_be_visible(timeout=10_000)
    templates_button.click()
    templates_title = authed_page.get_by_text("Шаблоны", exact=True).first
    expect(templates_title).to_be_visible(timeout=10_000)

    assert_editor_health(authed_page, failures, console)
