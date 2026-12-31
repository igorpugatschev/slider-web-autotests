"""28010: независимые генерации с собственными документами и артефактами."""
from __future__ import annotations

import json
import os
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import delete_presentation, get_presentation_json, wait_for_presentation_json, _dashboard_presentation_ids
from tests.ui.test_editor_pptx_fidelity import _export_pptx
from utils.ui_runtime import redact_diagnostic_text
from utils.api_steps import authorized_post

TEMPLATE_PRESENTATION = None
SOURCE = """Слайд 1. Контроль поставки
Заголовок: План поставки
Заказ А-17: 24 коробки. Срок поставки — 21 октября 2026 года.
Перед отгрузкой сотрудник склада сверяет состав заказа с накладной, проверяет целостность упаковки и читаемость маркировки. Коробки размещают так, чтобы этикетки оставались видимыми при приёмке. Ответственный связывается с получателем и согласует место разгрузки. В сопроводительном сообщении указывают состав партии и контакт сотрудника, который сможет ответить на вопросы. Изменения в составе заказа фиксируют до передачи перевозчику; устные договорённости не заменяют обновлённую накладную. Эти действия нужны, чтобы при получении было понятно, какая партия приехала и кто отвечает за её комплектацию.
Слайд 2. Проверка качества
Заголовок: Приёмка партии
Проверить 8 образцов. Допустимое число дефектов — 0.
Получатель сначала сопоставляет маркировку с накладной, затем осматривает упаковку и выбирает образцы из разных коробок. Результат проверки записывают в журнале приёмки. Если обнаружены повреждения, партию не смешивают с уже принятым товаром: её размещают отдельно и сообщают ответственному сотруднику. Фотографии помогают описать состояние упаковки и характер повреждения. До согласования дальнейших действий спорные коробки сохраняют в исходном виде. После успешной проверки получатель подтверждает приёмку и передаёт сведения о размещении товара сотрудникам склада.
"""


def _strings(value):
    if isinstance(value, dict):
        # Поля шаблона и placeholder не отображаются как текст слайда.
        if value.get('type') == 'text' and isinstance(value.get('value'), (dict, list)):
            yield from _strings(value['value'])
            return
        if value.get('type') == 'text' and isinstance(value.get('text'), str):
            yield value['text']
        for key, item in value.items():
            if key not in {'placeholder', 'templateList', 'smartRepeat'}:
                yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _write_source_docx(path, text):
    """Минимальный OOXML без дополнительной зависимости python-docx."""
    ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'  # nosecrets: публичная XML-схема стандарта OOXML
    document = ET.Element(f'{{{ns}}}document')
    body = ET.SubElement(document, f'{{{ns}}}body')
    for line in text.splitlines():
        paragraph = ET.SubElement(body, f'{{{ns}}}p')
        run = ET.SubElement(paragraph, f'{{{ns}}}r')
        ET.SubElement(run, f'{{{ns}}}t').text = line
    content_types = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'  # nosecrets: публичная XML-схема стандарта OOXML
    relations = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'  # nosecrets: публичная XML-схема стандарта OOXML
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as package:
        package.writestr('[Content_Types].xml', content_types)
        package.writestr('_rels/.rels', relations)
        package.writestr('word/document.xml', ET.tostring(document, encoding='utf-8', xml_declaration=True))


@pytest.fixture
def generation_account_ready(api_client, auth_token, ui_base_url):
    """До дорогих запросов проверить доступ аккаунта к обязательному экспорту."""
    response = authorized_post(api_client, "/api/get_session_email", auth_token, headers={"Origin": ui_base_url, "Referer": f"{ui_base_url}/dashboard"}, json={"mode": "get"})
    assert response.status_code == 200, 'TEST_DATA_LIMITATION: не прочитан тариф аккаунта'
    account_type = response.json().get('account_type')
    assert isinstance(account_type, int) and account_type >= 2, (
        'TEST_DATA_LIMITATION: для полного сценария требуется аккаунт с PPTX-экспортом'
    )
    return account_type


