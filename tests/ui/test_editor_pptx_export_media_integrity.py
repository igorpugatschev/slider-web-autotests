"""Экспорт PPTX: целостность медиа-пакета на реальной презентации olddev.

Пользовательский путь: открыть существующую копию презентации в редакторе и
экспортировать PPTX штатной кнопкой. Подготовка данных через API/БД не
выполняется; presentation JSON читается только для инвентаря ожидаемых медиа.
Открытие результата в самом PowerPoint остаётся отдельной ручной проверкой.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import get_presentation_json

logger = logging.getLogger(__name__)

PRESENTATION_ID = 21575
SLOW = 150_000
ARTIFACTS = Path(".reports/qa-29330")


@pytest.mark.ui
def test_exported_pptx_media_package_is_consistent_and_repeatable(
    authed_page: Page, ui_base_url: str, api_client, auth_token, tmp_path: Path
) -> None:
    """Смешанные медиа (webp/png/svg) экспортируются дважды без битого пакета.

    Проверяются множество медиа-элементов, крупная и малая непустые части.
    """
    payload = get_presentation_json(api_client, auth_token, PRESENTATION_ID)
    webp_sources = {
        match.rstrip("\"',")
        for match in re.findall(r"[^\"'\s]+\.webp(?:[?#][^\"'\s]*)?", json.dumps(payload, ensure_ascii=False), re.I)
    }
    expected_webp = len(webp_sources)
    logger.info("уникальные webp-источники в 21575: %s", expected_webp)
    assert expected_webp > 0, "презентация 21575 больше не содержит webp: нужен другой UI-фикстур"

    page = authed_page
    page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={PRESENTATION_ID}",
        wait_until="domcontentloaded",
        timeout=SLOW,
    )
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)

    extensions_by_attempt = []
    sizes = []
    for attempt in (1, 2):
        target = tmp_path / f"media-export-{attempt}.pptx"
        export_button = page.get_by_test_id("export-btn")
        expect(export_button).to_be_visible(timeout=15_000)
        export_button.click(trial=True)
        export_button.click()
        save_pptx = page.get_by_text("Сохранить PPTX", exact=True)
        expect(save_pptx).to_have_count(1)
        with page.expect_download(timeout=120_000) as download_info:
            save_pptx.click()
        download_info.value.save_as(target)

        with zipfile.ZipFile(target) as archive:
            assert archive.testzip() is None, "повреждённая часть ZIP-архива"
            members = set(archive.namelist())
            content_types = archive.read("[Content_Types].xml").decode("utf-8")
            media = sorted(name for name in members if name.startswith("ppt/media/"))
            relationships = {
                name: archive.read(name).decode("utf-8")
                for name in members
                if name.endswith(".rels")
            }
            slides = {
                name: archive.read(name).decode("utf-8", "replace")
                for name in members
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
            }
            media_sizes = {name: archive.getinfo(name).file_size for name in media}
            sizes.extend(media_sizes.values())

        assert media, "в экспортированном PPTX нет медиа-частей"
        extensions = Counter(name.rsplit(".", 1)[-1].lower() for name in media)
        for part in media:
            extension = part.rsplit(".", 1)[-1].lower()
            assert (f'Extension="{extension}"' in content_types
                    or f'PartName="/{part}"' in content_types), f"медиа без content type: {part}"

        for rels_name, rels in relationships.items():
            base_dir = posixpath.dirname(rels_name.replace("_rels/", "").removesuffix(".rels"))
            for relationship_target in re.findall(r'Target="([^"]+)"', rels):
                if "/media/" not in relationship_target:
                    continue
                resolved = posixpath.normpath(posixpath.join(base_dir, relationship_target))
                assert resolved in members, f"висячая медиа-ссылка {relationship_target} из {rels_name}"

        for slide_name, slide_xml in slides.items():
            rels_name = posixpath.join(posixpath.dirname(slide_name), "_rels", posixpath.basename(slide_name) + ".rels")
            relationship_ids = set(re.findall(r'Id="([^"]+)"', relationships.get(rels_name, "")))
            used_ids = set(re.findall(r'r:(?:embed|link)="([^"]+)"', slide_xml))
            assert used_ids <= relationship_ids, (
                f"{slide_name}: ссылки без связи {sorted(used_ids - relationship_ids)}"
            )
        assert len(media) >= 40, f"медиа-частей слишком мало для множества медиа: {len(media)}"
        assert max(media_sizes.values()) >= 1_000_000, (
            f"нет крупного изображения среди медиа: max={max(media_sizes.values())}"
        )
        assert 0 < min(media_sizes.values()) < 1_000, (
            f"нет малой, но непустой медиа-части: min={min(media_sizes.values())}"
        )
        assert {"webp", "png", "svg"} <= set(extensions), f"неполный смешанный набор медиа: {dict(extensions)}"
        exported_webp = extensions.get("webp", 0)
        assert exported_webp == expected_webp, (
            f"экспортировано webp {exported_webp}, а в presentation JSON уникальных источников {expected_webp}"
        )
        webp_parts = [name for name in media if name.lower().endswith(".webp")]
        assert webp_parts and all(media_sizes[name] > 0 for name in webp_parts), (
            f"пустые webp-части: {[name for name in webp_parts if not media_sizes[name]]}"
        )
        if attempt == 1:
            ARTIFACTS.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, ARTIFACTS / "media-export.pptx")
            (ARTIFACTS / "media-sizes.json").write_text(
                json.dumps(media_sizes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        logger.info("экспорт %s: медиа %s; webp-частей %s", attempt, dict(extensions), len(webp_parts))
        extensions_by_attempt.append(extensions)

    assert extensions_by_attempt[0] == extensions_by_attempt[1], (
        f"повторный экспорт изменил набор медиа: {extensions_by_attempt[0]} vs {extensions_by_attempt[1]}"
    )
    assert min(sizes) > 0
    logger.info("медиа-байты: min=%s max=%s; webp-частей=%s",
                min(sizes), max(sizes), extensions_by_attempt[0].get("webp", 0))
