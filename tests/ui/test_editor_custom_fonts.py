"""28692: кастомные шрифты в настройках стиля презентации.

Создаём презентацию в тесте, загружаем свой шрифт, применяем его к стилю
«Основной текст» и проверяем сохранение в документе. Fixture удаляет
только шрифты, созданные данным прогоном.

Ожидания построены на auto-waiting `expect()` и поллинге сохранённого JSON,
фиксированных пауз нет: при медленном канале достаточно увеличить таймаут.
"""

from __future__ import annotations

import re
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    wait_for_presentation_json,
)

FONT_FILE = Path("data/fonts/positive/Lato-Regular.ttf")
# v2 возвращает семейство из метаданных файла, а не из его имени.
CUSTOM_FAMILY = "Lato"
FONT_ADDED = "Шрифт успешно добавлен!"
FONT_ADD_FAILED = "Не удалось добавить шрифт"
STYLE_MAIN = "Основной текст"
SLOW = 90_000  # медленный канал (LTE): увеличиваем границы ожидания


def _authorization(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _user_font_ids(api_client, auth_token) -> set[int]:
    response = api_client.get(
        "/api/v2/fonts/user",
        headers=_authorization(auth_token),
        params={"limit": 100, "offset": 0},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] <= data["limit"], "очистка требует полного списка шрифтов"
    return {
        variant["id"]
        for variants in data["families"].values()
        for variant in variants
    }


@pytest.fixture
def custom_font_presentation(api_client, auth_token) -> int:
    initial_font_ids = _user_font_ids(api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    # Удаляем только шрифты, созданные этим прогоном; DELETE пока остаётся v1.
    new_ids = _user_font_ids(api_client, auth_token) - initial_font_ids
    if new_ids:
        api_client._request(
            "DELETE",
            "/api/v1/fonts/user",
            json={"ids": sorted(new_ids)},
            headers=_authorization(auth_token),
        )
    delete_presentation(api_client, auth_token, presentation_id, owner="qa-28692-fonts")


def _open_style_settings(page: Page, ui_base_url: str, presentation_id: int) -> None:
    """Открыть редактор и перейти в настройки реальным действием пользователя."""
    page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        wait_until="domcontentloaded",
        timeout=150_000,
    )
    # Готовность приложения: пока initial-loader виден, он перехватывает клики.
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
    settings = page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1, timeout=SLOW)
    settings.click()
    style_settings = page.get_by_text("Настройки стиля", exact=True).filter(visible=True)
    expect(style_settings).to_have_count(1, timeout=SLOW)
    page.mouse.move(5, 5)
    expect(page.locator("div.tooltip-box").filter(has_text="Настройки")).to_be_hidden(timeout=SLOW)
    style_settings.click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
    expect(page.locator(".setting-page")).to_be_visible(timeout=SLOW)
    expect(page.locator('[class*="styleSelector"]')).to_be_visible(timeout=SLOW)


def _select_style(page: Page, label: str) -> None:
    trigger = page.locator('[class*="styleSelector"] [class*="selectTrigger"]').first
    expect(trigger).to_be_visible(timeout=SLOW)
    trigger.click()
    option = page.get_by_title(label, exact=True).last
    expect(option).to_be_visible(timeout=SLOW)
    option.click()
    # Переключение должно реально произойти: иначе последующие проверки смотрят не тот стиль.
    expect(trigger).to_contain_text(label, timeout=SLOW)
    page.wait_for_timeout(1_500)


