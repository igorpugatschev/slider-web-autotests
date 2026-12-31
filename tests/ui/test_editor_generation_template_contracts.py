"""28010: границы Smart Repeat и защищённые поля на собственных копиях."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect
from clients.api_client import APIClient
from utils.auth import login_access_token
from tests.ui.editor_content_helpers import (
    create_disposable_presentation, delete_presentation, get_presentation_json,
    open_editor, set_presentation_json, wait_for_presentation_json,
)
from tests.ui.test_editor_generation_mvp import browser_type_launch_args, generation_account_ready, _strings

pytestmark = pytest.mark.ui

ORIGINAL = 'QA ORIGINAL 28010 — оставить без изменений'


@pytest.fixture
def api_client():
    # Content-account не делит cookies клиента с primary-account.
    with APIClient() as client:
        yield client


@pytest.fixture
def auth_token(api_client, primary_ui_role):
    return login_access_token(api_client, email_variable=primary_ui_role.email_variable,
        password_variable=primary_ui_role.password_variable, role_label='28010 isolated primary', on_missing='fail')


@pytest.fixture(scope='session')
def repeat_context(browser, auth_storage_state):
    # Последовательные границы одного worker используют общий HTTP-кеш.
    # Другой браузер имеет отдельный аккаунт, context и собственные документы.
    options = {'storage_state': auth_storage_state, 'viewport': {'width': 1440, 'height': 900},
               'locale': 'ru-RU', 'accept_downloads': True}
    context = browser.new_context(**options)
    yield context
    context.close()


@pytest.fixture
def repeat_page(repeat_context):
    page = repeat_context.new_page()
    yield page
    page.close()


def _smart(payload):
    return [i for s in payload.get('slides', []) for i in s.get('items', [])
            if isinstance(i.get('smartRepeat'), dict)]


@pytest.mark.ai
@pytest.mark.ai_transport
@pytest.mark.parametrize('count', [1, 3, 5], ids=['fewer', 'same', 'more'])
def test_generation_repeat_count_and_original(repeat_page, ui_base_url, api_client,
                                               auth_token, generation_account_ready, count):
    page = repeat_page
    fixture_path = Path(__file__).resolve().parents[2] / 'data/presentation_payloads/generation_smart_repeat.json'
    fixture = json.loads(fixture_path.read_text())
    assert fixture['configured_min'] <= count <= fixture['configured_max']
    report = Path(os.environ['QA_TASK_REPORT_DIR']) / f'repeat-{count}'
    report.mkdir(parents=True, exist_ok=True)
    pid = create_disposable_presentation(api_client, auth_token)
    (report / 'owned-document.json').write_text(json.dumps({'id': pid}))
    receipt = {'count': count, 'initial_count': 3, 'presentation_id': pid, 'status': 'RUNNING'}
    try:
        payload = get_presentation_json(api_client, auth_token, pid)
        blank = copy.deepcopy(payload['slides'][0])
        blank.update(items=[], itemCount=0, maxLayer=0)
        payload.update(slides=[blank], isTemplate=False,
                       templateList=json.dumps(fixture['catalog'], ensure_ascii=False), maxId=2000,
                       customFontFamilies=[], recentlyUsedFontFamilies=[])
        set_presentation_json(api_client, auth_token, pid, payload)
        confirmed = get_presentation_json(api_client, auth_token, pid)
        assert not list(_strings(confirmed['slides'])), 'Рабочий слайд должен быть пустым до генерации'
        assert len(json.loads(confirmed['templateList'])) == 2, 'Не сохранены служебный и рабочий макеты'
        assert json.loads(confirmed['templateList'])[1]['items'], 'Рабочий макет не сохранён'
        print(f'Smart Repeat {count}: данные сохранены, открытие редактора', flush=True)
        page.goto(f'{ui_base_url}/dashboard/edit_pres?presentation_id={pid}', wait_until='commit')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=120000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=120000)
        create = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
        expect(create).to_be_enabled(timeout=30000)
        create.click()
        menu = page.locator('#choose_file_type')
        expect(menu).to_be_visible(timeout=10000)
        menu.get_by_text('Слайд', exact=True).click()
        prompt = page.locator('textarea#editContent')
        expect(prompt).to_be_visible(timeout=15000)
        markers = [f'QA-CARD-{n}' for n in range(1, count+1)]
        source = '\n'.join(f'{marker}: проверка участка {n}, результат — принят.' for n, marker in enumerate(markers, 1))
        prompt.fill(f'Создай один слайд с ровно {count} карточками Smart Repeat. '
                    f'Используй все исходные пункты без изменений, по одному пункту в карточке. '
                    f'Защищённый оригинальный текст оставь неизменным. Исходные пункты:\n{source}')
        image_none = page.locator('#guide-create-presentation-picture').get_by_text('Нет', exact=True)
        if image_none.is_visible():
            image_none.click()
        submit = page.locator('#guide-create-presentation-btn')
        expect(submit).to_be_enabled(timeout=15000)
        submit.click()
        page.screenshot(path=str(report / 'submitted.png'))
        print(f'Smart Repeat {count}: генерация запущена в собственном документе', flush=True)
        # Данные наблюдаются через сохранённый документ, не через внутренние handlers.
        def completed(data):
            assert not page.get_by_text('Шаблоны не найдены', exact=True).is_visible(), 'Редактор не нашёл пригодный макет: проверить каталог и frontend'
            roots = _smart(data)
            text = ' '.join(_strings(data.get('slides', [])))
            return bool(roots) and all(marker in text for marker in markers) and all(not s.get('isGenerating') for s in data.get('slides', []))
        result = wait_for_presentation_json(page, api_client, auth_token, pid, completed,
            description=f'Сохранён результат Smart Repeat {count}', timeout_ms=180000)
        (report / 'saved.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        roots = _smart(result)
        actual_counts = [root['smartRepeat'].get('count') for root in roots]
        receipt['actual_counts'] = actual_counts
        assert actual_counts == [count], f'Ожидалось {count} карточек, сохранено {actual_counts}'
        visible_text = ' '.join(_strings(result['slides']))
        assert ORIGINAL in visible_text, 'Изменён защищённый оригинальный текст'
        canvas = page.locator('#editorLayer')
        group = canvas.locator(f'#item_parent[data-id="{roots[0]["id"]}"][data-type="msoGroup"]')
        expect(group).to_be_visible(timeout=10000)
        for marker in markers:
            expect(group.get_by_text(marker, exact=False)).to_be_visible(timeout=10000)
        expect(canvas.get_by_text(ORIGINAL, exact=True)).to_be_visible(timeout=10000)
        page.screenshot(path=str(report / 'generated.png'))
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
        reopened = get_presentation_json(api_client, auth_token, pid)
        assert [r['smartRepeat'].get('count') for r in _smart(reopened)] == [count]
        assert list(_strings(reopened['slides'])) == list(_strings(result['slides']))
        receipt['status'] = 'PASS'
        print(f'Smart Repeat {count}: количество, оригинальный текст и открытие — PASS', flush=True)
    except Exception as error:
        receipt.update(status='FAILED_PROBE', error_type=type(error).__name__, error=str(error)[:1000])
        (report / 'failed-saved.json').write_text(json.dumps(get_presentation_json(api_client, auth_token, pid), ensure_ascii=False, indent=2))
        page.screenshot(path=str(report / 'failure.png'))
        raise
    finally:
        page.goto('about:blank', wait_until='commit')
        receipt['cleanup'] = str(delete_presentation(api_client, auth_token, pid,
            owner='28010-smart-repeat', raise_on_failure=True))
        (report / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))


@pytest.mark.ai
@pytest.mark.ai_transport
def test_generation_empty_catalog_reports_error_and_recovers(repeat_page, ui_base_url,
                                                             api_client, auth_token,
                                                             generation_account_ready):
    page = repeat_page
    report = Path(os.environ['QA_TASK_REPORT_DIR']) / 'empty-catalog'
    report.mkdir(parents=True, exist_ok=True)
    pid = create_disposable_presentation(api_client, auth_token)
    (report / 'owned-document.json').write_text(json.dumps({'id': pid}))
    receipt = {'status': 'RUNNING', 'presentation_id': pid}
    try:
        payload = get_presentation_json(api_client, auth_token, pid)
        blank = copy.deepcopy(payload['slides'][0])
        blank.update(items=[], itemCount=0, maxLayer=0)
        payload.update(slides=[blank], templateList=json.dumps([{'id': 0, 'items': [], 'width': 1920, 'height': 1080}]),
                       customFontFamilies=[], recentlyUsedFontFamilies=[], isTemplate=False)
        set_presentation_json(api_client, auth_token, pid, payload)
        confirmed = get_presentation_json(api_client, auth_token, pid)
        assert all(not s['items'] for s in json.loads(confirmed['templateList']))
        page.goto(f'{ui_base_url}/dashboard/edit_pres?presentation_id={pid}', wait_until='commit')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=120000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=120000)
        page.locator('button#guide-create-presentation[data-modal-type="ai"]').click()
        page.locator('#choose_file_type').get_by_text('Слайд', exact=True).click()
        page.locator('textarea#editContent').fill('Создай слайд о проверке качества поставки')
        page.locator('#guide-create-presentation-btn').click()
        expect(page.get_by_text('Шаблоны не найдены', exact=True)).to_be_visible(timeout=90000)
        page.screenshot(path=str(report / 'error.png'))
        page.get_by_role('button', name='Понятно', exact=True).click()
        expect(page.get_by_text('Шаблоны не найдены', exact=True)).to_be_hidden(timeout=10000)
        expect(page.locator('button#guide-create-presentation[data-modal-type="ai"]')).to_be_enabled(timeout=15000)
        saved = get_presentation_json(api_client, auth_token, pid)
        assert all(not s.get('isGenerating') for s in saved.get('slides', []))
        receipt.update(status='PASS', visible_error=True, retry_available=True)
    except Exception as error:
        receipt.update(status='FAILED_PROBE', error_type=type(error).__name__, error=str(error)[:1000])
        page.screenshot(path=str(report / 'failure.png'))
        raise
    finally:
        page.goto('about:blank', wait_until='commit')
        receipt['cleanup'] = str(delete_presentation(api_client, auth_token, pid, owner='28010-empty-catalog', raise_on_failure=True))
        (report / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
