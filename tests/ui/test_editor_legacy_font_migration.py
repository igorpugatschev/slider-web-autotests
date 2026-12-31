"""Открытие подлинной рабочей копии InterRegular/InterMedium; Bitrix 29360."""
import os
import re
from copy import deepcopy
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from config.settings import get_copy_secret
from tests.test_presentation_copy import COPY_URL, _copy_body, _recent_inventory_ids
from tests.ui.editor_content_helpers import (
    delete_presentation,
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.editor_regression_helpers import open_owned_editor, presentation_is_absent
from tests.ui.test_editor_pptx_text_fidelity import NS, _download_pptx
from utils.api_steps import authorized_post


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
def test_legacy_inter_styles_survive_open_export_and_reload(
    authed_page, ui_base_url, api_client, auth_token, tmp_path, qa_owned_resources, request,
):
    """Открывать только новую копию: первый вход уже может запустить миграцию."""
    multi_family = os.getenv("QA_LEGACY_MULTI_COPY_ID")
    identifier = multi_family or os.getenv("QA_LEGACY_INTER_COPY_ID")
    if not identifier:
        pytest.skip("Нужна свежая рабочая копия старой презентации с двумя начертаниями Inter")
    original = get_presentation_json(api_client, auth_token, int(identifier))
    aliases = {"ManropeBold", "ManropeRegular", "circe"} if multi_family else {"InterRegular", "InterMedium"}
    expected = {"Manrope", "Circe"} if multi_family else {"Inter"}
    legacy = {f["name"] for f in original["customFontFamilies"] if not f.get("sources") and f.get("url")}
    if not aliases <= legacy:
        pytest.skip("Копия не соответствует исходному формату; подготовить новую до открытия")
    style_families = {v["fontFamily"] for v in (original.get("fonts") or {}).values()
                      if isinstance(v, dict) and v.get("fontFamily")}
    page = authed_page
    # Dashboard duplicate сохраняет владельца исходника, а не текущего исполнителя.
    secret = get_copy_secret()
    if not secret:
        pytest.skip("Не настроено копирование исторических презентаций")
    before = _recent_inventory_ids(api_client, auth_token)
    response = authorized_post(api_client, COPY_URL, auth_token, json=_copy_body(int(identifier), secret))
    assert response.status_code == 200 and response.json().get("success") is True
    created = _recent_inventory_ids(api_client, auth_token) - before
    assert len(created) == 1 and int(identifier) not in created
    copy_id = created.pop()
    copied = get_presentation_json(api_client, auth_token, copy_id)
    assert len(copied["slides"]) == len(original["slides"])
    assert aliases <= {f["name"] for f in copied["customFontFamilies"]}
    qa_owned_resources.created("presentation", copy_id)

    def cleanup():
        qa_owned_resources.require_owned("presentation", copy_id)
        delete_presentation(api_client, auth_token, copy_id, owner="qa-29360-migration")
        assert presentation_is_absent(api_client, auth_token, copy_id)

    request.addfinalizer(cleanup)
    assert copied["customFontFamilies"] == original["customFontFamilies"]
    page.set_default_navigation_timeout(120_000)
    health = []
    page.on("response", lambda r: health.append(r.status) if urlparse(r.url).path == "/health" else None)
    page.on("requestfailed", lambda r: health.append(r.failure) if urlparse(r.url).path == "/health" else None)
    open_owned_editor(page, ui_base_url, copy_id)
    # Сохранение миграции может переключить редактор на рабочую копию с новым ID.
    effective_id = int(parse_qs(urlparse(page.url).query)["presentation_id"][0])
    assert effective_id == copy_id, "Редактор сменил ID: владение до изменения не подтверждено"
    total = len(get_presentation_json(api_client, auth_token, effective_id)["slides"])
    first_export = None
    for iteration in range(2):
        if iteration:
            page.reload(wait_until="domcontentloaded")
        thumbnails = page.locator("#list [data-order]")
        if not iteration:
            expect(thumbnails).to_have_count(total, timeout=90_000)
            thumbnails.last.click(button="right")
            page.get_by_text("Дублировать", exact=True).click()
            expect(thumbnails).to_have_count(total + 1, timeout=30_000)
            saved = wait_for_presentation_json(
                page, api_client, auth_token, effective_id,
                lambda document: len(document["slides"]) == total + 1,
                description="Дубликат последнего слайда сохранён на рабочей копии",
                timeout_ms=120_000,
            )
            families = {f["name"] for f in saved["customFontFamilies"] if f.get("sources")}
            saved_families = families
        expect(thumbnails).to_have_count(total + 1, timeout=90_000)
        expect(page.get_by_text("Продолжить офлайн", exact=True),
               f"Перед экспортом редактор офлайн, последние ответы /health: {health[-6:]}").to_be_hidden(timeout=15_000)
        output = tmp_path / f"inter-{iteration}.pptx"
        _download_pptx(page, output)
        with ZipFile(output) as archive:
            names = [f"ppt/slides/slide{i}.xml" for i in range(1, len(original["slides"]) + 1)]
            names += sorted(n for n in archive.namelist() if n.startswith("ppt/charts/chart") and n.endswith(".xml"))
            names += sorted(n for n in archive.namelist() if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"))
            current = []
            for name in names:
                slide = ElementTree.fromstring(archive.read(name))
                for run in slide.findall(".//a:r", NS):
                    text = run.findtext("a:t", namespaces=NS)
                    font = run.find("a:rPr/a:latin", NS)
                    if text and font is not None:
                        current.append((name, text, font.get("typeface"), run.find("a:rPr", NS).get("sz")))
        families = {row[2] for row in current}
        assert current, "В экспорте не найдено ни одного текстового фрагмента со шрифтом"
        if multi_family:
            assert expected <= saved_families, "Manrope и Circe должны мигрировать вместе"
        if saved_families:
            assert not aliases.intersection(families), sorted(families)
            assert {name.split(" ")[0] for name in families} <= saved_families, sorted(families)
            assert expected <= saved_families, sorted(saved_families)
        else:
            # Шрифт стиля не мигрировал в каталог: применяется сам шрифт настройки стиля (#1063870).
            assert all(any(name == fam or name.startswith(fam + " ") for fam in style_families)
                       for name in families), sorted(families)
        if iteration:
            assert current == first_export, "Повторное открытие изменило экспорт текста, семейства или размера"
        first_export = current


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
def test_corrupted_legacy_font_records_do_not_lose_text(
    authed_page, ui_base_url, api_client, auth_token, qa_owned_resources
):
    """Повреждённые записи шрифтов: typed fallback без молчаливой потери текста."""
    source = os.getenv("QA_LEGACY_RAW_ID")
    if not source:
        pytest.skip("Нужна исходная legacy-презентация: QA_LEGACY_RAW_ID")
    document = get_presentation_json(api_client, auth_token, int(source))

    def flat(value):
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return " ".join(flat(item) for item in value.values())
        if isinstance(value, list):
            return " ".join(flat(item) for item in value)
        return str(value or "")

    snippet = None
    for slide in document.get("slides") or []:
        for item in slide.get("items") or []:
            text = re.sub(r"<[^>]+>", " ", flat(item.get("value")))
            words = text.split()
            if len(words) >= 3:
                snippet = " ".join(words[:3])
                break
        if snippet:
            break
    corrupted = deepcopy(document)
    families = corrupted.get("customFontFamilies") or []
    assert families, "в legacy-документе нет customFontFamilies"
    families[0] = {"name": "BrokenLegacy"}
    families.append({"url": "broken-font-address"})
    for style in (corrupted.get("fonts") or {}).values():
        if isinstance(style, dict) and style.get("fontFamily"):
            style["fontFamily"] = "BrokenLegacy"
            break

    response = authorized_post(
        api_client, "/api/rest_presentation", auth_token,
        json={"id_pres": 0, "mode": "set", "api": corrupted, "cover": ""},
    )
    assert response.status_code == 200, response.text
    broken_id = response.json().get("presentation_id")
    assert type(broken_id) is int and broken_id > 0 and broken_id != int(source)
    qa_owned_resources.created("presentation", broken_id)

    page_errors = []
    authed_page.set_default_navigation_timeout(120_000)
    authed_page.on("pageerror", lambda error: page_errors.append(str(error)))
    try:
        open_owned_editor(authed_page, ui_base_url, broken_id)
        board = authed_page.locator('#board[data-cur-board="current"]')
        expect(board).to_be_visible(timeout=90_000)
        if snippet:
            expect(board).to_contain_text(snippet, timeout=90_000)
        else:
            expect(board).not_to_have_text("", timeout=90_000)
    finally:
        qa_owned_resources.require_owned("presentation", broken_id)
        delete_presentation(api_client, auth_token, broken_id, owner="qa-29360-corrupted")
        assert presentation_is_absent(api_client, auth_token, broken_id)
    assert not [error for error in page_errors if "JSON" in error or "Cannot read" in error], page_errors
