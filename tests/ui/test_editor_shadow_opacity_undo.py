"""BUG-SHADOW-OPACITY-UNDO: один подтверждённый ввод — один Undo.

Самостоятельный воспроизводитель по запросу пользователя, не критерий другой
принятой задачи. Известный дефект передан пользователем тимлиду на изучение.
Строгий xfail допускает только ShadowOpacityUndoDefect; прочие ошибки не скрываются.
Дополнительные Undo служат диагностикой и не исправляют результат первого.
"""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from utils.test_layer_contracts import ExpectedStageDefect
from tests.ui.test_editor_font_size_shadow_regression import (
    editor_text_blocks_presentation, browser_type_launch_args,
    _open_text_blocks_editor, _create_text_block, _type_and_save_text,
    _saved_text_ready, _controls, _shadow_host, _persisted_text_item,
    _click_history_button, get_presentation_json, wait_for_presentation_json,
    assert_editor_health,
)


class ShadowOpacityUndoDefect(ExpectedStageDefect):
    """Один подтверждённый ввод требует нескольких Undo."""


@pytest.mark.xfail(
    strict=True, raises=ShadowOpacityUndoDefect,
    reason='BUG-SHADOW-OPACITY-UNDO: известный дефект, передан тимлиду на изучение',
)
@pytest.mark.parametrize('commit_mode', ['blur-only', 'keyboard-enter'])
def test_shadow_opacity_input_is_one_undo_action(
    authed_page, ui_base_url, api_client, auth_token,
    editor_text_blocks_presentation, commit_mode,
):
    page, pid = authed_page, editor_text_blocks_presentation
    result = {'bug_id': 'BUG-SHADOW-OPACITY-UNDO', 'browser': os.environ.get('SLIDER_QA_BROWSER_LABEL', 'Chromium'), 'browser_version': page.context.browser.version, 'user_agent': page.evaluate('navigator.userAgent'), 'mode': commit_mode, 'owned_id': pid, 'status': 'RUNNING', 'snapshots': [], 'network_failures': []}
    output = Path(os.environ.get('SLIDER_QA_EVIDENCE_DIR', 'test-results/shadow-opacity-undo'))
    output.mkdir(parents=True, exist_ok=True)
    page.on('requestfailed', lambda request: result['network_failures'].append({'method': request.method, 'path': urlsplit(request.url).path, 'failure': request.failure}))
    text_id = None
    try:
        failures, console = _open_text_blocks_editor(page, ui_base_url, pid)
        text_id = _create_text_block(page, 'Основной текст', 'main')
        _type_and_save_text(page, text_id, 'История тени')
        _saved_text_ready(page, api_client, auth_token, pid, text_id)
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
        _controls(page, text_id)
        section = page.locator('[title="Тень"]:visible')
        section.get_by_text('Мягкая', exact=True).click()
        wait_for_presentation_json(page, api_client, auth_token, pid,
            lambda data: _persisted_text_item(data, text_id).get('shadow', {}).get('type') == 'soft',
            description='Исходная мягкая тень сохранена')

        def snapshot(label):
            def same_as_visible(data):
                shadow = _persisted_text_item(data, text_id).get('shadow', {})
                css = _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow')
                if css == 'none':
                    return shadow.get('type') == 'none'
                match = re.search(r'rgba\([^,]+,[^,]+,[^,]+,\s*([0-9.]+)\)', css)
                alpha = float(match.group(1)) if match else 1
                return abs(shadow.get('opacity', -1) - alpha) < .001
            data = wait_for_presentation_json(page, api_client, auth_token, pid, same_as_visible,
                description=f'Сохранённое состояние совпало с видимым: {label}', timeout_ms=30000)
            state = {'after': label, 'shadow': dict(_persisted_text_item(data, text_id).get('shadow', {})),
                'css': _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow')}
            result['snapshots'].append(state)
            print(commit_mode, label, state['shadow'], flush=True)
            return state

        original = snapshot('before-input')
        assert original['shadow']['opacity'] == .2, original
        control = section.locator('input[type="number"]')
        expect(control).to_have_count(1)
        control.press('ControlOrMeta+A')
        control.press('0')
        if commit_mode != 'blur-only':
            control.press('Enter')
        control.press('Tab')
        state = snapshot('after-input')
        assert state['shadow']['opacity'] == 0
        restored = False
        for count in range(1, 5):
            if not page.get_by_role('button', name='Undo action').is_enabled():
                break
            _click_history_button(page, 'Undo action')
            state = snapshot(f'undo-{count}')
            if state['shadow'] == original['shadow']:
                result['undo_count_to_original'] = count
                restored = True
                break
            if state['shadow'].get('type') != 'soft':
                result['crossed_shadow_selection'] = True
                break
        result['original_restored'] = restored
        if restored:
            result['undo_status'] = 'PASS' if result['undo_count_to_original'] == 1 else 'FAIL'
        else:
            result['undo_status'] = 'FAIL'
        redo_restored = False
        for count in range(1, 5):
            if not page.get_by_role('button', name='Redo action').is_enabled():
                break
            _click_history_button(page, 'Redo action')
            state = snapshot(f'redo-{count}')
            if state['shadow'].get('type') == 'soft' and state['shadow'].get('opacity') == 0:
                redo_restored = True
                break
        assert restored, result
        assert redo_restored, result
        page.reload(wait_until='domcontentloaded')
        expect(_shadow_host(page, text_id)).to_be_visible(timeout=30000)
        reopened = snapshot('reopen')
        assert reopened['shadow']['type'] == 'soft'
        assert reopened['shadow']['opacity'] == 0
        # Общая ошибка загрузки не должна скрывать независимый результат Undo.
        try:
            assert_editor_health(page, failures, console)
            result['editor_health'] = 'PASS'
        except AssertionError as error:
            result['editor_health'] = 'FAIL'
            result['editor_health_error'] = str(error)
        result['status'] = result['undo_status']
        if result['undo_count_to_original'] != 1:
            raise ShadowOpacityUndoDefect(
                'BUG-SHADOW-OPACITY-UNDO: один ввод требует '
                f"{result['undo_count_to_original']} Undo вместо одного; {commit_mode}"
            )
        assert result['editor_health'] == 'PASS', result.get('editor_health_error')
    except BaseException as error:
        if result['status'] != 'FAIL':
            result['status'] = 'TEST_FAILURE'
        result.update(error_type=type(error).__name__, reason=str(error))
        if text_id:
            result['last_css'] = _shadow_host(page, text_id).evaluate('n=>getComputedStyle(n).textShadow')
            result['last_saved_shadow'] = dict(_persisted_text_item(get_presentation_json(api_client, auth_token, pid), text_id).get('shadow', {}))
        raise
    finally:
        (output / f'{commit_mode}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        try:
            page.screenshot(path=str(output / f'{commit_mode}.png'))
        finally:
            page.goto('about:blank')
