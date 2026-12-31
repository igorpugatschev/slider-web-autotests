"""29008: выборочное применение стиля; каждый сценарий владеет отдельным документом."""
from __future__ import annotations

import json
import html
import os
import re
from copy import deepcopy
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation, delete_presentation, get_presentation_json,
    set_presentation_json, wait_for_presentation_json,
)
from tests.ui.helpers.editor_entry import login
from tests.ui.test_editor_global_style_settings_order import _open_style_settings
from utils.auth import login_access_token
from config import settings as _settings
from utils.api_steps import authorized_get


@pytest.fixture(scope='session')
def style_role():
    worker = os.getenv('PYTEST_XDIST_WORKER', 'gw0')
    variant = os.getenv('QA_STYLE_BROWSER', 'chrome')
    roles = {'chrome': ['VALID', 'SECOND'], 'yandex': ['THIRD', 'TEST']}
    role = os.getenv('QA_STYLE_ROLE') or roles[variant][int(worker.removeprefix('gw')) % 2]
    assert os.getenv(role+'_EMAIL') and os.getenv(role+'_PASSWORD'), 'Не настроен отдельный аккаунт worker'
    return role


@pytest.fixture
def auth_token(api_client, style_role):
    return login_access_token(api_client, email_variable=style_role+'_EMAIL',
        password_variable=style_role+'_PASSWORD',role_label='29008 '+style_role,on_missing='fail')


