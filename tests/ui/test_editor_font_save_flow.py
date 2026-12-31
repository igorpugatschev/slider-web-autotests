"""28746: выбор семейства боковой панелью сохраняется и переносится в viewer."""
import json
import logging
import re
import pytest
from playwright.sync_api import expect, TimeoutError as PlaywrightTimeoutError
from tests.ui.test_editor_custom_fonts import (
    CUSTOM_FAMILY, FONT_FILE, STYLE_MAIN, SLOW, _open_style_settings,
    custom_font_presentation, _select_style,
)
from tests.ui import test_editor_user_fonts as user_font_checks
from tests.ui import test_editor_font_file_validation as validation_checks
from tests.ui.test_editor_user_fonts import _font_catalog, _font_observation
from tests.ui.test_editor_text_blocks import _create_text_block
from tests.ui.editor_content_helpers import wait_for_presentation_json, get_presentation_json, set_presentation_json

log = logging.getLogger(__name__)
MARKER = "мама МЫЛА РАму — Font Save 28746"

@pytest.mark.ui
@pytest.mark.parametrize("family", ["Arial Black", CUSTOM_FAMILY])
def test_sidebar_font_save_reopen_and_public(authed_page, ui_base_url, api_client, auth_token, custom_font_presentation, tmp_path, family):
    page = authed_page
    pid = custom_font_presentation
    errors = []
    results = {}
    prepared = get_presentation_json(api_client, auth_token, pid)
    prepared['customFontFamilies'] = []
    prepared['colors']['background'] = '#FFFFFF'
    prepared['colors']['text'] = '#111111'
    templates = json.loads(prepared['templateList'])
    for template in templates:
        for item in template.get('items', []):
            if item.get('type') == 'text':
                item['color'] = '#111111'
    prepared['templateList'] = json.dumps(templates)
    set_presentation_json(api_client, auth_token, pid, prepared)
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('requestfailed', lambda r: log.warning('Сеть: %s %s', r.url.split('?')[0], r.failure))
    page.on('console', lambda m: log.info('Console: %s', m.text[:500]) if m.type == 'error' or 'Last hash' in m.text else None)
    page.on('response', lambda r: log.info('Font resource: %s %s', r.status, r.url.split('?')[0]) if '/api/v2/fonts/user' in r.url or 'fonts.zip' in r.url or r.status >= 400 else None)
    try:
        _open_style_settings(page, ui_base_url, pid)
        _select_style(page, STYLE_MAIN)
        with page.expect_response(lambda r: '/api/v1/fonts' in r.url and r.request.method == 'POST', timeout=30000) as upload:
            page.locator('#loadFont').set_input_files(str(FONT_FILE))
        response = upload.value
        log.info('Загрузка: status=%s body=%s', response.status, response.text()[:500])
        assert response.status == 200
        catalog = _font_catalog(api_client, auth_token)
        log.info('Семейства после загрузки: %s', list(catalog))
        assert CUSTOM_FAMILY in catalog
        page.get_by_role('button', name='Сохранить', exact=True).first.click()
        page.get_by_role('button', name=re.compile('Назад', re.I)).first.click()
        expect(page.locator('#editorLayer #board[data-cur-board="current"]')).to_be_visible(timeout=SLOW)
        text_id = _create_text_block(page, STYLE_MAIN, 'main')
        page.keyboard.insert_text(MARKER)
        page.keyboard.press('Escape')
        text = page.locator(f'[role="textbox"][data-text-id="{text_id}"]')
        text.click()
        settings = page.locator('[class*="right_button"]').first
        if not page.locator('[title="Шрифт"]').is_visible():
            settings.click()
        section = page.locator('[title="Шрифт"]')
        expect(section).to_be_visible(timeout=15000)
        trigger = section.locator('[class*="selectTrigger"]').first
        trigger.click()
        options = page.locator('#dropdown-area span[title]')
        log.info('Семейства в панели: %s', options.all_inner_texts())
        option = page.locator('#dropdown-area span[title]').filter(has_text=re.compile('^'+re.escape(family)+'$')).last
        expect(option).to_be_visible(timeout=600000)
        original_family = trigger.inner_text().strip()
        option.click()
        def saved(payload):
            return any(str(i.get('id')) == text_id and i.get('fontFamily') == family for s in payload.get('slides', []) for i in s.get('items', []))
        result = wait_for_presentation_json(page, api_client, auth_token, pid, saved, description='семейство из боковой панели сохранено', timeout_ms=30000)
        log.info('Сохранение family=%s подтверждено; customFontFamilies=%s', family, result.get('customFontFamilies'))
        if family != CUSTOM_FAMILY:
            page.keyboard.press('ControlOrMeta+z')
            wait_for_presentation_json(page, api_client, auth_token, pid,
                lambda payload: any(str(item.get('id')) == text_id and (item.get('fontFamily') or original_family) == original_family for slide in payload.get('slides', []) for item in slide.get('items', [])),
                description='undo вернул прежнее семейство', timeout_ms=30000)
            page.keyboard.press('ControlOrMeta+Y')
            wait_for_presentation_json(page, api_client, auth_token, pid, saved,
                description='redo вернул выбранное семейство', timeout_ms=30000)
            log.info('Undo/redo семейства: PASS')
        page.reload(wait_until='domcontentloaded')
        observation = _font_observation(page, f'[role="textbox"][data-text-id="{text_id}"]')
        log.info('После reload: %s', observation)
        assert family in observation['family']
        page.screenshot(path=str(tmp_path / 'editor-reopened.png'))
        page.get_by_test_id('export-btn').click()
        page.mouse.move(5, 5)
        with page.expect_popup(timeout=30000) as popup:
            page.get_by_text('Ссылка', exact=True).click()
        public = popup.value
        public.wait_for_load_state('domcontentloaded')
        public_url = public.url
        for label, target in [('обычная сессия', public)]:
            frame = target.frame_locator('iframe.PresentationFrame__iframe')
            marker = frame.get_by_text(MARKER, exact=False).first
            expect(marker).to_be_visible(timeout=SLOW)
            observed = marker.evaluate("""async (el, family) => {await document.fonts.ready; return {family:getComputedStyle(el).fontFamily,loadedFaces:[...document.fonts].filter(f=>f.family.replace(/["']/g,'')===family&&f.status==='loaded').length};}""", CUSTOM_FAMILY)
            log.info('%s: %s', label, observed)
            target.screenshot(path=str(tmp_path / 'public-authenticated.png'))
            assert family in observed['family'] and (family != CUSTOM_FAMILY or observed['loadedFaces'] > 0)
        with page.context.browser.new_context() as anonymous:
            anon = anonymous.new_page()
            anon_network = []
            anon.on('response', lambda r: anon_network.append({'status': r.status, 'url': r.url.split('?')[0]}) if 'font' in r.url.lower() else None)
            anon.goto(public_url, wait_until='domcontentloaded')
            marker = anon.frame_locator('iframe.PresentationFrame__iframe').get_by_text(MARKER, exact=False).first
            expect(marker).to_be_visible(timeout=SLOW)
            observed = marker.evaluate("""async (el, family) => {await document.fonts.ready; return {family:getComputedStyle(el).fontFamily,loadedFaces:[...document.fonts].filter(f=>f.family.replace(/["']/g,'')===family&&f.status==='loaded').length};}""", CUSTOM_FAMILY)
            if family == CUSTOM_FAMILY and observed['loadedFaces'] == 0:
                anon_frame = anon.locator('iframe.PresentationFrame__iframe').element_handle().content_frame()
                try:
                    anon_frame.wait_for_function("family => [...document.fonts].some(f => f.family.replaceAll(String.fromCharCode(34), '').replaceAll(String.fromCharCode(39), '') === family && f.status === 'loaded')", arg=family, timeout=90000)
                except PlaywrightTimeoutError:
                    pass
                observed = marker.evaluate("(el, family) => ({family:getComputedStyle(el).fontFamily, loadedFaces:[...document.fonts].filter(f=>f.family.replaceAll(String.fromCharCode(34),'').replaceAll(String.fromCharCode(39),'')===family && f.status==='loaded').length, color:getComputedStyle(el).color})", family)
            log.info('Анонимная сессия: %s; сеть: %s', observed, anon_network)
            (tmp_path / 'anonymous-font-evidence.json').write_text(json.dumps({'observed':observed,'network':anon_network},ensure_ascii=False,indent=2))
            anon.screenshot(path=str(tmp_path / 'public-anonymous.png'))
            results['Анонимный просмотр'] = {'status': 'PASS' if family in observed['family'] and (family != CUSTOM_FAMILY or observed['loadedFaces'] > 0) else 'FAIL', 'observation': observed}
        public.close()
        assert not errors, errors
        if family == CUSTOM_FAMILY:
            checks = [
                ("PDF: текст и встроенное семейство", lambda: user_font_checks.test_custom_font_pdf_export(page, ui_base_url, api_client, auth_token, pid)),
                ("PPTX: экспорт и повторный импорт", lambda: user_font_checks.test_custom_font_pptx_export_import(page, ui_base_url, api_client, auth_token, pid, tmp_path)),
                ("Предпросмотр", lambda: user_font_checks.test_custom_font_preview(page, ui_base_url, api_client, auth_token, pid)),
                ("Отказ повреждённого TTF", lambda: validation_checks.test_font_file_type_ui_matches_backend(page, ui_base_url, api_client, auth_token, pid, "invalid.ttf", b"not a font")),
            ]
            for index, (label, check) in enumerate(checks):
                try:
                    check()
                    results[label] = {"status": "PASS"}
                except (Exception, pytest.fail.Exception) as error:
                    results[label] = {"status": "FAIL", "error": str(error)}
                    page.screenshot(path=str(tmp_path / f"output-{index}-failure.png"), full_page=True)
                log.info("Результат %s: %s", label, results[label])
                (tmp_path / "output-results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        assert all(result["status"] == "PASS" for result in results.values()), results
    except Exception:
        page.screenshot(path=str(tmp_path/'failure.png'), full_page=True)
        log.error('Console errors: %s', errors)
        log.error('Ресурсы шрифтов: %s', page.evaluate("() => performance.getEntriesByType('resource').filter(r=>/font/i.test(r.name)).map(r=>({url:r.name.split('?')[0],duration:r.duration,size:r.transferSize}))"))
        log.error('UI при остановке: %s', page.locator('body').inner_text()[-7000:])
        raise
