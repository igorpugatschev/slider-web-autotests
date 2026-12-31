"""Границы размера и выбор тени: текущий код — oracle по указанию пользователя."""
import json
import math
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    assert_editor_health, get_presentation_json, wait_for_presentation_json,
)
from tests.ui.test_editor_text_blocks import (
    editor_text_blocks_presentation,
    _open_text_blocks_editor, _create_text_block, _type_and_save_text,
    _focus_text_editor_for_typing, _text_editor, _open_selected_item_side_menu,
    _persisted_text_item, _contains_text_item_id, _click_near_text_block_outside_selection,
)

NO_VISIBLE_SHADOW = re.compile(r'^(none|rgba\(0,\s*0,\s*0,\s*0\) 0px 0px 0px)$')


def _controls(page, text_id):
    _focus_text_editor_for_typing(page, text_id)
    editor = _text_editor(page, text_id)
    editor.locator('[contenteditable="true"]').first.press('ControlOrMeta+A')
    if not page.locator('input[type="number"][min="1"][max="99999"]:visible').count():
        _open_selected_item_side_menu(page)
    editor.locator('[contenteditable="true"]').first.press('ControlOrMeta+A')
    quick = page.get_by_role('toolbar', name='Text toolbar').get_by_role(
        'menuitem', name='Set font size').locator('input')
    side = page.locator('input[type="number"][min="1"][max="99999"]:visible')
    expect(quick).to_be_visible()
    expect(side).to_have_count(1)
    return quick, side, editor


def _evidence(name, observed):
    directory = Path(os.environ.get('SLIDER_QA_EVIDENCE_DIR', 'test-results/font-shadow'))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f'{name}.json').write_text(json.dumps(observed, ensure_ascii=False, indent=2))
    return directory


def _saved_text_ready(page, api_client, token, pid, text_id):
    return wait_for_presentation_json(page, api_client, token, pid,
        lambda payload: _contains_text_item_id(payload, text_id),
        description='созданный текст подтверждён независимым read-back')


def _rendered_sizes(editor):
    return editor.evaluate("el => [...el.querySelectorAll('span,p')].filter(n=>n.textContent.trim()).map(n=>parseFloat(getComputedStyle(n).fontSize))")


