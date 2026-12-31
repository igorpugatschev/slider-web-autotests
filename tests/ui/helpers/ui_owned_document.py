"""Собственный документ создаётся через UI; HTTP — только read-back и cleanup."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from playwright.sync_api import expect
from tests.ui.editor_content_helpers import delete_presentation, get_presentation_json, open_editor, wait_for_presentation_json
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text


def _created_docs_log():
    configured = os.environ.get('SLIDER_QA_CREATED_DOCS_LOG')
    return Path(configured) if configured else Path(__file__).resolve().parents[3] / '.reports' / 'coverage-owned-documents.jsonl'


def _record_document(event, presentation_id, marker=''):
    """Run-scoped evidence: созданный/удалённый ID фиксируется до yield и в cleanup."""
    record = {
        'event': event,
        'presentation_id': int(presentation_id),
        'run_id': os.environ.get('SLIDER_QA_RUN_ID', str(os.getpid())),
        'marker': marker,
        'timestamp': datetime.now(timezone.utc).isoformat(),
    }
    path = _created_docs_log()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')


def close_templates_panel(page):
    """Закрыть легитимный Templates picker после UI-создания документа."""
    panel = page.locator('#guide-templates')
    if panel.is_visible():
        panel.locator(".side_header button, [class*='side_header'] button").first.click()
        expect(panel).to_be_hidden(timeout=10_000)


def open_ui_draft(page, base_url, *, template_id=None, require_picker=True,
                  template_group="Готовые шаблоны", personal_source=None):
    """Открыть черновик; панель макетов обязательна только для сценариев выбора макета."""
    page.goto(base_url.rstrip('/') + '/dashboard/presentations', wait_until='domcontentloaded')
    page.locator('a[href*="edit_pres?presentation_id="]').first.wait_for(state='visible', timeout=90_000)
    page.get_by_role('button', name='Выбрать шаблон Создать презентацию из шаблона',
                     exact=True).click()
    dialog = page.get_by_role('dialog').filter(has_text='Выберите шаблон')
    dialog.wait_for(state='visible')
    if personal_source:
        template_group = "Мои шаблоны"
    group = dialog.get_by_role('radio', name=template_group, exact=True)
    if group.get_attribute("aria-checked") != "true":
        group.click()
    cards = dialog.locator('img[class*="templateCardImage"]')
    choice = cards.first
    if template_id is not None:
        choice = dialog.locator(
            f'img[class*="templateCardImage"][src*="basic_template%2F{int(template_id)}%2F"]')
    link = dialog.get_by_role('link', name='Создать презентацию', exact=True)
    if personal_source:
        link.wait_for(state='visible')
        if parse_qs(urlsplit(link.get_attribute('href')).query).get('presentation_id') != [str(personal_source)]:
            choice = dialog.locator(f'img[src*="{personal_source}"]')
            choice.click(timeout=10000)
    else:
        choice.click()
    target = link.get_attribute('href')
    source_url = urlsplit(target or '')
    base = urlsplit(base_url)
    if (source_url.scheme, source_url.netloc, source_url.path) != (
            base.scheme, base.netloc, '/dashboard/edit_pres'):
        raise ValueError('Ссылка создания не ведёт в редактор выбранного стенда')
    source_id = int(parse_qs(source_url.query)['presentation_id'][0])
    assert source_id > 0, 'Не определён шаблон-источник'
    if personal_source:
        assert source_id == personal_source, 'Выбран другой шаблон'
    link.click()
    page.wait_for_url(target, wait_until='commit', timeout=60_000)
    if not require_picker:
        expect(page.locator('#editorLayer')).to_be_visible(timeout=120_000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=120_000)
        expect(page.get_by_test_id('preview-button')).to_be_enabled(timeout=60_000)
        return source_id
    panel = page.locator('#guide-templates')
    expect(panel).to_be_visible(timeout=60_000)
    expect(panel.locator('[data-testid^="template-item-"]').first).to_be_visible(timeout=60_000)
    return source_id


@dataclass
class OwnedDocument:
    page: object
    client: object
    token: object = field(repr=False)  # секрет не должен попадать в pytest repr fixtures
    id: int
    text_id: str

    def read(self):
        return get_presentation_json(self.client, self.token, self.id)


def create_ui_document(page, base_url, client, token, *, template=False,
                       template_group="Готовые шаблоны", personal_source=None):
    created = []
    source_id = None
    def saved(response):
        if response.request.method != 'POST' or '/api/rest_presentation' not in response.url:
            return
        body = response.request.post_data_json
        if not isinstance(body, dict) or str(body.get('mode', '')).lower() != 'set':
            return
        if int(body.get('id_pres') or 0) not in (0, *created):
            return
        result = response.json()
        presentation_id = result.get('presentation_id') or result.get('id')
        if result.get('success') is True and presentation_id:
            if int(presentation_id) == source_id:
                return  # источник никогда не становится собственной копией для cleanup
            created.append(int(presentation_id))
    page.on('response', saved)
    try:
        if template:
            open_editor(page, base_url + '/dashboard/edit_pres?type_presentation=template')
            template_choice = page.locator('[data-testid^="template-item-"]').first
            expect(template_choice).to_be_visible(timeout=15000)
            template_choice.click()
            expect(template_choice).to_be_hidden()
        else:
            source_id = open_ui_draft(page, base_url, require_picker=False,
                                      template_group=template_group, personal_source=personal_source)
        close_templates_panel(page)
        text_id = _create_text_block(page, 'Основной текст', 'main')
        marker = 'QA-owned-' + uuid4().hex
        _type_and_save_text(page, text_id, marker)
        for _ in range(480):
            if created:
                break
            page.wait_for_timeout(250)
        assert created, 'UI save не вернул собственный presentation_id'
        presentation_id = created[0]
        assert presentation_id > 0 and presentation_id != source_id
        wait_for_presentation_json(page, client, token, presentation_id,
                                  lambda p: marker in str(p['slides']), description='UI fixture сохранена по своему ID')
        _record_document('created', presentation_id, marker)
        return OwnedDocument(page, client, token, presentation_id, text_id)
    except Exception:
        for presentation_id in set(created):
            delete_presentation(client, token, presentation_id, owner='failed-ui-fixture', raise_on_failure=True)
            _record_document('cleaned', presentation_id)
        raise
    finally:
        page.remove_listener('response', saved)


def dispose_ui_document(document):
    delete_presentation(document.client, document.token, document.id,
                        owner='coverage-ui-created', raise_on_failure=True)
    _record_document('cleaned', document.id)
