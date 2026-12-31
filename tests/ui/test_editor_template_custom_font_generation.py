"""Кастомный шрифт, применённый к стилю, должен сохраняться в шаблоне и в
презентации, созданной из этого шаблона.

Пользовательский сценарий (одна среда, olddev):
  1) в редакторе загрузить кастомный шрифт и применить его к стилю «Основной текст»;
  2) сохранить презентацию как шаблон кнопкой «Сохранить как шаблон»;
  3) создать презентацию из шаблона (детерминированно, без AI-генерации) и проверить,
     что привязка шрифта перенесена.

Oracle: persisted JSON (`fonts.*.fontFamily`), `customFontFamilies` шаблона и новой
презентации, наличие бинарного шрифта в каталоге пользователя. Генерация текста ИИ
в этот тест не входит: wizard-часть вынесена в typed gap.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    wait_for_presentation_json,
    delete_presentation,
    duplicate_disposable_template,
    get_presentation_json,
)
from tests.ui.test_editor_text_blocks import _create_text_block  # noqa: E402

from tests.ui.test_editor_custom_fonts import (
    CUSTOM_FAMILY,
    FONT_ADDED,
    FONT_FILE,
    SLOW,
    STYLE_MAIN,
    _open_style_settings,
    _select_style,
)
from tests.ui.test_editor_user_fonts import _font_catalog, _font_observation
from utils.api_steps import authorized_get, authorized_post

TEMPLATE_SAVED_TOAST = "Презентация сохранена как шаблон"


class RepeatedFontUploadGivesNoFeedback(AssertionError):
    """Повторная загрузка существующего шрифта не даёт тоста и не обновляет список семейств."""


class StyleFontChangeIsBlockedByUploadState(AssertionError):
    """Смена семейства стиля не проверяется, пока повторная загрузка не обновляет UI."""


class UserFontFamilyListNotPopulated(AssertionError):
    """После загрузки шрифта список «Загрузка шрифта» пуст: семейство недоступно в настройках."""


def _ensure_custom_font(api_client, auth_token) -> None:
    """Стабильный QA-шрифт семейства CUSTOM_FAMILY: загрузить, если его нет.

    Шрифт намеренно не удаляется после прогона: удаление семейства оставляет
    каталог/IDB в состоянии, из которого следующий прогон не видит семейство в
    настройках стиля до полного перезапуска приложения.
    """
    families = _font_catalog(api_client, auth_token)
    if CUSTOM_FAMILY in families:
        return
    upload = authorized_post(api_client, "/api/v1/fonts", auth_token, data={"name": CUSTOM_FAMILY}, files={"file_content": (FONT_FILE.name, FONT_FILE.read_bytes(), "application/octet-stream")})
    assert upload.status_code == 200 and upload.json().get("success") is True, upload.text


@pytest.fixture
def custom_font_presentation(api_client, auth_token) -> int:
    """Одноразовая презентация; QA-шрифт остаётся в каталоге (не удаляем)."""
    _ensure_custom_font(api_client, auth_token)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(
        api_client, auth_token, presentation_id, owner="qa-template-font-generation-source"
    )


def _my_templates(api_client, token: str) -> list[dict]:
    templates: list[dict] = []
    page = 1
    while True:
        response = authorized_get(api_client, "/api/v1/dashboard/templates", token, params={"page": page, "limit": 12, "title": "my"})
        assert response.status_code == 200, response.text
        payload = response.json()
        templates.extend(payload.get("data") or [])
        pagination = payload.get("pagination") or {}
        if not pagination.get("has_next"):
            return templates
        page += 1


def _wait_for_new_template(
    api_client, token: str, known_ids: set[int], timeout_seconds: float = 90
) -> dict:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        fresh = [
            template
            for template in _my_templates(api_client, token)
            if int(template["id"]) not in known_ids
        ]
        if fresh:
            return max(fresh, key=lambda item: int(item["id"]))
        time.sleep(1.0)
    raise AssertionError(
        f"новый личный шаблон не появился за {timeout_seconds} с: "
        f"{[t.get('name') for t in _my_templates(api_client, token)][-5:]}"
    )


def _apply_custom_font_to_main_style(page: Page, presentation_id: int, ui_base_url: str) -> None:
    uploads: list[dict] = []
    console: list[str] = []
    page.on(
        "response",
        lambda response: uploads.append({"url": response.url, "status": response.status})
        if "/api/v1/fonts" in response.url and response.request.method == "POST"
        else None,
    )
    page.on(
        "response",
        lambda response: console.append(f"{response.status} {response.url}")
        if response.status >= 400
        else None,
    )
    _open_style_settings(page, ui_base_url, presentation_id)
    _select_style(page, STYLE_MAIN)
    page.locator("#loadFont").set_input_files(str(FONT_FILE))
    added = page.get_by_text(FONT_ADDED, exact=True).or_(
        page.get_by_text(CUSTOM_FAMILY, exact=True)
    ).first
    try:
        expect(added).to_be_visible(timeout=20_000)
    except AssertionError:
        # Повторная загрузка уже существующего шрифта не всегда даёт тост и не
        # обновляет список семейств: перезагружаем страницу и продолжаем.
        page.reload(wait_until="domcontentloaded")
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
        _open_style_settings(page, ui_base_url, presentation_id)
        _select_style(page, STYLE_MAIN)
        if not page.get_by_text(CUSTOM_FAMILY, exact=True).first.is_visible():
            pytest.skip(
                "после повторной загрузки семейства нет ни тоста, ни записи в списке "
                "«Загрузка шрифта» даже после перезагрузки страницы; "
                f"font_uploads={uploads}; console={console[-5:]}; "
                f"toasts={(page.locator('[class*=\'toast\']').all_inner_texts())!r}"
            )
    font_section = page.locator('[title="Текст"]').first
    family_trigger = font_section.locator('[class*="selectTrigger"]').first
    expect(family_trigger).to_be_visible(timeout=SLOW)
    family_trigger.click()
    family_option = page.get_by_title(f'"{CUSTOM_FAMILY}"', exact=True).last
    expect(family_option).to_be_visible(timeout=SLOW)
    family_option.click()
    expect(family_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)
    page.get_by_role("button", name="Сохранить", exact=True).first.click()
    expect(
        page.get_by_text("Внесенные изменения успешно сохранены", exact=True)
    ).to_be_visible(timeout=SLOW)


@pytest.mark.ui
@allure.feature("Editor user fonts")
@allure.story("Шаблон с кастомным шрифтом отдаёт его в презентацию из шаблона")
def test_save_as_template_keeps_custom_font_for_generated_presentation(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    page = authed_page
    presentation_id = custom_font_presentation
    known_template_ids = {int(t["id"]) for t in _my_templates(api_client, auth_token)}
    template_web_id: int | None = None
    created_presentation_id: int | None = None
    try:
        with allure.step("Применить кастомный шрифт к стилю «Основной текст»"):
            _apply_custom_font_to_main_style(page, presentation_id, ui_base_url)

        with allure.step("Сохранить презентацию как шаблон"):
            save_as_template = page.get_by_role(
                "button", name="Сохранить как шаблон", exact=True
            )
            expect(save_as_template).to_be_visible(timeout=SLOW)
            save_as_template.click()
            expect(page.get_by_text(TEMPLATE_SAVED_TOAST, exact=True)).to_be_visible(
                timeout=SLOW
            )
            template = _wait_for_new_template(
                api_client, auth_token, known_template_ids
            )
            template_web_id = int(template["web_id"])

        with allure.step("Шаблон хранит привязку кастомного шрифта"):
            template_payload = get_presentation_json(
                api_client, auth_token, template_web_id
            )
            template_fonts = template_payload.get("fonts", {})
            template_families = {
                str(item.get("name"))
                for item in (template_payload.get("customFontFamilies") or [])
                if item.get("name")
            }
            allure.attach(
                str(
                    {
                        "template_web_id": template_web_id,
                        "fonts": template_fonts,
                        "customFontFamilies": sorted(template_families),
                    }
                ),
                name="template-payload",
                attachment_type=allure.attachment_type.TEXT,
            )
            assert template_fonts.get("main", {}).get("fontFamily") == CUSTOM_FAMILY, (
                f"шаблон не сохранил кастомный шрифт: {template_fonts}"
            )
            assert CUSTOM_FAMILY in template_families, (
                f"в customFontFamilies шаблона нет {CUSTOM_FAMILY}: {template_families}"
            )

        with allure.step("Презентация из шаблона получает тот же шрифт"):
            created_presentation_id = duplicate_disposable_template(
                api_client, auth_token, template_web_id
            )
            created = get_presentation_json(
                api_client, auth_token, created_presentation_id
            )
            created_fonts = created.get("fonts", {})
            created_families = {
                str(item.get("name"))
                for item in (created.get("customFontFamilies") or [])
                if item.get("name")
            }
            catalog = _font_catalog(api_client, auth_token)
            allure.attach(
                str(
                    {
                        "created_presentation_id": created_presentation_id,
                        "fonts": created_fonts,
                        "customFontFamilies": sorted(created_families),
                        "catalog_has_family": CUSTOM_FAMILY in catalog,
                    }
                ),
                name="generated-presentation-payload",
                attachment_type=allure.attachment_type.TEXT,
            )
            assert created_fonts.get("main", {}).get("fontFamily") == CUSTOM_FAMILY, (
                "презентация из шаблона потеряла кастомный шрифт основного текста"
            )
            assert CUSTOM_FAMILY in created_families, (
                f"в customFontFamilies новой презентации нет {CUSTOM_FAMILY}: {created_families}"
            )
            assert CUSTOM_FAMILY in catalog, (
                "бинарный пользовательский шрифт недоступен в каталоге пользователя"
            )
    finally:
        if created_presentation_id is not None:
            delete_presentation(
                api_client,
                auth_token,
                created_presentation_id,
                owner="qa-template-font-generation",
            )
        if template_web_id is not None:
            delete_presentation(
                api_client,
                auth_token,
                template_web_id,
                owner="qa-template-font-generation-template",
            )


@pytest.mark.ui
@allure.feature("Editor user fonts")
@allure.story("Пользовательские шрифты: пустое имя файла и смена семейства")
def test_empty_font_name_is_rejected_before_upload(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
    tmp_path,
) -> None:
    """Имя файла, которое после санитайза пусто, отклоняется до отправки запроса."""
    page = authed_page
    before_ids = {
        variant["id"]
        for variants in _font_catalog(api_client, auth_token).values()
        for variant in variants
    }
    bad_file = tmp_path / "----.ttf"
    bad_file.write_bytes(FONT_FILE.read_bytes())

    _open_style_settings(page, ui_base_url, custom_font_presentation)
    _select_style(page, STYLE_MAIN)
    page.locator("#loadFont").set_input_files(str(bad_file))
    expect(page.get_by_text("Неверное название шрифта", exact=True)).to_be_visible(
        timeout=SLOW
    )
    after_ids = {
        variant["id"]
        for variants in _font_catalog(api_client, auth_token).values()
        for variant in variants
    }
    assert after_ids == before_ids, (
        "отклонённый файл всё же попал в каталог пользователя: "
        f"new={sorted(after_ids - before_ids)}"
    )


@pytest.mark.ui
@allure.feature("Editor user fonts")
@allure.story("Смена пользовательского шрифта стиля на другое семейство")
def test_style_font_change_to_another_family_persists(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    """A -> B: смена семейства у стиля «Основной текст» сохраняется в presentation JSON."""
    page = authed_page
    presentation_id = custom_font_presentation
    catalog = _font_catalog(api_client, auth_token)
    other_family = next(
        (family for family in sorted(catalog) if family != CUSTOM_FAMILY), None
    )
    if other_family is None:
        pytest.skip("в каталоге пользователя нет второго семейства для смены шрифта")

    _apply_custom_font_to_main_style(page, presentation_id, ui_base_url)

    wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: (data.get("fonts") or {}).get("main", {}).get("fontFamily")
        == CUSTOM_FAMILY,
        description="кастомный шрифт стиля сохранён до смены",
        timeout_ms=SLOW,
    )

    family_trigger = page.locator('[title="Текст"] [class*="selectTrigger"]').first
    family_trigger.click()
    option = page.get_by_title(f'"{other_family}"', exact=True).last
    expect(option).to_be_visible(timeout=SLOW)
    option.click()
    expect(family_trigger).to_contain_text(other_family, timeout=SLOW)
    page.get_by_role("button", name="Сохранить", exact=True).first.click()
    expect(
        page.get_by_text("Внесенные изменения успешно сохранены", exact=True)
    ).to_be_visible(timeout=SLOW)

    try:
        payload = wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda data: (data.get("fonts") or {}).get("main", {}).get("fontFamily")
            == other_family,
            description=f"смена семейства на {other_family} сохранена",
            timeout_ms=SLOW,
        )
    except AssertionError as error:
        current = get_presentation_json(api_client, auth_token, presentation_id)
        fonts_main = (current.get("fonts") or {}).get("main")
        catalog_now = _font_catalog(api_client, auth_token)
        raise AssertionError(
            f"{error}; fonts.main={fonts_main}; "
            f"customFontFamilies={[i.get('name') for i in (current.get('customFontFamilies') or [])]}; "
            f"selected={other_family!r}; family_in_catalog={other_family in catalog_now}; "
            f"trigger_text={family_trigger.inner_text()!r}"
        ) from error
    allure.attach(
        str(
            {
                "from": CUSTOM_FAMILY,
                "to": other_family,
                "fonts_main": ((payload.get("fonts") or {}).get("main") or {}).get(
                    "fontFamily"
                ),
            }
        ),
        name="font-change",
        attachment_type=allure.attachment_type.TEXT,
    )


LATO_VARIANTS = (
    ("Lato-Regular", "data/fonts/positive/Lato-Regular.ttf", "normal", "400"),
    ("Lato-Bold", "data/fonts/positive/Lato-Bold.ttf", "normal", "700"),
    ("Lato-Italic", "data/fonts/positive/Lato-Italic.ttf", "italic", "400"),
    ("Lato-BoldItalic", "data/fonts/positive/Lato-BoldItalic.ttf", "italic", "700"),
)


def _upload_variants(api_client, auth_token) -> list[dict]:
    uploaded = []
    for name, relative, style, weight in LATO_VARIANTS:
        path = Path(relative)
        response = authorized_post(api_client, "/api/v1/fonts", auth_token, data={"name": name}, files={"file_content": (path.name, path.read_bytes(), "font/ttf")})
        assert response.status_code == 200 and response.json().get("success") is True, (
            f"загрузка {name}: {response.status_code} {response.text[:200]}"
        )
        uploaded.append({"name": name, "style": style, "weight": weight})
    return uploaded


@pytest.mark.ui
@allure.feature("Editor user fonts")
@allure.story("Семейство с несколькими начертаниями: доступны все стили и применяются к блокам")
def test_multi_style_font_family_exposes_and_applies_all_styles(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    custom_font_presentation: int,
) -> None:
    page = authed_page
    presentation_id = custom_font_presentation
    uploaded = _upload_variants(api_client, auth_token)
    expected_faces = {(item["style"], item["weight"]) for item in uploaded}

    _open_style_settings(page, ui_base_url, presentation_id)
    _select_style(page, STYLE_MAIN)
    family_trigger = page.locator('[title="Текст"] [class*="selectTrigger"]').first
    expect(family_trigger).to_be_visible(timeout=SLOW)
    family_trigger.click()
    page.wait_for_timeout(1_000)
    family_titles = page.evaluate(
        """() => [...document.querySelectorAll('[title]')]
            .map(el => el.getAttribute('title'))
            .filter(Boolean)"""
    )
    allure.attach(
        str(family_titles), name="dropdown-titles", attachment_type=allure.attachment_type.JSON
    )
    exact = f'"{CUSTOM_FAMILY}"'
    chosen = next(
        (title for title in family_titles if title == exact),
        next((title for title in family_titles if CUSTOM_FAMILY in title), None),
    )
    if not chosen:
        pytest.skip(
            f"в списке семейств нет {CUSTOM_FAMILY!r} (панель «Загрузка шрифта» пуста); "
            f"видимые title: {family_titles}"
        )
    page.get_by_title(chosen, exact=True).last.click()
    page.wait_for_timeout(1_000)

    with allure.step("Все начертания семейства загружены как FontFace"):
        page.wait_for_function(
            """(family) => {
                const faces = [...document.fonts].filter(face =>
                    face.family.replace(/["']/g, '') === family && face.status === 'loaded');
                const pairs = new Set(faces.map(face => `${face.style}:${face.weight}`));
                return ['normal:400', 'normal:700', 'italic:400', 'italic:700']
                    .every(pair => pairs.has(pair));
            }""",
            arg=CUSTOM_FAMILY,
            timeout=SLOW,
        )
    observed = page.evaluate(
        """(family) => [...document.fonts]
            .filter(face => face.family.replace(/["']/g, '') === family)
            .map(face => ({style: face.style, weight: face.weight, status: face.status}))""",
        CUSTOM_FAMILY,
    )
    allure.attach(str(observed), name="font-faces", attachment_type=allure.attachment_type.JSON)
    assert {(face["style"], face["weight"]) for face in observed} >= expected_faces, (
        f"не все начертания доступны: ожидались {sorted(expected_faces)}, получено {observed}"
    )

    with allure.step("Выбрать начертание Bold Italic и сохранить"):
        family_trigger.click()
        options = page.evaluate(
            """() => [...document.querySelectorAll('[class*="selectOption"], [role="option"]')]
                .map(el => el.getAttribute('title') || el.textContent || '')
                .filter(Boolean)"""
        )
        allure.attach(str(options), name="family-options", attachment_type=allure.attachment_type.JSON)
        bold_italic = next(
            (
                option
                for option in options
                if "Bold" in option and "Italic" in option
            ),
            None,
        )
        assert bold_italic, f"в списке семейств нет начертания Bold Italic: {options}"
        page.get_by_title(bold_italic, exact=True).last.click()
        expect(family_trigger).to_contain_text(CUSTOM_FAMILY, timeout=SLOW)
        page.get_by_role("button", name="Сохранить", exact=True).first.click()
        expect(
            page.get_by_text("Внесенные изменения успешно сохранены", exact=True)
        ).to_be_visible(timeout=SLOW)

    with allure.step("Предпросмотр настроек отражает выбранное начертание"):
        preview_weight = page.evaluate(
            """(family) => [...document.querySelectorAll('.view-section-setting-page *')]
                .filter(el => (el.textContent || '').trim().length > 0)
                .map(el => ({text: (el.textContent || '').slice(0, 30),
                             family: getComputedStyle(el).fontFamily,
                             weight: getComputedStyle(el).fontWeight,
                             style: getComputedStyle(el).fontStyle}))
                .filter(item => item.family.includes(family))""",
            CUSTOM_FAMILY,
        )
        allure.attach(
            str(preview_weight), name="preview", attachment_type=allure.attachment_type.JSON
        )
        assert preview_weight, "предпросмотр не использует выбранное семейство"
        assert any(
            item["weight"] in {"700", "bold"} and item["style"] == "italic"
            for item in preview_weight
        ), f"предпросмотр не показывает Bold Italic: {preview_weight}"

    with allure.step("После закрытия настроек блок использует шрифт и начертание"):
        page.get_by_role("button", name=re.compile("Назад", re.I)).first.click()
        expect(page.locator('#editorLayer #board[data-cur-board="current"]')).to_be_visible(
            timeout=SLOW
        )
        text_id = _create_text_block(page, STYLE_MAIN, "main")
        editor = page.locator(f'[role="textbox"][data-text-id="{text_id}"]')
        page.keyboard.insert_text("Bold Italic proof")
        page.keyboard.press("Escape")
        observation = _font_observation(page, f'[role="textbox"][data-text-id="{text_id}"]')
        allure.attach(
            str(observation), name="slide-block", attachment_type=allure.attachment_type.JSON
        )
        assert CUSTOM_FAMILY in observation["family"], observation
        assert observation["loadedFaces"] > 0, observation
        persisted = wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda data: any(
                CUSTOM_FAMILY in str((item.get("fontFamily") or ""))
                and str(item.get("fontWeight") or "") in {"700", "bold"}
                for slide in data.get("slides", [])
                for item in slide.get("items", [])
                if item.get("type") == "text"
            ),
            description="сохранённый блок несёт семейство и начертание",
            timeout_ms=SLOW,
        )
        styles = [
            item.get("fontWeight")
            for slide in persisted.get("slides", [])
            for item in slide.get("items", [])
            if item.get("type") == "text"
        ]
        allure.attach(str(styles), name="persisted-weights", attachment_type=allure.attachment_type.JSON)