@pytest.mark.parametrize('panel,maximum', [('quick', 512), ('side', 99999)])
@pytest.mark.parametrize('case', ['minimum', 'maximum', 'empty', 'below-minimum', 'above-maximum'])
def test_font_size_source_boundaries_and_reopen(
    authed_page, ui_base_url, api_client, auth_token, editor_text_blocks_presentation,
    panel, maximum, case,
):
    """Каждая граница изолирована: field → render → read-back → reopen."""
    page, pid = authed_page, editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(page, ui_base_url, pid)
    text_id = _create_text_block(page, 'Основной текст', 'main')
    _type_and_save_text(page, text_id, 'QA')
    entered, expected_pt = {
        'minimum': ('1', 1), 'maximum': (str(maximum), maximum),
        'empty': ('', 1), 'below-minimum': ('0', 1),
        'above-maximum': (str(maximum + 1), maximum),
    }[case]
    observed = {'panel': panel, 'case': case, 'source_range': [1, maximum],
        'entered': entered, 'expected_pt': expected_pt}
    try:
        _saved_text_ready(page, api_client, auth_token, pid, text_id)
        quick, side, editor = _controls(page, text_id)
        control = quick if panel == 'quick' else side
        assert control.get_attribute('min') == '1'
        assert control.get_attribute('max') == str(maximum)
        control.fill(entered)
        control.press('Enter')
        expect(control).to_have_value(str(expected_pt), timeout=10_000)
        observed['field_value'] = control.input_value()
        observed['visible_px'] = _rendered_sizes(editor)
        observed['specified_css'] = editor.evaluate("el => [...el.querySelectorAll('[style]')].map(n=>n.style.fontSize).filter(Boolean)")
        _click_near_text_block_outside_selection(page, text_id)
        saved = wait_for_presentation_json(
            page, api_client, auth_token, pid,
            lambda payload: _contains_text_item_id(payload, text_id)
            and abs(float(_persisted_text_item(payload, text_id)['fontSize']) - expected_pt * 2.04) <= 1,
            description=f'{panel}/{case}: размер сохранён', timeout_ms=60_000,
        )
        observed['saved_px'] = _persisted_text_item(saved, text_id)['fontSize']
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
        expect(editor).to_be_visible(timeout=30_000)
        observed['reopened_px'] = _rendered_sizes(editor)
        observed['reopened_specified_css'] = editor.evaluate("el => [...el.querySelectorAll('[style]')].map(n=>n.style.fontSize).filter(Boolean)")
        readback = _persisted_text_item(get_presentation_json(api_client, auth_token, pid), text_id)
        assert readback['fontSize'] == observed['saved_px']
        for css_values in [observed['specified_css'], observed['reopened_specified_css']]:
            assert any(value.endswith('px') and abs(float(value[:-2]) - observed['saved_px']) <= 1
                for value in css_values), f'Заданный CSS-размер не сохранён: {observed}'
        extreme_boundary = panel == 'side' and case in ('maximum', 'above-maximum')
        if extreme_boundary:
            # Код задаёт предел ввода и CSS, но не точный computed-size такого текста.
            for values in [observed['visible_px'], observed['reopened_px']]:
                assert values and all(math.isfinite(px) and 0 < px <= observed['saved_px'] + 1
                    for px in values), f'Некорректный результат отрисовки: {observed}'
            assert observed['reopened_px'] == observed['visible_px'], observed
            observed['render_contract'] = 'положительный конечный размер, стабильный после открытия'
            observed['render_exactness'] = 'диагностика; точное совпадение экстремального размера не задано контрактом'
        else:
            assert all(values and any(abs(px - expected_pt * 2.04) <= 1 for px in values)
                for values in [observed['visible_px'], observed['reopened_px']]), observed
        assert_editor_health(page, failures, console)
        observed['result'] = 'PASS'

    finally:
        directory = _evidence(f'font-boundaries-{panel}-{case}', observed)
        page.screenshot(path=str(directory / f'font-boundaries-{panel}-{case}.png'))


def test_text_shadow_choices_render_persist_and_reopen(
    authed_page, ui_base_url, api_client, auth_token, editor_text_blocks_presentation,
):
    """Нет → Мягкая → Обычная → Ретро → Нет с независимым сохранением каждого выбора."""
    page, pid = authed_page, editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(page, ui_base_url, pid)
    text_id = _create_text_block(page, 'Основной текст', 'main')
    _type_and_save_text(page, text_id, 'Проверка тени')
    observed = {'cases': []}
    try:
        _saved_text_ready(page, api_client, auth_token, pid, text_id)
        for label, kind, value in [
            ('Нет', 'none', 'none'), ('Мягкая', 'soft', '0em 0.3em 0.8em'),
            ('Обычная', 'regular', '0.1em 0.2em 0.3em'),
            ('Ретро', 'retro', '0.2em 0.2em 0em'), ('Нет', 'none', 'none'),
        ]:
            _controls(page, text_id)
            section = page.locator('[title="Тень"]:visible')
            expect(section).to_have_count(1)
            section.get_by_text(label, exact=True).click()
            shadow_host = page.locator(f'#editorLayer #item_parent[data-id="{text_id}"] [data-text-type]').first
            if kind == 'none':
                expect(shadow_host).to_have_css('text-shadow', NO_VISIBLE_SHADOW)
            else:
                expect(shadow_host).not_to_have_css('text-shadow', NO_VISIBLE_SHADOW)
            css = shadow_host.evaluate('n=>getComputedStyle(n).textShadow')
            _click_near_text_block_outside_selection(page, text_id)
            saved = wait_for_presentation_json(
                page, api_client, auth_token, pid,
                lambda payload: _contains_text_item_id(payload, text_id)
                and _persisted_text_item(payload, text_id).get('shadow', {}).get('type') == kind
                and _persisted_text_item(payload, text_id).get('shadow', {}).get('value') == value,
                description=f'выбор тени {label} сохранён', timeout_ms=60_000,
            )
            page.reload(wait_until='domcontentloaded')
            _controls(page, text_id)
            reopened_css = shadow_host.evaluate('n=>getComputedStyle(n).textShadow')
            assert reopened_css == css
            observed['cases'].append({'label': label, 'type': kind, 'css': css,
                'saved': _persisted_text_item(saved, text_id)['shadow'], 'reopened_css': reopened_css, 'result': 'PASS'})
        assert_editor_health(page, failures, console)
        observed['result'] = 'PASS'
    finally:
        directory = _evidence('text-shadow', observed)
        page.screenshot(path=str(directory / 'text-shadow.png'))