@pytest.fixture(scope='session')
def style_browser(playwright):
    """Отдельный процесс браузера; пользовательская ручная сессия не затрагивается."""
    variant = os.getenv('QA_STYLE_BROWSER', 'chrome')
    executable = {'chrome': '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                  'yandex': '/Applications/Yandex.app/Contents/MacOS/Yandex'}[variant]
    browser = playwright.chromium.launch(executable_path=executable, headless=True,
        args=(['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
              if os.getenv('QA_STYLE_SOFTWARE_GL') == '1' else []))
    yield browser
    browser.close()


@pytest.fixture
def style_storage_state(style_browser, ui_base_url, style_role):
    context = style_browser.new_context(viewport={'width':1680,'height':1050})
    page = context.new_page()
    try:
        login(page, ui_base_url, email=os.environ[style_role+'_EMAIL'], password=os.environ[style_role+'_PASSWORD'])
        class PrivateStorageState(dict):
            def __repr__(self):
                return '<storage state redacted>'
        return PrivateStorageState(context.storage_state())
    finally:
        context.close()


@pytest.fixture
def style_case(style_browser, style_storage_state, ui_base_url, api_client, auth_token, style_role, request):
    pid = create_disposable_presentation(api_client, auth_token)
    context = style_browser.new_context(viewport={'width': 1680, 'height': 1050}, storage_state=style_storage_state)
    page = context.new_page()
    errors = []
    operations = []
    def observe(response):
        if '/api/rest_presentation' in response.url:
            try:
                data = response.request.post_data_json or {}
                operations.append({'id':data.get('id_pres'),'mode':data.get('mode'),'status':response.status})
            except Exception:
                pass
    page.on('response', observe)
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
    directory = Path(os.environ['SLIDER_QA_EVIDENCE_DIR']) / request.node.name
    directory.mkdir(parents=True, exist_ok=True)
    try:
        if getattr(request, 'param', False):
            prepared = _mixed_fixture(get_presentation_json(api_client, auth_token, pid))
            if getattr(request.node,'callspec',None) and request.node.callspec.params.get('kind')=='table':
                prepared['slides'][0]['items']=[i for i in prepared['slides'][0]['items'] if i['id']!=7107]
            if str(request.param).startswith('svg'):
                prepared['slides'][0]['items'].append({'id':7108,'type':'image','slideId':1,'media':f'{ui_base_url}/qa-29008/{pid}.svg','mimeType':'svg','width':100,'height':100,'left':1500,'top':800,'zIndex':8,'opacity':1,'angle':0,'groupId':None,'parentId':None,'newItem':False,'isEditable':False})
            set_presentation_json(api_client, auth_token, pid, prepared)
            actual = get_presentation_json(api_client, auth_token, pid)
            assert [i['id'] for i in actual['slides'][0]['items']] == [i['id'] for i in prepared['slides'][0]['items']], 'Не подтверждена подготовка изолированных объектов'
        if str(getattr(request, 'param', '')).startswith('svg'):
            svg = SVG.replace('#112233', '#E3F261') if request.param == 'svg-colored' else SVG
            page.route(f'**/qa-29008/{pid}.svg', lambda route: route.fulfill(status=200,content_type='image/svg+xml',body=svg))
        print(f"29008: создана отдельная презентация {pid}; вход и настройки", flush=True)
        _open_style_settings(page, ui_base_url, pid)
        assert f'presentation_id={pid}' in page.url, 'UI открыл другой документ — нарушение изоляции данных'
        if getattr(request.node, 'callspec', None) and request.node.callspec.params.get('kind') == 'table':
            from tests.ui.editor_tables_helpers import (create_table, single_click_cell, double_click_cell, wait_for_cell_editing_surface, type_cell_text)
            _back(page, pid)
            create_table(page, rows=2, columns=2)
            single_click_cell(page, row=1, column=1)
            double_click_cell(page, row=1, column=1)
            wait_for_cell_editing_surface(page)
            type_cell_text(page, 'QA стиль таблицы')
            # Escape отменяет буфер; реальный blur завершает пользовательский ввод.
            page.locator('[data-cur-board="current"]').click(position={'x':10,'y':10})
            def table_text_saved(document):
                for slide in document['slides']:
                    for item in slide['items']:
                        if item.get('chartType') == 'table':
                            data = json.loads(item['chartData'])
                            cell_value = data['data']['values'][0][0]['value']
                            (directory/'table-input-value.json').write_text(json.dumps(cell_value,ensure_ascii=False,indent=2))
                            (directory/'table-input-document.json').write_text(json.dumps(document,ensure_ascii=False,indent=2))
                            # UI хранит буквальную подпись в label.templates[].after,
                            # тогда как вычисляемые v/m могут оставаться пустыми.
                            cell = data['data']['values'][0][0]
                            templates = cell.get('customFormat',{}).get('label',{}).get('templates',[])
                            values = [cell_value.get('v'), cell_value.get('m')]
                            values.extend(t.get('after') for t in templates)
                            if any(html.unescape(re.sub(r'<[^>]*>', '', str(value))).replace('\u00a0',' ').strip() == 'QA стиль таблицы' for value in values):
                                return True
                return False
            table_doc = _readback(page, api_client, auth_token, pid,
                table_text_saved,
                'созданная таблица и введённый через UI текст сохранены')
            table_item=max((i for slide in table_doc['slides'] for i in slide['items'] if i.get('chartType')=='table'),key=lambda i:int(i['id']))
            table_data=json.loads(table_item['chartData'])
            if request.node.callspec.params.get('ownership') == 'individual':
                table_data['data']['values'][0][0]['customFormat']['label'].update(
                    font={'size':77},
                    color={'colors':[{'value':'#734219'}]})
            table_item['chartData']=json.dumps(table_data,ensure_ascii=False)
            page.goto('about:blank')
            set_presentation_json(api_client,auth_token,pid,table_doc)
            verified_table = get_presentation_json(api_client,auth_token,pid)
            verified_item = next(i for slide in verified_table['slides'] for i in slide['items'] if str(i['id']) == str(table_item['id']))
            assert table_text_saved(verified_table), 'Не подтверждена запись текста тестовой ячейки'
            (directory/'table-before.json').write_text(json.dumps(table_doc,ensure_ascii=False))
            _open_style_settings(page, ui_base_url, pid)
        yield page, pid, directory
    finally:
        from utils.ui_runtime import redact_diagnostic_text
        (directory / 'console-errors.json').write_text(json.dumps([redact_diagnostic_text(e) for e in errors], ensure_ascii=False, indent=2))
        (directory / 'operations.json').write_text(json.dumps(operations, indent=2))
        report = getattr(request.node, 'rep_call', None)
        (directory / 'outcome.json').write_text(json.dumps({'outcome': getattr(report, 'outcome', 'SETUP_ERROR'), 'failure': str(report.longrepr)[-10000:] if report and report.failed else None},ensure_ascii=False))
        if not page.is_closed():
            page.screenshot(path=str(directory / 'final.png'))
        context.close()
        result = delete_presentation(api_client, auth_token, pid)
        (directory / 'cleanup.json').write_text(json.dumps({'presentation_id': pid,
            'cleanup': str(result)}, ensure_ascii=False, indent=2))


def _header_save(page):
    return page.locator('.setting-page').get_by_role('button', name='Сохранить', exact=True)


@pytest.mark.parametrize('probe', [0, 1])
def test_style_settings_readiness(style_case, api_client, auth_token, probe):
    """Предварительная проверка: вход, открытие настроек и исходное состояние."""
    page, pid, directory = style_case
    expect(_header_save(page)).to_be_disabled()
    controls = page.locator('.setting-page input, .setting-page button').evaluate_all(
        "els => els.map(e=>({tag:e.tagName,type:e.type,title:e.title,placeholder:e.placeholder,"
        "text:e.textContent,value:e.value,min:e.min,max:e.max,aria:e.getAttribute('aria-label')}))")
    (directory / 'controls.json').write_text(json.dumps(controls, ensure_ascii=False, indent=2))
    payload = get_presentation_json(api_client, auth_token, pid)
    (directory / 'initial-style.json').write_text(json.dumps(
        {k: payload.get(k) for k in ['fonts', 'colors', 'shape', 'isChartRounded', 'isChartGradient']},
        ensure_ascii=False, indent=2))
    (directory / 'panel.txt').write_text(page.locator('.setting-page').inner_text())


SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100" fill="#112233"/></svg>'  # nosecrets: стандартное пространство имён SVG W3C, не адрес сервера проекта


def _mixed_fixture(payload):
    """Разнородные объекты с намеренно индивидуальным оформлением, без чужих метаданных."""
    source = json.loads((Path(__file__).parents[2] / 'data/template_json_cache/template_1765.json').read_text())
    if 'api' in source:
        source = json.loads(source['api']) if isinstance(source['api'], str) else source['api']
    originals = [item for slide in source['slides'] for item in slide['items']]
    selected = []
    for kind in ['title', 'main', 'list_bullet', 'list_number']:
        original = next((i for i in originals if i['type'] == 'text' and i.get('textType') == kind),
                        next(i for i in originals if i['type'] == 'text'))
        item = deepcopy(original)
        item.update(textType=kind, text='<p>QA проверка стиля</p>', fontFamily='Arial',
                    fontSize=77, fontWeight='700', fontStyle='italic', color='#734219',
                    letterSpacing=3, lineHeight=1.7, isUppercase=False,
                    marginData={'marginLeft': 11, 'marginRight': 12, 'marginTop': 13, 'marginBottom': 14})
        selected.append(item)
    selected.append(deepcopy(next(i for i in originals if i['type'] == 'shape')))
    selected[-1].update(backgroundColor='#734219',stroke={'color':'#593176','width':13},
        gradient={'isGradient':False,'angle':37,'startColor':'#734219','endColor':'#593176'},
        borderGradient={'isGradient':False,'angle':73,'startColor':'#593176','endColor':'#734219'})
    selected.append(deepcopy(next(i for i in originals if i['type'] == 'chart' and i.get('chartType') == 'bar')))
    selected.append(deepcopy(next(i for i in originals if i['type'] == 'table')))
    chart = selected[5]
    if isinstance(chart.get('chartData'), str):
        chart['chartData'] = json.loads(chart['chartData'])
    chart['chartData'].setdefault('contexts', {}).setdefault('theme', {}).setdefault('font', {})['font'] = {'family':'Arial', 'size':77, 'weight':'700', 'style':'italic'}
    chart['chartData'].setdefault('contexts',{}).setdefault('style',{}).update(useGradient=False,useSmooth=False)
    chart['chartData'] = json.dumps(chart['chartData'])
    for index, item in enumerate(selected):
        item.update(id=7101+index, slideId=1, left=60+(index % 3)*580, top=50+(index//3)*280,
                    width=460, height=180, zIndex=index+1, parentId=None, groupId=None,
                    newItem=False, isEditable=False)
    result = deepcopy(payload)
    slide = deepcopy(result['slides'][0])
    slide.update(id=1, items=selected, order=0, itemCount=len(selected), maxLayer=len(selected))
    result.update(slides=[slide], maxId=7110, slideMaxId=1, groupedItems=[])
    return result


def _palette_input(page, title='Акцент 1'):
    return page.locator('.menu-section-setting-page').locator(f'[title="{title}"]').locator('input[type="text"]').last


def _fill_color(page, value, title='Акцент 1'):
    field = _palette_input(page, title)
    field.fill(value.lstrip('#'))
    field.press('Tab')
    expect(field).to_have_value(value.lstrip('#').upper())


def _confirm(page, mode, directory):
    _header_save(page).click()
    dialog = page.get_by_role('dialog', name='Сохранение настроек стиля')
    expect(dialog).to_be_visible()
    expect(dialog.locator('input[value="changed"]')).to_be_checked()
    dialog.locator(f'input[value="{mode}"]').check()
    page.screenshot(path=str(directory / 'confirmation.png'))
    dialog.get_by_role('button', name='Сохранить', exact=True).click()
    expect(dialog).to_be_hidden(timeout=30_000)
    expect(_header_save(page)).to_be_disabled(timeout=15_000)


def _back(page, pid):
    page.locator('.setting-page').get_by_role('button', name='Назад', exact=True).click()
    expect(page.locator('.setting-page')).to_be_hidden(timeout=30_000)
    assert f'presentation_id={pid}' in page.url, f'После выхода открыт чужой документ: ожидался {pid}, получен {page.url}'


def _readback(page, api_client, token, pid, predicate, description):
    return wait_for_presentation_json(page, api_client, token, pid, predicate,
        description=description, timeout_ms=60_000)


@pytest.mark.parametrize('action', ['revert', 'normalized-color', 'cancel-settings', 'back',
    'cancel-dialog', 'close-dialog', 'escape-dialog', 'save-changed', 'save-all', 'template-cancel'])
def test_style_settings_lifecycle(style_case, api_client, auth_token, action):
    """C01–07/C15–17: переходы независимы и используют разные документы."""
    page, pid, directory = style_case
    print(f'29008: начало {directory.name}', flush=True)
    before = get_presentation_json(api_client, auth_token, pid)
    original = _palette_input(page).input_value()
    expect(_header_save(page)).to_be_disabled()
    if action == 'normalized-color':
        _fill_color(page, original.lower())
        expect(_header_save(page)).to_be_disabled()
        return
    _fill_color(page, '2468AC')
    expect(_header_save(page)).to_be_enabled()
    if action == 'revert':
        _fill_color(page, '3579BD')
        _fill_color(page, original)
        expect(_header_save(page)).to_be_disabled()
        return
    if action == 'cancel-settings':
        page.locator('.setting-page').get_by_role('button', name='Отмена', exact=True).click()
        expect(_palette_input(page)).to_have_value(original)
        expect(_header_save(page)).to_be_disabled()
    elif action == 'back':
        _back(page, pid)
        _readback(page, api_client, auth_token, pid,
            lambda d: d['colors']['accent1'].lower() == before['colors']['accent1'].lower(),
            'выход без применения сохранил исходную палитру')
    elif action in ['save-changed', 'save-all']:
        _confirm(page, 'changed' if action == 'save-changed' else 'all', directory)
        _back(page, pid)
        saved = _readback(page, api_client, auth_token, pid,
            lambda d: d['colors']['accent1'].lower() == '#2468ac', 'применённый цвет сохранён')
        assert all(saved['colors'][k] == v for k, v in before['colors'].items() if k != 'accent1')
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
        _open_style_settings(page, page.url.split('/dashboard')[0], pid)
        expect(_palette_input(page)).to_have_value('2468AC')
        expect(_header_save(page)).to_be_disabled()
    else:
        if action == 'template-cancel':
            page.get_by_role('button', name='Сохранить как шаблон', exact=True).click()
        else:
            _header_save(page).click()
        dialog = page.get_by_role('dialog', name='Сохранение настроек стиля')
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role('radio')).to_have_count(2)
        expect(dialog.locator('input[value="changed"]')).to_be_checked()
        dialog.locator('input[value="all"]').check()
        expect(dialog.locator('input[value="changed"]')).not_to_be_checked()
        if action == 'close-dialog':
            dialog.get_by_role('button', name='Закрыть', exact=True).click()
        elif action == 'escape-dialog':
            dialog.press('Escape')
        else:
            dialog.get_by_role('button', name='Отменить', exact=True).click()
        expect(dialog).to_be_hidden()
        # Закрытие подтверждения не применяет черновик к документу.
        _back(page, pid)
        actual = _readback(page, api_client, auth_token, pid,
            lambda d: d['colors']['accent1'].lower() == before['colors']['accent1'].lower(),
            'закрытое подтверждение не применяет палитру')
        assert actual.get('isTemplate') == before.get('isTemplate')
    observed = get_presentation_json(api_client, auth_token, pid)
    (directory / 'result.json').write_text(json.dumps({'action': action,
        'colors': observed['colors'], 'isTemplate': observed.get('isTemplate')}, ensure_ascii=False, indent=2))


@pytest.mark.parametrize('style_case', [True], indirect=True)
@pytest.mark.parametrize('kind,label,ownership', [('title','Заголовок','individual'),
    ('main','Основной текст','individual'),('list','Маркированный список','individual'),
    ('chart','Диаграмма','individual'),('table','Таблица','individual'),('table','Таблица','inherited')])
@pytest.mark.parametrize('mode', ['changed', 'all'])
def test_selective_style_preserves_individual_properties(style_case, api_client, auth_token, kind, label, ownership, mode):
    """C08–14/C16: стиль не перезаписывает индивидуальные свойства в обоих режимах."""
    page, pid, directory = style_case
    print(f'29008: начало {directory.name}', flush=True)
    before = get_presentation_json(api_client, auth_token, pid)
    trigger = page.locator('[title="Стили"] [class*="selectTrigger"]').first
    trigger.click()
    page.get_by_title(label, exact=True).last.click()
    expect(trigger).to_contain_text(label)
    size = page.locator('.menu-section-setting-page [title="Текст"] input[type="number"]')
    expect(size).to_have_count(1)
    size.fill('31')
    size.press('Enter')
    expect(_header_save(page)).to_be_enabled()
    _confirm(page, mode, directory)
    _back(page, pid)
    saved = _readback(page, api_client, auth_token, pid,
        lambda d: d['fonts'][kind]['fontSize'] != before['fonts'][kind]['fontSize'],
        f'{kind}: изменённый размер сохранён')
    initial = {str(i['id']): i for s in before['slides'] for i in s['items']}
    actual = {str(i['id']): i for s in saved['slides'] for i in s['items']}
    matches = [i for i in initial.values() if i['type'] == 'text' and
        (i.get('textType') == kind or kind == 'list' and i.get('textType') in ['list_bullet','list_number'])]
    if kind in ['title','main','list']:
        assert matches, 'Фикстура должна содержать соответствующий текст'
        for old in matches:
            item = actual[str(old['id'])]
            for field in ['fontSize','fontFamily','fontWeight','fontStyle','color','letterSpacing','lineHeight','marginData']:
                assert item.get(field) == old.get(field), f'Индивидуальное свойство {field} перезаписано: {kind}/{mode}'
    unaffected = [i for i in initial.values() if i['type'] == 'text' and i not in matches]
    for old in unaffected:
        item = actual[str(old['id'])]
        for field in ['fontSize','fontFamily','fontWeight','fontStyle','color','letterSpacing','lineHeight','marginData']:
            assert item.get(field) == old.get(field), f'Индивидуальное свойство {field} перезаписано для {old.get("textType")}/{mode}'
    if kind in ['chart','table']:
        object_id = '7106' if kind == 'chart' else max((k for k,i in initial.items() if i.get('chartType')=='table'),key=int)
        old_chart = initial[object_id]['chartData']
        data = actual[object_id]['chartData']
        old_chart = json.loads(old_chart) if isinstance(old_chart, str) else old_chart
        data = json.loads(data) if isinstance(data, str) else data
        if kind == 'chart':
            for field,value in old_chart['contexts']['theme']['font']['font'].items():
                assert data['contexts']['theme']['font']['font'].get(field)==value, f'Индивидуальный параметр диаграммы {field} перезаписан'
        elif ownership == 'individual':
            label = data['data']['values'][0][0]['customFormat']['label']
            prior_label = old_chart['data']['values'][0][0]['customFormat']['label']
            assert label['font']['size'] == 77, 'Индивидуальный размер ячейки перезаписан'
            for field in ['color','align']:
                assert label[field] == prior_label[field], f'Индивидуальное свойство ячейки {field} перезаписано'
        else:
            assert not old_chart['data']['values'][0][0]['customFormat']['label'].get('font'), 'Наследуемая ячейка не должна иметь собственный шрифт'
        expected_size = 77 if ownership == 'individual' else float(saved['fonts']['table']['fontSize'])
    (directory / 'applied.json').write_text(json.dumps({'kind':kind,'mode':mode,'fonts':saved['fonts'],
        'text_items':[{k:i.get(k) for k in ['id','textType','fontSize','fontFamily','color']} for i in actual.values() if i['type']=='text']},ensure_ascii=False,indent=2))
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    reopened = get_presentation_json(api_client, auth_token, pid)
    assert reopened['fonts'][kind] == saved['fonts'][kind]
    reopened_items={str(i['id']):i for slide in reopened['slides'] for i in slide['items']}
    for old in matches:
        for field in ['fontSize','fontFamily','fontWeight','fontStyle','color','letterSpacing','lineHeight','marginData']:
            assert reopened_items[str(old['id'])].get(field)==old.get(field), f'Индивидуальное свойство {field} потеряно после открытия'
    if kind == 'chart':
        reopened_chart=json.loads(reopened_items[object_id]['chartData'])
        for field,value in old_chart['contexts']['theme']['font']['font'].items():
            assert reopened_chart['contexts']['theme']['font']['font'].get(field)==value
    if kind == 'table' and ownership == 'individual':
        reopened_label=json.loads(reopened_items[object_id]['chartData'])['data']['values'][0][0]['customFormat']['label']
        assert reopened_label['font']['size']==77
        assert reopened_label['color']==prior_label['color']
    expect(page.locator('#editorLayer #item_parent').first).to_be_visible(timeout=30_000)
    if kind == 'table':
        table = page.locator(f'#editorLayer #item_parent[data-id="{object_id}"]')
        expect(table).to_be_visible(timeout=30_000)
        (directory/'table-applied.json').write_text(json.dumps({'object_id':object_id,'object':actual[object_id],'global_font':saved['fonts']['table']},ensure_ascii=False,indent=2))
        content = table.locator('[class*="cell-content"]').filter(has_text='QA стиль таблицы').first
        expect(content).to_be_visible()
        expect(content.locator('[class*="cell-text"]')).to_have_css('font-size',f"{expected_size:g}px",timeout=15_000)
        sizes = content.evaluate('''e=>{const w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);let n;const sizes=[];while(n=w.nextNode()){if(n.textContent.trim())sizes.push(parseFloat(getComputedStyle(n.parentElement).fontSize));}return sizes;}''')
        (directory/'table-visible-sizes.json').write_text(json.dumps({'sizes':sizes,'expected':expected_size,'ownership':ownership}))
        assert sizes and any(abs(v-expected_size) < 1 for v in sizes), f'Таблица не отрисовала применённый размер: {sizes}'


def _choose_style(page, label):
    trigger = page.locator('[title="Стили"] [class*="selectTrigger"]').first
    trigger.click()
    page.get_by_title(label, exact=True).last.click()
    expect(trigger).to_contain_text(label)


@pytest.mark.parametrize('style_case', [True], indirect=True)
@pytest.mark.parametrize('mode',['changed','all'])
@pytest.mark.parametrize('change', ['fill', 'stroke-width', 'gradient', 'border-gradient', 'chart-gradient', 'chart-rounded'])
def test_selective_shape_and_chart_style(style_case, api_client, auth_token, change, mode):
    """C11/C12/C16: независимые настройки фигуры и диаграммы сохраняются по отдельности."""
    page, pid, directory = style_case
    print(f'29008: {change}, документ {pid}', flush=True)
    before = get_presentation_json(api_client, auth_token, pid)
    if change.startswith('chart-'):
        _choose_style(page, 'Диаграмма')
        label = 'Использовать градиент' if change == 'chart-gradient' else 'Использовать закруглённые углы'
        control = page.get_by_text(label, exact=True)
        control.click()
    else:
        section = page.locator('.menu-section-setting-page').locator(
            '[title="Цвет фигуры"]' if change in ['fill','gradient'] else '[title="Цвет границы фигуры"]')
        if change == 'fill':
            field = section.locator('input[type="text"]').last
            field.fill('2468AC')
            field.press('Tab')
        elif change == 'stroke-width':
            field = section.locator('input[type="number"]').first
            field.fill('7')
            field.press('Enter')
        else:
            section.get_by_text('Градиент', exact=True).click()
    expect(_header_save(page)).to_be_enabled()
    _confirm(page, mode, directory)
    _back(page, pid)
    def applied(data):
        if change == 'chart-gradient': return data.get('isChartGradient') is True
        if change == 'chart-rounded': return data.get('isChartRounded') is True
        shape = data['shape']
        if change == 'fill': return shape['shapeBackgroundColor'].lower() == '#2468ac'
        if change == 'stroke-width': return float(shape['shapeStroke']['width']) == 7
        return shape['shapeGradient' if change == 'gradient' else 'shapeBorderGradient']['isGradient'] is True
    saved = _readback(page, api_client, auth_token, pid, applied, change+' сохранён')
    items = {str(i['id']):i for s in saved['slides'] for i in s['items']}
    old = {str(i['id']):i for s in before['slides'] for i in s['items']}
    if change.startswith('chart-'):
        data = json.loads(items['7106']['chartData'])
        prior = json.loads(old['7106']['chartData'])
        assert data['contexts']['style'] == prior['contexts']['style'], 'Индивидуальные параметры диаграммы перезаписаны'
    else:
        for field in ['backgroundColor','stroke','gradient','borderGradient']:
            assert items['7105'].get(field) == old['7105'].get(field), f'Индивидуальное свойство фигуры {field} перезаписано/{mode}'
    # Все тексты должны сохранить индивидуальное оформление.
    for key in ['7101','7102','7103','7104']:
        for field in ['fontFamily','fontSize','fontWeight','fontStyle','color','marginData']:
            assert items[key].get(field) == old[key].get(field), f'Побочное изменение {key}/{field}'
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    reopened=get_presentation_json(api_client,auth_token,pid)
    assert applied(reopened)
    reopened_items={str(i['id']):i for slide in reopened['slides'] for i in slide['items']}
    if change.startswith('chart-'):
        assert json.loads(reopened_items['7106']['chartData'])['contexts']['style']==json.loads(old['7106']['chartData'])['contexts']['style']
    else:
        for field in ['backgroundColor','stroke','gradient','borderGradient']:
            assert reopened_items['7105'].get(field)==old['7105'].get(field), f'Индивидуальное свойство фигуры {field} потеряно после открытия'
    (directory / 'result.json').write_text(json.dumps({'change':change, 'shape':saved['shape'],
        'chartGradient':saved.get('isChartGradient'), 'chartRounded':saved.get('isChartRounded')},ensure_ascii=False,indent=2))


def test_style_settings_new_baseline_after_second_save(style_case, api_client, auth_token):
    """C03/C15: после первого применения исходный снимок меняется, второй цикл независим."""
    page, pid, directory = style_case
    _fill_color(page, '2468AC')
    _confirm(page, 'changed', directory)
    _fill_color(page, '3579BD')
    expect(_header_save(page)).to_be_enabled()
    _fill_color(page, '2468AC')
    expect(_header_save(page)).to_be_disabled()
    _fill_color(page, '468ACE', 'Акцент 2')
    _confirm(page, 'changed', directory)
    _back(page, pid)
    result = _readback(page, api_client, auth_token, pid,
        lambda d:d['colors']['accent1'].lower()=='#2468ac' and d['colors']['accent2'].lower()=='#468ace',
        'два последовательных применения сохранены')
    (directory/'colors.json').write_text(json.dumps(result['colors'],indent=2))


@pytest.mark.parametrize('style_case', ['svg'], indirect=True)
@pytest.mark.parametrize('failure', ['http500', 'abort', 'slow-success'])
def test_style_svg_error_and_busy_controls(style_case, api_client, auth_token, failure):
    """C18/C19: ошибка собственного SVG и ожидание ответа не дают ложного успеха."""
    page, pid, directory = style_case
    print(f'29008: SVG {failure}, документ {pid}', flush=True)
    held = []
    svg_ready = [False]
    pattern = f'**/qa-29008/{pid}.svg'
    page.unroute(pattern)
    if failure == 'http500':
        page.route(pattern, lambda route: route.fulfill(status=500, body='QA SVG error'))
    elif failure == 'abort':
        page.route(pattern, lambda route: route.abort('failed'))
    else:
        page.route(pattern, lambda route: route.fulfill(status=200,content_type='image/svg+xml',body=SVG) if svg_ready[0] else held.append(route))
    _fill_color(page, '2468AC')
    _header_save(page).click()
    dialog = page.get_by_role('dialog', name='Сохранение настроек стиля')
    dialog.get_by_role('button', name='Сохранить', exact=True).click()
    if failure == 'slow-success':
        expect(dialog).to_have_attribute('aria-busy', 'true')
        for name in ['Сохранить','Отменить','Закрыть']:
            expect(dialog.get_by_role('button', name=name, exact=True)).to_be_disabled()
        expect(dialog.locator('input[value="changed"]')).to_be_disabled()
        dialog.press('Enter')
        assert len(held) == 1, 'Повторное подтверждение не должно запускать второй запрос'
        # После задержанного fetch следующие загрузки (превью/сохранение) должны работать.
        svg_ready[0] = True
        held[0].fulfill(status=200, content_type='image/svg+xml', body=SVG)
    else:
        expect(dialog.get_by_role('alert')).to_have_text('Не удалось сохранить настройки. Попробуйте ещё раз.',timeout=15_000)
        page.screenshot(path=str(directory/'error.png'))
        expect(dialog.get_by_role('button',name='Сохранить',exact=True)).to_be_enabled()
        failed_doc=get_presentation_json(api_client,auth_token,pid)
        assert failed_doc['colors']['accent1'].lower() != '#2468ac', 'Ошибка SVG не должна сохранять часть изменений'
        page.unroute(pattern)
        page.route(pattern, lambda route: route.fulfill(status=200,content_type='image/svg+xml',body=SVG))
        dialog.get_by_role('button',name='Сохранить',exact=True).click()
    expect(dialog).to_be_hidden(timeout=30_000)
    expect(_header_save(page)).to_be_disabled()
    _back(page, pid)
    _readback(page,api_client,auth_token,pid,lambda d:d['colors']['accent1'].lower()=='#2468ac',
        'после восстановления SVG-запроса сохранение завершилось')


@pytest.mark.parametrize('style_case', [True], indirect=True)
@pytest.mark.parametrize('mode',['changed','all'])
def test_style_font_family_preserves_independent_size(style_case, api_client, auth_token, mode):
    """C09: смена семейства сохраняет индивидуальные размер, цвет и поля текста."""
    page,pid,directory=style_case
    before=get_presentation_json(api_client,auth_token,pid)
    _choose_style(page,'Основной текст')
    section=page.locator('.menu-section-setting-page [title="Текст"]')
    section.locator('[class*="selectTrigger"]').first.click()
    options=page.locator('[class*="dropdownOptionText"][title]:visible')
    expect(options.first).to_be_visible()
    families=options.evaluate_all('els=>els.map(e=>e.getAttribute("title"))')
    excluded={before['fonts']['main']['fontFamily'].strip('"').casefold(),'arial'}
    target=next((name for name in families if name.strip('"').casefold() not in excluded),None)
    assert target, 'Для проверки нужен доступный шрифт, отличный от исходного стиля и индивидуального Arial'
    options.filter(has_text=re.compile('^'+re.escape(target)+'$')).first.click()
    (directory/'family-choice.json').write_text(json.dumps({'selected':target,'available':families},ensure_ascii=False))
    _confirm(page,mode,directory)
    _back(page, pid)
    saved=_readback(page,api_client,auth_token,pid,lambda d:d['fonts']['main']['fontFamily']==target,'выбранное семейство стиля сохранено')
    old=next(i for s in before['slides'] for i in s['items'] if i['id']==7102)
    actual=next(i for s in saved['slides'] for i in s['items'] if i['id']==7102)
    assert actual['fontFamily']==old['fontFamily'], 'Индивидуальное семейство не заменяется семейством стиля'
    for key in ['fontWeight','fontStyle','fontSize','color','marginData','letterSpacing','lineHeight']:
        assert actual.get(key)==old.get(key),f'Неизменённое свойство {key} перезаписано'


def test_style_confirmation_keyboard_and_layout(style_case):
    """C05/C20: доступное имя, геометрия окна, два варианта и удержание фокуса."""
    page,pid,directory=style_case
    _fill_color(page,'2468AC')
    _header_save(page).click()
    dialog=page.get_by_role('dialog',name='Сохранение настроек стиля')
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role('radio')).to_have_count(2)
    expect(dialog.locator('input[value="changed"]')).to_be_focused()
    box=dialog.bounding_box()
    viewport=page.viewport_size
    assert box and 0 <= box['x'] and 0 <= box['y']
    assert box['x']+box['width'] <= viewport['width']+1
    assert box['y']+box['height'] <= viewport['height']+1
    page.keyboard.press('Shift+Tab')
    expect(dialog.get_by_role('button',name='Закрыть',exact=True)).to_be_focused()
    page.keyboard.press('Shift+Tab')
    expect(dialog.get_by_role('button',name='Отменить',exact=True)).to_be_focused()
    page.keyboard.press('Tab')
    expect(dialog.get_by_role('button',name='Закрыть',exact=True)).to_be_focused()
    page.screenshot(path=str(directory/'modal-layout.png'))
    dialog.press('Escape')
    expect(dialog).to_be_hidden()
    (directory/'geometry.json').write_text(json.dumps({'modal':box,'viewport':viewport},indent=2))


@pytest.mark.parametrize('mode',['changed','all'])
def test_style_save_as_template_confirms_mode(style_case,api_client,auth_token,mode):
    """C17: сохранение одноразового документа как шаблона проходит через тот же выбор."""
    page,pid,directory=style_case
    print(f'29008: сохранить как шаблон {mode}, документ {pid}',flush=True)
    _fill_color(page,'2468AC')
    page.get_by_role('button',name='Сохранить как шаблон',exact=True).click()
    dialog=page.get_by_role('dialog',name='Сохранение настроек стиля')
    expect(dialog).to_be_visible()
    dialog.locator(f'input[value="{mode}"]').check()
    dialog.get_by_role('button',name='Сохранить',exact=True).click()
    expect(dialog).to_be_hidden(timeout=30_000)
    expect(page.get_by_text('Презентация сохранена как шаблон',exact=True)).to_be_visible(timeout=60_000)
    result=_readback(page,api_client,auth_token,pid,
        lambda d:d['colors']['accent1'].lower()=='#2468ac','оформление шаблона сохранено')
    assert result.get('isTemplate') is True, 'Успешное сообщение должно подтверждаться сохранённым шаблоном'
    (directory/'template-result.json').write_text(json.dumps({'presentation_id':pid,'isTemplate':result.get('isTemplate'),
        'accent1':result['colors']['accent1'],'mode':mode},ensure_ascii=False,indent=2))


@pytest.mark.parametrize('style_case',['svg-colored'],indirect=True)
def test_style_svg_recolor_persists_real_asset(style_case,api_client,auth_token,ui_base_url):
    """C13/C16: реальное обновление SVG, сохранение и открытие нового ресурса."""
    page,pid,directory=style_case
    _fill_color(page,'2468AC')
    _confirm(page,'changed',directory)
    _back(page,pid)
    def media_of(d):
        return next(i for slide in d['slides'] for i in slide['items'] if i['id']==7108)['media']
    saved=_readback(page,api_client,auth_token,pid,lambda d:'/qa-29008/' not in media_of(d),
        'новый SVG сохранён в документе')
    media=media_of(saved)
    assert not media.startswith('blob:'),'Сохранённая ссылка не должна зависеть от текущего браузера'
    response = authorized_get(api_client, media, auth_token)
    assert response.status_code==200,'Загруженный SVG должен независимо читаться с сервера'
    assert '2468ac' in response.text.lower(),'Сохранённый SVG должен содержать выбранный цвет'
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    image=page.locator('#editorLayer #item_parent[data-id="7108"] img').first
    expect(image).to_be_visible(timeout=30_000)
    page.wait_for_function("() => {const n=document.querySelector('#editorLayer #item_parent[data-id=\"7108\"] img');return n?.complete && n.naturalWidth>0}",timeout=30_000)
    (directory/'svg-asset.json').write_text(json.dumps({'media':media,'owner':'slider',
        'status':'ACTIVE_TASK_EVIDENCE','purpose':'Серверный SVG текущей проверки 29008 до приёмки и очистки',
        'cleanup':'Презентация удаляется fixture; raw SVG сохраняется как явно учтённый тестовый вход до замены'},ensure_ascii=False,indent=2))


def test_style_multiple_changes_revert_one(style_case,api_client,auth_token):
    """C03: возврат одного параметра не отменяет оставшееся изменение."""
    page,pid,directory=style_case
    before=get_presentation_json(api_client,auth_token,pid)
    original=_palette_input(page).input_value()
    _fill_color(page,'2468AC')
    _fill_color(page,'3579BD','Акцент 2')
    _fill_color(page,original)
    expect(_header_save(page)).to_be_enabled()
    _confirm(page,'changed',directory)
    _back(page,pid)
    saved=_readback(page,api_client,auth_token,pid,lambda d:d['colors']['accent2'].lower()=='#3579bd',
        'сохранено только невозвращённое изменение')
    assert saved['colors']['accent1']==before['colors']['accent1']
    assert saved['colors']['accent2'].lower()=='#3579bd'
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    reopened=get_presentation_json(api_client,auth_token,pid)
    assert reopened['colors']['accent1']==before['colors']['accent1']
    assert reopened['colors']['accent2'].lower()=='#3579bd'


def test_style_table_size_return_to_baseline(style_case,api_client,auth_token):
    """C02/C04: размер таблицы A → B → A не является изменением."""
    page,pid,directory=style_case
    before=get_presentation_json(api_client,auth_token,pid)
    _choose_style(page,'Таблица')
    field=page.locator('.menu-section-setting-page [title="Текст"] input[type="number"]')
    initial=field.input_value()
    changed=str(float(initial)+1)
    expect(_header_save(page)).to_be_disabled()
    field.fill(changed)
    field.press('Enter')
    expect(_header_save(page)).to_be_enabled()
    field.fill(initial)
    field.press('Enter')
    expect(_header_save(page)).to_be_disabled()
    expect(page.get_by_role('dialog',name='Сохранение настроек стиля')).to_be_hidden()
    _back(page,pid)
    observed=get_presentation_json(api_client,auth_token,pid)
    assert float(observed['fonts']['table']['fontSize'])==float(before['fonts']['table']['fontSize'])
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    assert float(get_presentation_json(api_client,auth_token,pid)['fonts']['table']['fontSize'])==float(before['fonts']['table']['fontSize'])


@pytest.mark.parametrize('style_case', [True], indirect=True)
@pytest.mark.parametrize('mode', ['changed', 'all'])
def test_style_inherited_text_and_palette_survive_reopen(style_case, api_client, auth_token, ui_base_url, mode):
    """C08/C13: наследуемый размер меняется, локальный сохраняется, accent-ссылка жива."""
    page, pid, directory = style_case
    # Закрываем UI до чтения/записи фикстуры, чтобы автосохранение не вернуло старые данные.
    page.goto('about:blank')
    prepared = get_presentation_json(api_client, auth_token, pid)
    items = {str(i['id']): i for s in prepared['slides'] for i in s['items']}
    inherited = items['7101']
    inherited.update(fontSize=None, fontFamily=None, color=None, value='QA наследуемый текст')
    # Исходный размер намеренно отличается от целевого: проверяем переход, а не только сохранение.
    prepared['fonts']['title']['fontSize'] = 63
    items['7105']['backgroundColor'] = 'accent1'
    set_presentation_json(api_client, auth_token, pid, prepared)
    confirmed = get_presentation_json(api_client, auth_token, pid)
    before_size = float(confirmed['fonts']['title']['fontSize'])
    assert before_size == 63, 'Не установлено исходное значение для перехода 63 → 96 px'
    before_accent = confirmed['colors']['accent1']
    _open_style_settings(page, ui_base_url, pid)
    _back(page, pid)

    def visible_sizes():
        block = page.locator('#editorLayer [id="item_parent"][data-id="7101"]')
        expect(block).to_be_visible(timeout=30_000)
        return block.evaluate('''el => {
            const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
            const sizes = []; let node;
            while (node = walker.nextNode()) {
                if (node.textContent.trim()) sizes.push(parseFloat(getComputedStyle(node.parentElement).fontSize));
            }
            return sizes;
        }''')

    expect(page.locator('#editorLayer [id="item_parent"][data-id="7101"]')).to_contain_text(
        'QA наследуемый текст', timeout=30_000)
    page.wait_for_function('''expected => {
        const block = document.querySelector('#editorLayer [id="item_parent"][data-id="7101"]');
        if (!block) return false;
        const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT); let node;
        while (node = walker.nextNode()) {
            if (node.textContent.trim() && Math.abs(parseFloat(getComputedStyle(node.parentElement).fontSize)-expected) < .1) return true;
        }
        return false;
    }''', arg=before_size, timeout=30_000)
    initial_sizes = visible_sizes()
    assert any(abs(v-before_size) < .1 for v in initial_sizes), f'Не подтверждено исходное наследование: {initial_sizes}/{before_size}'
    _open_style_settings(page, ui_base_url, pid)
    _choose_style(page, 'Заголовок')
    size = page.locator('.menu-section-setting-page [title="Текст"] input[type="number"]')
    # В поле пункты, в документе/CSS пиксели: 47 pt → round(47 × 2.04) = 96 px.
    size.fill('47')
    size.press('Enter')
    _choose_style(page, 'Цветовая палитра')
    _fill_color(page, '2468AC')
    _confirm(page, mode, directory)
    _back(page, pid)
    saved = _readback(page, api_client, auth_token, pid,
        lambda d: float(d['fonts']['title']['fontSize']) == 96 and d['colors']['accent1'].lower() == '#2468ac',
        'наследуемый размер и палитра сохранены')
    for document in [saved]:
        stored = {str(i['id']): i for s in document['slides'] for i in s['items']}
        assert stored['7101'].get('fontSize') is None, 'Наследование подменено явным размером'
        assert stored['7102']['fontSize'] == 77, 'Изменён индивидуальный размер соседнего текста'
        assert stored['7105']['backgroundColor'] == 'accent1', 'Ссылка на палитру заменена литералом'
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60_000)
    sizes = visible_sizes()
    assert any(abs(v-96) < .1 for v in sizes), f'После открытия наследуемый текст не получил размер 96 px (47 pt): {sizes}'
    reopened = get_presentation_json(api_client, auth_token, pid)
    stored = {str(i['id']): i for s in reopened['slides'] for i in s['items']}
    assert stored['7101'].get('fontSize') is None
    assert stored['7102']['fontSize'] == 77
    assert stored['7105']['backgroundColor'] == 'accent1'
    assert reopened['colors']['accent1'].lower() == '#2468ac'
    (directory/'inheritance.json').write_text(json.dumps({
        'mode':mode, 'before_size':before_size, 'before_visible_sizes':initial_sizes,
        'after_visible_sizes':sizes, 'before_accent':before_accent,
        'after_accent':reopened['colors']['accent1'], 'palette_reference':stored['7105']['backgroundColor'],
    },ensure_ascii=False,indent=2))