@allure.feature("Editor fonts")
@allure.story("Загрузка, применение и сохранение кастомного шрифта")
@pytest.mark.ui
def test_custom_font_upload_apply_and_persist(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    page = authed_page
    presentation_id = custom_font_presentation
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_style(page, STYLE_MAIN)

    with allure.step("Загрузка кастомного шрифта"):
        expect(page.get_by_text("Загрузка шрифта", exact=True)).to_be_visible(timeout=SLOW)
        page.locator("#loadFont").set_input_files(str(FONT_FILE))
        toast = page.get_by_text(FONT_ADDED, exact=True).or_(
            page.get_by_text(FONT_ADD_FAILED, exact=True)
        )
        expect(toast).to_be_visible(timeout=SLOW)
        expect(page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)
        expect(page.get_by_text(CUSTOM_FAMILY, exact=True)).to_be_visible(timeout=SLOW)

    with allure.step("Применение шрифта к стилю «Основной текст»"):
        font_section = page.locator('[title="Текст"]').first
        family_trigger = font_section.locator('[class*="selectTrigger"]').first
        expect(family_trigger).to_be_visible(timeout=SLOW)
        family_trigger.click()
        # В списке семейств кастомный шрифт показан в кавычках.
        family_option = page.get_by_title(f'"{CUSTOM_FAMILY}"', exact=True).last
        expect(family_option).to_be_visible(timeout=SLOW)
        family_option.click()
        # Значение селекта должно переключиться на кастомный шрифт.
        expect(family_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)
        # Выбор сразу виден на превью: в области предпросмотра есть элемент,
        # отрисованный кастомным семейством.
        preview_uses_font = page.evaluate(
            """(family) => Array.from(document.querySelectorAll('.view-section-setting-page *'))
                .some(el => (el.textContent || '').trim().length > 0
                  && getComputedStyle(el).fontFamily.includes(family))""",
            CUSTOM_FAMILY,
        )
        assert preview_uses_font, "превью не отражает выбранный кастомный шрифт"
        # В шапке страницы две кнопки: «Отмена» и «Сохранить» (вторая).
        page.get_by_role("button", name="Сохранить", exact=True).first.click()
        expect(page.get_by_text("Внесенные изменения успешно сохранены", exact=True)).to_be_visible(timeout=SLOW)
        page.get_by_role("button", name=re.compile("Назад", re.I)).first.click()
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: (payload.get("fonts") or {}).get("main", {}).get("fontFamily") == CUSTOM_FAMILY,
            description="выбранное семейство сохранено после выхода из настроек",
            timeout_ms=SLOW,
        )

    with allure.step("Read-back через приложение: шрифт остался применённым"):
        # Перечитываем состояние самим приложением: открываем настройки заново.
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
        _open_style_settings(page, ui_base_url, presentation_id)
        _select_style(page, STYLE_MAIN)
        persisted_trigger = page.locator('[title="Текст"] [class*="selectTrigger"]').first
        expect(persisted_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)

OTF_FILE = Path("data/fonts/positive/SourceSerif4-Regular.otf")
SPACED_OTF_FILE = Path("data/fonts/negative/mismatch-ttf-content-as-otf.otf")
PLAIN_OTF_FILE = Path("data/fonts/positive/SourceSerif4-Regular.otf")