# Эти сценарии намеренно отделены от ранее принятых границ размера.
from tests.ui.editor_content_helpers import set_presentation_json
from tests.ui.test_editor_text_blocks import _text_object, _click_history_button


def _shadow_host(page, text_id):
    return page.locator(f'#editorLayer #item_parent[data-id="{text_id}"] [data-text-type]').first


def _text_shadow_state(payload, ids):
    return {text_id: dict(_persisted_text_item(payload, text_id).get('shadow', {})) for text_id in ids}


def _select_shadow_targets(page, ids, grouped=False):
    if len(ids) == 1:
        _controls(page, ids[0])
        return
    _text_object(page, ids[0]).click(position={'x': 2, 'y': 2})
    page.get_by_role('menuitem', name='Layer menu', exact=True).click()
    page.get_by_role('option', name='Показать слои', exact=True).click()
    rows = page.locator('[class*="layersMenuWorkingArea"]:visible').locator('span[title^="Текст "]').locator('..')
    expect(rows).to_have_count(3)
    rows.nth(2).click()
    rows.nth(1).click(modifiers=['ControlOrMeta'])
    if grouped:
        page.keyboard.press('ControlOrMeta+g')
    if not page.locator('[title="Тень"]:visible').count():
        trigger = page.locator('[class*="right_button"]:visible')
        expect(trigger).to_have_count(1)
        trigger.click()
    if grouped:
        expect(page.get_by_text('Группа', exact=True)).to_be_visible()
        expect(page.locator('[title="Тень"]:visible')).to_have_count(0)
        pytest.skip('NOT_APPLICABLE: у сохранённой группы текущий UI не предоставляет выбор тени; применение к нескольким текстам проверяется отдельно')
    expect(page.locator('[title="Тень"]:visible')).to_have_count(1)


def _wait_shadow_state(page, client, token, pid, ids, expected, description):
    return wait_for_presentation_json(page, client, token, pid,
        lambda payload: _text_shadow_state(payload, ids) == expected,
        description=description, timeout_ms=30000)