@pytest.mark.ui
def test_generation_entry_ready(authed_page, ui_base_url, generation_account_ready):
    authed_page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
    expect(authed_page.get_by_role('heading', name='Презентации', exact=True).locator('visible=true').first).to_be_visible(timeout=30000)
    expect(authed_page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True)).to_be_enabled()
    authed_page.wait_for_load_state('networkidle', timeout=20000)
    observed_errors = []
    authed_page.on('pageerror', lambda error: observed_errors.append(redact_diagnostic_text(str(error))))
    authed_page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True).click()
    iframe = authed_page.locator('iframe[src*="/dashboard/create_ai"]')
    ready = authed_page.get_by_role('radio', name='Готовые шаблоны', exact=True)
    report = Path(os.environ['QA_TASK_REPORT_DIR']) / 'entry'
    report.mkdir(parents=True, exist_ok=True)
    try:
        expect(iframe.or_(ready)).to_be_visible(timeout=5000)
    finally:
        (report / 'entry.txt').write_text(redact_diagnostic_text(authed_page.locator('body').inner_text()))
        (report / 'entry.json').write_text(json.dumps({'url': authed_page.url, 'pages': [p.url for p in authed_page.context.pages], 'frames': [f.url for f in authed_page.frames], 'pageerrors': observed_errors, 'iframe_src': iframe.get_attribute('src') if iframe.count() else None}, ensure_ascii=False, indent=2))
        authed_page.screenshot(path=str(report / 'entry.png'))