@allure.feature("Editor fonts")
@allure.story("Новый OTF с именем без пробелов появляется в v2-списке")
@pytest.mark.ui
def test_otf_without_filename_spaces_is_listed(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    before = _user_font_ids(api_client, auth_token)
    _open_style_settings(authed_page, ui_base_url, custom_font_presentation)
    _select_style(authed_page, STYLE_MAIN)
    authed_page.locator("#loadFont").set_input_files(str(PLAIN_OTF_FILE))
    expect(authed_page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)
    assert _user_font_ids(api_client, auth_token) - before, "шрифт не появился в v2 API"


@allure.feature("Editor fonts")
@allure.story("Валидный OTF с пробелами в имени появляется в v2-списке")
@pytest.mark.ui
def test_otf_with_filename_spaces_is_listed(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    before = _user_font_ids(api_client, auth_token)
    _open_style_settings(authed_page, ui_base_url, custom_font_presentation)
    _select_style(authed_page, STYLE_MAIN)
    authed_page.locator("#loadFont").set_input_files({
        "name": "Source Serif 4 Regular.otf",
        "mimeType": "font/otf",
        "buffer": PLAIN_OTF_FILE.read_bytes(),
    })
    expect(authed_page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)
    assert _user_font_ids(api_client, auth_token) - before, "шрифт не появился в v2 API"


@allure.feature("Editor fonts")
@allure.story("FOT Carat с неверным расширением сообщает причину отказа")
@pytest.mark.ui
@pytest.mark.parametrize("filename", ["mismatch-ttf-content-as-otf.otf", "mismatchttfcontentasotf.otf"])
def test_fot_carat_format_mismatch_is_reported(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
    filename: str,
) -> None:
    before = _user_font_ids(api_client, auth_token)
    _open_style_settings(authed_page, ui_base_url, custom_font_presentation)
    _select_style(authed_page, STYLE_MAIN)
    with authed_page.expect_response(
        lambda response: "/api/v1/fonts" in response.url and response.request.method == "POST",
        timeout=SLOW,
    ) as upload:
        authed_page.locator("#loadFont").set_input_files({
            "name": filename,
            "mimeType": "font/otf",
            "buffer": SPACED_OTF_FILE.read_bytes(),
        })
    response = upload.value
    payload = response.json()
    assert response.status == 200 and payload.get("success") is False
    reason = payload.get("error")
    assert isinstance(reason, str) and "ttf" in reason.lower() and "otf" in reason.lower()
    expect(authed_page.get_by_text(reason, exact=True)).to_be_visible(timeout=SLOW)
    assert _user_font_ids(api_client, auth_token) == before


@allure.feature("Editor fonts")
@allure.story(
    "Применение OTF-шрифта и отмена настроек оставляют консоль чистой"
)
@pytest.mark.ui
def test_otf_font_console_is_clean_after_cancel(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    page = authed_page
    _open_style_settings(page, ui_base_url, custom_font_presentation)
    _select_style(page, STYLE_MAIN)

    console_errors: list[str] = []
    page.on(
        "console",
        lambda message: console_errors.append(message.text)
        if message.type == "error"
        else None,
    )

    expect(page.get_by_text("Загрузка шрифта", exact=True)).to_be_visible(timeout=SLOW)
    page.locator("#loadFont").set_input_files(str(OTF_FILE))
    expect(page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)

    page.get_by_role("button", name="Отмена", exact=True).first.click()
    # Даём приложению проявить ошибки отмены (в т.ч. отложенные).
    page.wait_for_timeout(8_000)

    allure.attach(
        "\n".join(console_errors) or "(пусто)",
        name="console-after-cancel-otf",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert not console_errors, console_errors[:3]


IDB_DB = "SliderFonts"
IDB_STORE = "UserFonts"
BROKEN_BYTES = 548  # размер, которым воспроизводится «наполовину загруженный» шрифт

_IDB_READ = """
async ([dbName, storeName, key, mode]) => {
    const request = indexedDB.open(dbName);
    const db = await new Promise((resolve, reject) => {
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
    });
    const getValue = () => new Promise((resolve, reject) => {
        const tx = db.transaction(storeName, 'readonly').objectStore(storeName).get(key);
        tx.onsuccess = () => resolve(tx.result || null);
        tx.onerror = () => reject(tx.error);
    });
    if (mode === 'size') {
        const value = await getValue();
        return value && value.byteLength ? value.byteLength : null;
    }
    const current = await getValue();
    if (!current) return {truncated: false, reason: 'no font in idb'};
    const slice = current.slice(0, 548);
    const put = await new Promise((resolve, reject) => {
        const tx = db.transaction(storeName, 'readwrite').objectStore(storeName).put(slice, key);
        tx.onsuccess = () => resolve(true);
        tx.onerror = () => reject(tx.error);
    });
    return {truncated: Boolean(put)};
}
"""


def _idb_font_size(page: Page, family: str) -> int | None:
    return page.evaluate(_IDB_READ, [IDB_DB, IDB_STORE, family, "size"])


def _idb_truncate_font(page: Page, family: str) -> dict:
    return page.evaluate(_IDB_READ, [IDB_DB, IDB_STORE, family, "truncate"])


def _wait_idb_size(page: Page, family: str, predicate, timeout_ms: int = SLOW) -> int:
    deadline = page.evaluate("timeout => Date.now() + timeout", timeout_ms)
    last: int | None = None
    while page.evaluate("deadline => Date.now() < deadline", deadline):
        last = _idb_font_size(page, family)
        if last is not None and predicate(last):
            return last
        page.wait_for_timeout(500)
    raise AssertionError(f"IDB {family}: размер {last} не достиг ожидаемого состояния")


@allure.feature("Editor fonts")
@allure.story("Повреждённый шрифт в IDB восстанавливается после перезагрузки")
@pytest.mark.ui
def test_custom_font_broken_idb_is_recovered_after_reload(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    page = authed_page
    presentation_id = custom_font_presentation

    # Подготовка: шрифт загружен и применён к стилю «Основной текст».
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_style(page, STYLE_MAIN)
    expect(page.get_by_text("Загрузка шрифта", exact=True)).to_be_visible(timeout=SLOW)
    page.locator("#loadFont").set_input_files(str(FONT_FILE))
    expect(page.get_by_text(FONT_ADDED, exact=True)).to_be_visible(timeout=SLOW)
    font_section = page.locator('[title="Текст"]').first
    family_trigger = font_section.locator('[class*="selectTrigger"]').first
    family_trigger.click()
    page.get_by_title(f'"{CUSTOM_FAMILY}"', exact=True).last.click()
    expect(family_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)
    page.locator('[class*="header_box"] [class*="right_cont"] button').nth(1).click()

    with allure.step("Открыть редактор и дождаться шрифта в IDB"):
        page.goto(
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
            wait_until="domcontentloaded",
            timeout=150_000,
        )
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
        original_size = _wait_idb_size(page, CUSTOM_FAMILY, lambda size: size > BROKEN_BYTES)
        allure.attach(str(original_size), name="idb-size-before", attachment_type=allure.attachment_type.TEXT)

    with allure.step("Повредить шрифт в IDB (548 байт) и перезагрузить редактор"):
        result = _idb_truncate_font(page, CUSTOM_FAMILY)
        assert result.get("truncated"), f"не удалось повредить шрифт: {result}"
        assert _idb_font_size(page, CUSTOM_FAMILY) == BROKEN_BYTES
        page.reload(wait_until="domcontentloaded", timeout=150_000)
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)

    with allure.step("Восстановление: шрифт перечитан с сервера"):
        restored_size = _wait_idb_size(page, CUSTOM_FAMILY, lambda size: size > BROKEN_BYTES)
        allure.attach(
            f"before={original_size} broken={BROKEN_BYTES} restored={restored_size}",
            name="idb-recovery",
            attachment_type=allure.attachment_type.TEXT,
        )
        assert restored_size > BROKEN_BYTES