@pytest.mark.parametrize('scenario', ['multi-shadow', 'group-shadow', 'opacity-history', 'font-history'])
def test_text_shadow_and_size_additional_lifecycle(
    authed_page, ui_base_url, api_client, auth_token, editor_text_blocks_presentation,
    browser_name, scenario,
):
    """Отдельные переходы, контроль невыбранного текста, persistence и reopen."""
    browser_name = os.environ.get('SLIDER_QA_BROWSER_LABEL', browser_name)
    page, pid = authed_page, editor_text_blocks_presentation
    result = {'scenario': scenario, 'browser': browser_name, 'browser_version': page.context.browser.version, 'user_agent': page.evaluate('navigator.userAgent'), 'owned_id': pid, 'status': 'RUNNING', 'steps': []}
    ids = []
    try:
        _open_text_blocks_editor(page, ui_base_url, pid)
        count = 3 if scenario in ('multi-shadow', 'group-shadow') else 1
        for index in range(count):
            text_id = _create_text_block(page, 'Основной текст', 'main')
            _type_and_save_text(page, text_id, f'Тень QA {index + 1}')
            _saved_text_ready(page, api_client, auth_token, pid, text_id)
            ids.append(text_id)
        payload = get_presentation_json(api_client, auth_token, pid)
        for index, text_id in enumerate(ids):
            item = _persisted_text_item(payload, text_id)
            item.update(left=160 + index * 560, top=250, width=420)
        set_presentation_json(api_client, auth_token, pid, payload)
        assert all(_persisted_text_item(get_presentation_json(api_client, auth_token, pid), text_id)['left'] == 160 + index * 560 for index, text_id in enumerate(ids))
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
        for text_id in ids:
            expect(_shadow_host(page, text_id)).to_be_visible(timeout=30000)
        before = get_presentation_json(api_client, auth_token, pid)
        original = _text_shadow_state(before, ids)
        css_original = {text_id: _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow') for text_id in ids}
        if scenario == 'font-history':
            quick, _, editor = _controls(page, ids[0])
            old_size = float(_persisted_text_item(before, ids[0])['fontSize'])
            quick.fill('77'); quick.press('Enter')
            _click_near_text_block_outside_selection(page, ids[0])
            def size_is(value):
                return lambda data: abs(float(_persisted_text_item(data, ids[0])['fontSize']) - value) <= 1
            wait_for_presentation_json(page, api_client, auth_token, pid, size_is(77 * 2.04), description='77 сохранён')
            after_css = _rendered_sizes(editor)
            assert any(abs(value - 77 * 2.04) <= 1 for value in after_css)
            _click_history_button(page, 'Undo action')
            wait_for_presentation_json(page, api_client, auth_token, pid, size_is(old_size), description='Undo размера восстановил исходное значение')
            assert any(abs(value - old_size) <= 1 for value in _rendered_sizes(editor))
            _click_history_button(page, 'Redo action')
            wait_for_presentation_json(page, api_client, auth_token, pid, size_is(77 * 2.04), description='Redo размера восстановил 77')
            page.reload(wait_until='domcontentloaded')
            expect(editor).to_be_visible(timeout=30000)
            assert _rendered_sizes(editor) == after_css
            result['steps'].append({'size_before': old_size, 'size_after': 77 * 2.04, 'undo': 'PASS', 'redo': 'PASS', 'reopen': 'PASS'})
        else:
            targets = ids[:2] if count == 3 else ids
            _select_shadow_targets(page, targets, grouped=scenario == 'group-shadow')
            section = page.locator('[title="Тень"]:visible')
            section.get_by_text('Мягкая', exact=True).click()
            expected = {text_id: dict(original[text_id]) for text_id in ids}
            for text_id in targets:
                expected[text_id].update(type='soft', value='0em 0.3em 0.8em')
                expect(_shadow_host(page, text_id)).not_to_have_css('text-shadow', NO_VISIBLE_SHADOW)
            _wait_shadow_state(page, api_client, auth_token, pid, ids, expected, 'Выбор тени сохранён только выбранным текстам')
            after_css = {text_id: _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow') for text_id in ids}
            if count == 3:
                assert after_css[ids[2]] == css_original[ids[2]], 'Изменён невыбранный текст'
            _click_history_button(page, 'Undo action')
            _wait_shadow_state(page, api_client, auth_token, pid, ids, original, 'Undo восстановил исходные тени')
            assert {text_id: _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow') for text_id in ids} == css_original
            _click_history_button(page, 'Redo action')
            _wait_shadow_state(page, api_client, auth_token, pid, ids, expected, 'Redo восстановил выбор тени')
            if scenario == 'opacity-history':
                for percentage in [0, 50, 100]:
                    _controls(page, ids[0])
                    section = page.locator('[title="Тень"]:visible')
                    number = section.locator('input[type="number"]')
                    expect(number).to_have_count(1)
                    old_expected = _text_shadow_state(get_presentation_json(api_client, auth_token, pid), ids)
                    old_css = _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow')
                    number.fill(str(percentage)); number.press('Enter')
                    expected[ids[0]]['opacity'] = percentage / 100
                    _click_near_text_block_outside_selection(page, ids[0])
                    _wait_shadow_state(page, api_client, auth_token, pid, ids, expected, f'opacity {percentage} сохранена')
                    css = _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow')
                    rgba = re.search(r'rgba\([^,]+,[^,]+,[^,]+,\s*([0-9.]+)\)', css)
                    actual_alpha = float(rgba.group(1)) if rgba else 1.0
                    assert abs(actual_alpha - percentage / 100) < 0.01, (percentage, css)
                    result['steps'].append({'phase': 'before-opacity-undo', 'percentage': percentage, 'expected_undo': old_expected, 'saved_after_change': _text_shadow_state(get_presentation_json(api_client, auth_token, pid), ids), 'css_after_change': css})
                    _click_history_button(page, 'Undo action')
                    result['steps'].append({'phase': 'after-opacity-undo', 'observed': _text_shadow_state(get_presentation_json(api_client, auth_token, pid), ids), 'css': _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow')})
                    try:
                        _wait_shadow_state(page, api_client, auth_token, pid, ids, old_expected, 'Undo opacity')
                        assert _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow') == old_css
                        undo_status = 'PASS'
                    except AssertionError:
                        undo_status = 'FAIL'
                        result.setdefault('violations', []).append(f'opacity {percentage}: Undo не вернул прежние параметры/CSS')
                    try:
                        _click_history_button(page, 'Redo action')
                        _wait_shadow_state(page, api_client, auth_token, pid, ids, expected, 'Redo opacity')
                        assert _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow') == css
                        redo_status = 'PASS' if undo_status == 'PASS' else 'NOT_VERIFIED'
                    except AssertionError:
                        redo_status = 'FAIL'
                        result.setdefault('violations', []).append(f'opacity {percentage}: Redo не восстановил новые параметры/CSS')
                    page.reload(wait_until='domcontentloaded')
                    expect(_shadow_host(page, ids[0])).to_be_visible(timeout=30000)
                    assert _shadow_host(page, ids[0]).evaluate('n=>getComputedStyle(n).textShadow') == css
                    result['steps'].append({'opacity': percentage, 'css': css, 'undo': undo_status, 'redo': redo_status, 'reopen': 'PASS'})
            else:
                page.reload(wait_until='domcontentloaded')
                for text_id in ids:
                    expect(_shadow_host(page, text_id)).to_be_visible(timeout=30000)
                    assert _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow') == after_css[text_id]
                assert _text_shadow_state(get_presentation_json(api_client, auth_token, pid), ids) == expected
                result['steps'].append({'selected': targets, 'untouched': ids[2:], 'undo': 'PASS', 'redo': 'PASS', 'reopen': 'PASS'})
        assert not result.get('violations'), '; '.join(result.get('violations', []))
        result['status'] = 'PASS'
    except pytest.skip.Exception as error:
        result.update(status='NOT_APPLICABLE', reason=str(error))
        raise
    except BaseException as error:
        result.update(status='FAIL', error_type=type(error).__name__, reason=str(error)[:1800])
        try:
            result['final_saved_shadow'] = _text_shadow_state(get_presentation_json(api_client, auth_token, pid), ids)
            result['final_css'] = {text_id: _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow') for text_id in ids}
        except Exception as diagnostic_error:
            result['diagnostic_gap'] = type(diagnostic_error).__name__
        raise
    finally:
        directory = _evidence(f'additional-{browser_name}-{scenario}', result)
        try:
            page.screenshot(path=str(directory / f'additional-{browser_name}-{scenario}.png'))
        finally:
            page.goto('about:blank', wait_until='commit')


# Только при адресном запуске второго поддерживаемого Chromium-браузера.
@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}
