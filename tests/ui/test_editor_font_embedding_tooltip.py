"""29364: подсказка настройки внедрения шрифтов при экспорте PPTX."""

import os

import allure
import pytest
from playwright.sync_api import expect

from tests.ui.test_editor_chart_style_settings import _create_presentation_from_template
from tests.ui.test_editor_export_embed_fonts import (
    EMBED_INPUT, _embedded_typefaces, _export_pptx, _members, _open_export_settings_modal,
    _presentation_xml, _set_embed_fonts,
)


@pytest.mark.ui
@allure.story('Подсказка о лицензии шрифта в настройках экспорта')
def test_font_embedding_tooltip_matches_design_and_hides(authed_page, ui_base_url):
    page = authed_page
    _create_presentation_from_template(page, ui_base_url)
    _open_export_settings_modal(page)
    section = page.locator('fieldset[aria-label="fonts-embedding"]')
    section.locator('.tooltip-trigger').hover()
    tooltip = page.locator('.tooltip-box').filter(has_text='Перед экспортом рекомендуем проверить')
    expect(tooltip).to_be_visible()
    expect(tooltip).to_contain_text('редактировать без их установки')
    expect(tooltip).to_have_css('font-size', '12px')
    expect(tooltip).to_have_css('border-radius', '16px')
    box = tooltip.bounding_box()
    assert box and box['width'] == pytest.approx(281, abs=1)
    page.get_by_role('button', name='Отмена').hover()
    expect(tooltip).to_be_hidden()
    # Figma 14757:276992, Tooltip/Default 16287:213065, высота с двумя абзацами.
    assert box['height'] == pytest.approx(126, abs=1), box


@pytest.fixture
def mixed_font_editor(authed_page, ui_base_url):
    """Своя UI-копия шаблона: Montserrat + список с ограниченным Qarz Regular."""
    identifier = os.environ.get('QA_MIXED_FONT_PRESENTATION_ID', '')
    if not identifier.isdecimal():
        pytest.skip('Нужен QA_MIXED_FONT_PRESENTATION_ID своей копии со стилем списка Qarz')
    page = authed_page
    page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
    page.locator(f'a[href$="edit_pres?presentation_id={identifier}"]').first.click(timeout=30000)
    expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
    _open_export_settings_modal(page)
    warning = page.locator('fieldset[aria-label="fonts-embedding"]').get_by_role('status')
    expect(warning).to_contain_text('Некоторые шрифты нельзя внедрить')
    return page, warning


@pytest.mark.ui
@allure.story('Предупреждение в смешанной презентации')
def test_restricted_font_warning_matches_design(mixed_font_editor):
    _, warning = mixed_font_editor
    expect(warning).to_have_css('color', 'rgb(255, 65, 59)')
    expect(warning).to_have_css('font-size', '10px')
    expect(warning).to_have_css('line-height', '10px')


@pytest.mark.ui
@allure.story('Экспорт смешанной презентации')
def test_mixed_font_export_embeds_only_permitted_families(mixed_font_editor, tmp_path):
    page, _ = mixed_font_editor
    expect(page.locator(EMBED_INPUT)).to_be_enabled(timeout=30000)

    initial = page.locator(EMBED_INPUT).is_checked()
    _set_embed_fonts(page, True)
    try:
        path = tmp_path / 'mixed.pptx'
        _export_pptx(page, path)
        families = set(_embedded_typefaces(_presentation_xml(path)))
        # В этой копии выбран Montserrat; конкретное начертание Bold
        # пользователь в данном сценарии не применяет.
        assert 'Montserrat' in families, families
        assert not any('Qarz' in name for name in families), families
        font_parts = [name for name in _members(path) if name.endswith('.fntdata')]
        assert len(font_parts) == len(families), (font_parts, families)
    finally:
        if not initial:
            _open_export_settings_modal(page)
            _set_embed_fonts(page, False)