@pytest.mark.ai
@pytest.mark.ai_transport
@pytest.mark.parametrize('mode', ['topic', 'source', 'verbatim', 'docx', 'partial-image'])
def test_generation_mvp_preserves_result(authed_page, ui_base_url, api_client, auth_token, mode, generation_account_ready, tmp_path):
    page = authed_page
    report = Path(os.environ['QA_TASK_REPORT_DIR']) / mode
    report.mkdir(parents=True, exist_ok=True)
    statuses = []
    failures = []
    owned_before = set(_dashboard_presentation_ids(api_client, auth_token, 'my', 0))
    completed = []
    def finished(request):
        response = request.response()
        if response is None:
            return
        path = urlsplit(response.url).path
        if path == '/ai/v1/llm':
            try:
                data = response.json()
                diagnostic = {key: data.get(key) for key in ('success', 'error', 'model', 'usage')}
                diagnostic['choices'] = [
                    {'finish_reason': choice.get('finish_reason'),
                     'content': redact_diagnostic_text(str((choice.get('message') or {}).get('content'))),
                     'function': ((choice.get('message') or {}).get('function_call') or {}).get('name')}
                    for choice in data.get('choices', [])
                ]
                if mode == 'docx' and 'А-17' in json.dumps(request.post_data_json or {}, ensure_ascii=False):
                    receipt['docx_source_received_by_llm'] = True
                diagnostic['requested_tool'] = ((data.get('DEBUG-RESPONSE') or {}).get('tool_choice'))
                completed.append({'path': path, 'status': response.status, 'seconds': round(time.monotonic() - started, 2),
                                  'body': {key: redact_diagnostic_text(json.dumps(value, ensure_ascii=False)) for key, value in diagnostic.items()}})
            except Exception as exc:
                completed.append({'path': path, 'body_error': type(exc).__name__})
            (report / 'completed-ai.json').write_text(json.dumps(completed, ensure_ascii=False, indent=2))
    page.on('requestfinished', finished)
    page.on('console', lambda message: failures.append({'console_error': redact_diagnostic_text(message.text)}) if message.type == 'error' else None)
    page.on('requestfailed', lambda request: failures.append({'path': urlsplit(request.url).path, 'failure': request.failure}))
    page.on('pageerror', lambda error: failures.append({'pageerror': redact_diagnostic_text(str(error))}))
    form = page
    page.on('response', lambda response: statuses.append({
        'path': urlsplit(response.url).path, 'status': response.status,
    }) if any(part in response.url for part in ('/ai/', '/gigachat', '/slider_ai', '/yandex_art/')) else None)
    generated_id = None
    started = time.monotonic()
    print(f'{mode}: вход в генерацию', flush=True)
    receipt = {'mode': mode, 'status': 'RUNNING', 'template_source': TEMPLATE_PRESENTATION}
    try:
        page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
        if owned_before:
            expect(page.locator('a[href*="edit_pres?presentation_id="]').first).to_be_visible()
        page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True).click()
        iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
        template = page.get_by_role('button', name='Продолжить с этим шаблоном', exact=True)
        template.click()
        expect(iframe).to_be_visible()
        template_id = int(parse_qs(urlsplit(iframe.get_attribute('src')).query)['template_presentation_id'][0])
        receipt['template_id'] = template_id
        form = iframe.content_frame
        prompt = form.locator('textarea#editContent')
        expect(prompt).to_be_visible(timeout=30_000)
        if mode == 'partial-image':
            text = 'Создай ровно два слайда о проверке качества поставки: план и приёмка партии. На каждом слайде нужно изображение складской коробки. На втором слайде три конкретных правила.'
        elif mode == 'docx':
            docx_path = tmp_path / 'qa-source.docx'
            _write_source_docx(docx_path, SOURCE)
            inputs = form.locator('input[type="file"]')
            accepts = inputs.evaluate_all('(inputs) => inputs.map(i => i.accept)')
            selected = next((i for i, accept in enumerate(accepts) if 'docx' in accept or 'wordprocessingml' in accept), None)
            if selected is None and len(accepts) == 1:
                selected = 0
            assert selected is not None, f'В форме не найдено вложение DOCX: {accepts}'
            inputs.nth(selected).set_input_files(str(docx_path))
            expect(form.get_by_text(docx_path.name, exact=True)).to_be_visible(timeout=30000)
            receipt['docx_paragraphs'] = len(SOURCE.splitlines())
            text = 'Создай ровно два слайда по прикреплённому DOCX: План поставки и Приёмка партии. Сохрани числа и порядок разделов.'
        elif mode == 'topic':
            text = 'Создай ровно два слайда о проверке качества поставки: план и приёмка партии. На втором слайде три конкретных правила.'
        else:
            # Более 1000 символов переключают форму в режим «По тексту» по коду candidate.
            source_text = SOURCE if mode == 'verbatim' else SOURCE.replace('Слайд 1. Контроль поставки\nЗаголовок: ', '').replace('Слайд 2. Проверка качества\nЗаголовок: ', '')
            text = ('Сохрани весь текст исходных двух слайдов дословно, без дополнений.\n' if mode == 'verbatim' else 'Создай ровно два слайда на основе исходного текста. Сохрани числа и порядок разделов.\n') + source_text
        prompt.fill(text)
        image_choice = 'ИИ' if mode == 'partial-image' else 'Нет'
        form.locator('#guide-create-presentation-picture').get_by_text(image_choice, exact=True).click()
        image_failures = []
        failed_image_prompt = []
        def fail_one_image(route):
            if route.request.method != 'POST':
                route.continue_()
                return
            body = route.request.post_data_json or {}
            key = json.dumps(body.get('messages') or body.get('promt'), ensure_ascii=False, sort_keys=True)
            if not failed_image_prompt:
                failed_image_prompt.append(key)
            if key == failed_image_prompt[0]:
                image_failures.append(urlsplit(route.request.url).path)
                route.fulfill(status=500, json={'success': False, 'error': 'QA_CONTROLLED_IMAGE_FAILURE'})
            else:
                route.continue_()
        if mode == 'partial-image':
            page.route('**/api/*/yandex_art/generate*', fail_one_image)
        classification_failures = []
        def fail_classification_once(route):
            body = route.request.post_data or ''
            if 'classify_slide_content_mode' in body and not classification_failures:
                classification_failures.append(True)
                route.fulfill(status=200, json={'error': 'QA controlled classification failure'})
            else:
                route.continue_()
        if mode == 'source':
            page.route('**/ai/v1/llm*', fail_classification_once)
        form.locator('#guide-create-presentation-btn').click()
        if mode == 'source':
            expect(form.get_by_role('alert').filter(has_text='Повторите запрос.')).to_be_visible(timeout=45000)
            assert classification_failures, 'Классификатор не был перехвачен: проверьте актуальный маршрут'
            expect(prompt).to_have_value(text)
            expect(form.locator('#guide-create-presentation-btn')).to_be_enabled()
            receipt['classification_error_and_input'] = 'PASS'
            page.unroute('**/ai/v1/llm*', fail_classification_once)
            form.locator('#guide-create-presentation-btn').click()
        create = form.get_by_role('button', name='Создать', exact=True, disabled=False)
        alert = form.get_by_role('alert')
        expect(create.or_(alert)).to_be_visible(timeout=360_000)
        if alert.is_visible():
            message = alert.inner_text()
            receipt['first_generation_error'] = redact_diagnostic_text(message)
            assert 'Модель не вернула требования' in message, f'Ошибка подготовки: {message}'
            expect(prompt).to_have_value(text)
            expect(form.locator('#guide-create-presentation-btn')).to_be_enabled()
            form.locator('#guide-create-presentation-btn').click()
            receipt['upstream_format_retry'] = 1
        expect(create).to_be_visible(timeout=360_000)
        receipt['structure_seconds'] = round(time.monotonic() - started, 2)
        print(f"{mode}: структура готова за {receipt['structure_seconds']} с", flush=True)
        page.screenshot(path=str(report / 'structure.png'))
        receipt['structure_text'] = form.locator('body').inner_text()
        expect(form.locator('[class*="cardNumber"]')).to_have_count(2, timeout=5_000)
        create.click()
        page.wait_for_url(lambda url: bool(re.search(r'presentation_id=(\d+)', str(url))) and '/edit_pres' in str(url), timeout=180_000)
        expect(page.locator('#editorLayer')).to_be_visible(timeout=90_000)
        # UI перестаёт показывать незавершённую генерацию; документ читается отдельно.
        # URL сначала содержит ID шаблона. Новый ID подтверждается сменой URL
        # и появлением документа в собственной библиотеке аккаунта.
        page.wait_for_url(lambda url: bool(re.search(r'presentation_id=(\d+)', str(url))) and
                          int(re.search(r'presentation_id=(\d+)', str(url)).group(1)) != template_id, timeout=90_000)
        new_id = int(re.search(r'presentation_id=(\d+)', page.url).group(1))
        assert new_id not in owned_before
        assert new_id in _dashboard_presentation_ids(api_client, auth_token, 'my', new_id)
        generated_id = new_id
        receipt['presentation_id'] = generated_id
        (report / 'owned-document.json').write_text(json.dumps({'id': generated_id, 'template_id': template_id}))
        expect(page.locator('#guide-create-presentation')).to_be_enabled(timeout=600_000)
        expect(page.get_by_text('Генерация текста...', exact=True)).to_have_count(0, timeout=5_000)
        receipt['generation_seconds'] = round(time.monotonic() - started, 2)
        print(f"{mode}: генерация завершена за {receipt['generation_seconds']} с", flush=True)
        payload = wait_for_presentation_json(
            page, api_client, auth_token, generated_id,
            lambda data: len(data.get('slides', [])) == 2 and bool(list(_strings(data))),
            description='Два заполненных слайда после генерации', timeout_ms=180_000,
        )
        (report / 'saved.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        texts = list(_strings(payload))
        assert len(payload.get('slides', [])) == 2, 'Число слайдов отличается от явно заданных двух'
        assert texts and any(len(t.split()) > 3 for t in texts), 'Нет заполненного содержимого'
        if mode in ('source', 'verbatim', 'docx'):
            slide_texts = [re.sub(r'\s+', ' ', ' '.join(_strings(slide))).strip() for slide in payload['slides']]
            for index, heading in enumerate(('План поставки', 'Приёмка партии')):
                assert slide_texts[index].count(heading) == 1, f'Заголовок {heading} потерян, продублирован или перенесён в другой раздел'
            assert re.search(r'(?<!\d)24(?!\d)', slide_texts[0]), 'Содержимое первого раздела не попало на первый слайд'
            assert re.search(r'(?<!\d)8(?!\d)', slide_texts[1]), 'Содержимое второго раздела не попало на второй слайд'
            combined = re.sub(r'\s+', ' ', ' '.join(texts)).strip()
            for value in ('24', '21', '2026', '8', '0'):
                assert re.search(r'(?<!\d)' + value + r'(?!\d)', combined), f'Потеряно исходное число {value}'
            if mode == 'verbatim':
                expected_lines = [line.strip() for line in SOURCE.splitlines() if line.strip() and not line.startswith(('Слайд ', 'Заголовок:'))]
                expected_sentences = [sentence for line in expected_lines for sentence in re.split(r'(?<=[.!?])\s+', line)]
                for sentence in expected_sentences:
                    assert re.sub(r'\s+', ' ', sentence) in combined, f'Изменена или потеряна дословная формулировка: {sentence[:80]}'
        if mode == 'partial-image':
            assert image_failures, 'TEST_DATA_LIMITATION: не достигнут запрос генерации изображения; отказ не проверен'
            receipt['controlled_image_failure_requests'] = len(image_failures)
            receipt['controlled_image_failure_paths'] = image_failures
            receipt['other_content_survived_image_failure'] = 'PASS'
        if mode == 'docx':
            assert receipt.get('docx_source_received_by_llm'), 'Не подтверждено извлечение исходника DOCX в реальный запрос ИИ'
        page.screenshot(path=str(report / 'generated.png'))
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=60_000)
        reopened = get_presentation_json(api_client, auth_token, generated_id)
        assert list(_strings(reopened)) == texts, 'Текст изменился после повторного открытия'
        assert len(reopened.get('slides', [])) == len(payload['slides'])
        exported = report / 'generated.pptx'
        _export_pptx(page, exported, timeout=120000)
        with zipfile.ZipFile(exported) as archive:
            slide_files = sorted(name for name in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', name))
            assert len(slide_files) == 2, 'Экспорт изменил число слайдов'
            exported_text = [' '.join(node.text or '' for node in ET.fromstring(archive.read(name)).findall('.//{*}t')) for name in slide_files]
            assert all(text.strip() for text in exported_text), 'Экспорт содержит пустой слайд'
        receipt['pptx_export'] = {'slides': 2, 'bytes': exported.stat().st_size, 'status': 'PASS'}
        receipt['status'] = 'PASS'
        print(f'{mode}: сохранение, открытие и PPTX — PASS', flush=True)
    except Exception as exc:
        receipt['status'] = 'FAILED_PROBE'
        receipt['error_type'] = type(exc).__name__
        receipt['error'] = redact_diagnostic_text(str(exc))[:1500]
        if generated_id is not None:
            (report / 'failed-saved.json').write_text(json.dumps(get_presentation_json(api_client, auth_token, generated_id), ensure_ascii=False, indent=2))
        receipt['visible_text'] = form.locator('body').inner_text() if page.locator('iframe[src*="/dashboard/create_ai"]').count() else page.locator('body').inner_text()
        page.screenshot(path=str(report / 'failure.png'))
        raise
    finally:
        receipt['duration_seconds'] = round(time.monotonic() - started, 2)
        receipt['responses'] = statuses
        receipt['completed_ai'] = completed
        receipt['failures'] = failures
        if generated_id is not None:
            cleanup = delete_presentation(api_client, auth_token, generated_id, owner='28010', raise_on_failure=True)
            receipt['cleanup'] = str(cleanup)
        (report / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}
