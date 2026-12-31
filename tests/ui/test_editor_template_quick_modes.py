"""28388: режимы шаблона через быстрое меню, сохранение и повторное открытие."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import create_disposable_presentation, duplicate_disposable_template, delete_presentation, get_presentation_json, set_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_template_ai_instruction import _all_items, _item, _open_and_select
from utils.api_steps import authorized_get, expect_status

# Переиспользование существующего покрытия только для отдельного task-прогона.
# Обычная collection не должна запускать эти же тесты повторно.
if os.getenv('QA_28388_INCLUDE_EXISTING') == '1':
    from tests.ui.test_editor_template_ai_instruction import (
        test_template_object_ai_instruction_persists,
        test_template_object_ai_instruction_newline_and_boundary,
        test_object_ai_instruction_is_hidden_in_regular_presentation,
    )


@pytest.fixture
def content_disposable_template(api_client, content_auth_token):
    """Собственная API-копия: endpoint duplicate не входит в scope меню."""
    assert os.getenv('QA_CONTENT_ALLOW_DISPOSABLE', '').lower() == 'true'
    source = get_presentation_json(api_client, content_auth_token, int(os.environ['QA_CONTENT_TEMPLATE_ID']))
    pres_id = create_disposable_presentation(api_client, content_auth_token)
    report = Path(os.environ['QA_TASK_REPORT_DIR'])
    report.mkdir(parents=True, exist_ok=True)
    receipt = {'presentation_id': pres_id, 'owned': True, 'cleanup': 'PENDING'}
    receipt_path = report / f'{pres_id}-fixture.json'
    receipt_path.write_text(json.dumps(receipt))
    try:
        source['isTemplate'] = True
        set_presentation_json(api_client, content_auth_token, pres_id, source)
        saved = get_presentation_json(api_client, content_auth_token, pres_id)
        assert saved.get('isTemplate') is True
        assert saved.get('slides') == source.get('slides')
        receipt['readback'] = 'PASS'
        receipt_path.write_text(json.dumps(receipt))
        yield pres_id
    finally:
        result = delete_presentation(api_client, content_auth_token, pres_id, owner='28388-api-copy', raise_on_failure=True)
        receipt['cleanup'] = str(result)
        receipt_path.write_text(json.dumps(receipt))



@pytest.mark.parametrize(
    ('kind', 'field', 'value', 'label'),
    [
        pytest.param('text', 'isTextToLorem', 'lorem', r'Текст будет\s+заменён на текст-рыбу', id='text-lorem'),
        pytest.param('text', 'isTextToLorem', 'temp_original', r'Будет использоваться\s+оригинальный текст как шаблон', id='text-template'),
        pytest.param('text', 'isTextToLorem', 'original', r'Будет использоваться\s+оригинальный текст$', id='text-original'),
        pytest.param('image', 'isImagePlaceholder', True, r'Будет использоваться\s+заглушка', id='image-placeholder'),
        pytest.param('image', 'isImagePlaceholder', False, r'Будет использоваться\s+оригинальное изображение', id='image-original'),
    ],
)
def test_template_quick_mode_persists(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    content_disposable_template, kind, field, value, label,
):
    page = content_authed_page
    pres_id = content_disposable_template
    before = get_presentation_json(api_client, content_auth_token, pres_id)
    assert before.get('isTemplate') is True
    selected = next(item for item in _all_items(before) if item.get('type') == kind)
    item_id = int(selected['id'])
    initial_content = json.dumps(selected.get('value') if kind == 'text' else selected.get('media'), sort_keys=True)
    # Изолированная исходная точка: другой UI-переход не является предусловием.
    other_value = (not value) if kind == 'image' else ('temp_original' if value == 'lorem' else 'lorem')
    selected[field] = other_value
    set_presentation_json(api_client, content_auth_token, pres_id, before)
    seeded = get_presentation_json(api_client, content_auth_token, pres_id)
    assert _item(seeded, item_id).get(field) == other_value
    _open_and_select(page, ui_base_url, pres_id, item_id=item_id, item_type=kind, template_mode=True)
    tool = page.get_by_role('menuitem', name=f'Template {kind} mode', exact=True)
    expect(tool).to_be_visible()
    tool.click()
    options = page.get_by_role('menuitemradio')
    expect(options).to_have_count(3 if kind == 'text' else 2)
    target = page.get_by_role('menuitemradio', name=re.compile(label))
    expect(target).to_have_attribute('aria-checked', 'false')
    target.click()
    tool.click()
    expect(target).to_have_attribute('aria-checked', 'true')
    try:
        saved = wait_for_presentation_json(
            page, api_client, content_auth_token, pres_id,
            lambda data: (_item(data, item_id) or {}).get(field) == value,
            description=f'{kind}: {field}={value}', timeout_ms=20_000,
        )
    except AssertionError:
        report = Path(os.environ['QA_TASK_REPORT_DIR'])
        report.mkdir(parents=True, exist_ok=True)
        snapshot = get_presentation_json(api_client, content_auth_token, pres_id)
        (report / f'{pres_id}-mismatch.json').write_text(json.dumps(snapshot, ensure_ascii=False, indent=2))
        page.screenshot(path=str(report / f'{pres_id}-mismatch.png'))
        page.reload(wait_until='commit')
        _open_and_select(page, ui_base_url, pres_id, item_id=item_id, item_type=kind, template_mode=True)
        tool.click()
        print('После открытия:', page.get_by_role('menuitemradio').evaluate_all('(items) => items.map(e => ({label:e.getAttribute("aria-label"), checked:e.getAttribute("aria-checked")}))'))
        page.screenshot(path=str(report / f'{pres_id}-reopened.png'))
        raise
    assert json.dumps(_item(saved, item_id).get('value') if kind == 'text' else _item(saved, item_id).get('media'), sort_keys=True) == initial_content
    page.reload(wait_until='commit')
    _open_and_select(page, ui_base_url, pres_id, item_id=item_id, item_type=kind, template_mode=True)
    tool.click()
    expect(target).to_have_attribute('aria-checked', 'true')
    final = get_presentation_json(api_client, content_auth_token, pres_id)
    assert _item(final, item_id).get(field) == value


@pytest.mark.parametrize('menu', ['floating', 'side'])
@pytest.mark.parametrize('initial', [False, True], ids=['original-to-placeholder', 'placeholder-to-original'])
def test_template_image_mode_panels_history_and_noop(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    content_disposable_template, menu, initial,
):
    page = content_authed_page
    pid = content_disposable_template
    before = get_presentation_json(api_client, content_auth_token, pid)
    selected = next(item for item in _all_items(before) if item.get('type') == 'image')
    item_id = int(selected['id'])
    selected['isImagePlaceholder'] = initial
    media = selected.get('media')
    set_presentation_json(api_client, content_auth_token, pid, before)
    assert _item(get_presentation_json(api_client, content_auth_token, pid), item_id)['isImagePlaceholder'] is initial
    _open_and_select(page, ui_base_url, pid, item_id=item_id, item_type='image', template_mode=True)
    side = page.locator('[title="Шаблон"][class*="side_menu_option"]').filter(has=page.locator('button[aria-pressed]'))
    report = Path(os.environ['QA_TASK_REPORT_DIR'])
    page.screenshot(path=str(report / f'{pid}-selected.png'))
    (report / f'{pid}-controls.json').write_text(json.dumps(page.locator('button,[role="menuitem"],[title]').evaluate_all('(els) => els.map(e => ({tag:e.tagName,role:e.getAttribute("role"),label:e.getAttribute("aria-label"),title:e.getAttribute("title"),text:e.textContent?.slice(0,120)}))'), ensure_ascii=False, indent=2))
    if not side.is_visible():
        control = page.locator('[class*="right_button"]:visible')
        expect(control).to_have_count(1)
        control.click()
    try:
        expect(side).to_be_visible()
    except AssertionError:
        report = Path(os.environ['QA_TASK_REPORT_DIR'])
        page.screenshot(path=str(report / f'{pid}-side-panel.png'))
        (report / f'{pid}-side-panel.txt').write_text(page.locator('body').inner_text())
        raise
    tool = page.get_by_role('menuitem', name='Template image mode', exact=True)
    panel_states = []
    history_steps = []
    def record(step):
        history_steps.append(step)
        (report / f'{pid}-history.json').write_text(json.dumps({'menu': menu, 'initial': initial, 'history_steps': history_steps, 'panel_states': panel_states}, ensure_ascii=False, indent=2))
    def select(value):
        if menu == 'side':
            side.get_by_role('button').nth(0 if value else 1).click()
        else:
            tool.click()
            label = 'Будет использоваться заглушка' if value else 'Будет использоваться оригинальное изображение'
            page.get_by_role('menuitemradio', name=re.compile(label)).click()
    def persisted(value):
        result = wait_for_presentation_json(page, api_client, content_auth_token, pid,
            lambda data: _item(data, item_id).get('isImagePlaceholder') is value,
            description=f'Режим изображения {value} сохранён', timeout_ms=20000)
        assert _item(result, item_id).get('media') == media
    def panels(value):
        # Undo/Redo снимает выделение; повторный UI-клик не перезагружает историю.
        if not tool.is_visible():
            page.locator(f'#editorLayer #item_parent[data-id="{item_id}"][data-type="image"]').click()
        if not side.is_visible():
            page.locator('[class*="right_button"]:visible').click()
        try:
            expect(side.get_by_role('button').nth(0 if value else 1)).to_have_attribute('aria-pressed', 'true')
            expect(side.locator('button[aria-pressed="true"]')).to_have_count(1)
            expect(side).to_contain_text('Будет использоваться заглушка' if value else 'Будет использоваться оригинальное изображение')
            synchronized = True
        except AssertionError:
            synchronized = False
            page.screenshot(path=str(report / f'{pid}-panel-mismatch.png'))
        panel_states.append({'expected': value, 'synchronized': synchronized})
        tool.click()
        label = 'Будет использоваться заглушка' if value else 'Будет использоваться оригинальное изображение'
        expect(page.get_by_role('menuitemradio', name=re.compile(label))).to_have_attribute('aria-checked', 'true')
        tool.click()
    select(not initial)
    persisted(not initial)
    record('change-saved')
    panels(not initial)
    record('change-panels-PASS')
    # Повтор текущего значения не должен создавать ещё один шаг истории.
    select(not initial)
    page.get_by_role('button', name='Undo action', exact=True).click()
    persisted(initial)
    panels(initial)
    record('noop-and-undo-PASS')
    page.get_by_role('button', name='Redo action', exact=True).click()
    persisted(not initial)
    panels(not initial)
    record('redo-PASS')
    page.reload(wait_until='commit')
    _open_and_select(page, ui_base_url, pid, item_id=item_id, item_type='image', template_mode=True)
    panels(not initial)
    persisted(not initial)
    record('reopen-PASS')
    page.screenshot(path=str(report / f'{pid}-reopened-panels.png'))
    assert all(state['synchronized'] for state in panel_states), f'Боковая панель не синхронизирована с быстрым меню: {panel_states}'


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}


# Расширение 28388: каждый случай владеет своей презентацией и не требует
# результатов другого теста; браузеры запускаются отдельными процессами.
def _nested_items(payload):
    def walk(items):
        for item in items:
            yield item
            yield from walk(item.get('shape_container') or [])
    return list(walk([item for slide in payload['slides'] for item in slide['items']]))


def _seed_extended_image(api_client, token, pid, image_format='png', depth=0):
    from copy import deepcopy
    from tests.ui.test_editor_pptx_fidelity import _image_data_uri
    from tests.ui.helpers.presentation_fixtures import _shape_item
    payload = get_presentation_json(api_client, token, pid)
    image = deepcopy(next(x for x in _all_items(payload) if x['type'] == 'image'))
    image.update(id=9101, slideId=payload['slides'][0]['id'], top=180, left=260,
                 width=480, height=240, croppedWidth=480, croppedHeight=240,
                 cropLeft=0, cropTop=0, cropRotation=0, angle=0, groupId=None,
                 isTemp=False, isImagePlaceholder=False, mimeType='jpg' if image_format=='jpeg' else image_format)
    if image_format == 'webp':
        import base64
        from io import BytesIO
        from PIL import Image
        out = BytesIO()
        Image.new('RGB', (400, 200), '#4477CC').save(out, 'WEBP')
        image['media'] = 'data:image/webp;base64,' + base64.b64encode(out.getvalue()).decode()
    else:
        image['media'] = _image_data_uri(image_format)
    root = image
    for level in range(depth):
        gid = 9200 + level
        root['groupId'] = gid
        root['left'], root['top'] = 20, 20
        root = _shape_item(id=gid, type='msoGroup', shapeType='msoGroup',
            slideId=image['slideId'], top=180, left=260, width=520+40*level,
            height=280+40*level, shape_container=[root, _shape_item(id=gid+10, slideId=image['slideId'], groupId=gid, left=20, top=260+40*level, width=40, height=15)], groupId=None)
    payload['slides'] = [payload['slides'][0]]
    payload['slides'][0].update(items=[root], itemCount=1, maxLayer=1)
    payload['maxId'] = 9300
    set_presentation_json(api_client, token, pid, payload)
    saved = get_presentation_json(api_client, token, pid)
    assert next(x for x in _nested_items(saved) if x['id'] == 9101)['media'] == image['media']
    return saved, image


def _extended_select(page, base, pid):
    from tests.ui.editor_content_helpers import open_editor
    open_editor(page, f'{base}/dashboard/edit_web_template?presentation_id={pid}')
    target = page.locator('#editorLayer #item_parent[data-id="9101"][data-type="image"]')
    expect(target).to_be_visible(timeout=15000)
    target.click()
    return target


def _extended_mode(page, placeholder):
    tool = page.get_by_role('menuitem', name='Template image mode', exact=True)
    expect(tool).to_be_visible()
    tool.click()
    page.get_by_role('menuitemradio').nth(0 if placeholder else 1).click()


def _extended_evidence(page, pid, name, payload):
    report = Path(os.environ['QA_TASK_REPORT_DIR'])
    page.screenshot(path=str(report / f'{pid}-{name}.png'))
    # Собственные данные фикстуры, без токенов и URL изображений.
    items = [{k: x.get(k) for k in ['id','type','groupId','isImagePlaceholder','mimeType','cropLeft','cropTop','croppedWidth','croppedHeight','width','height']} for x in _nested_items(payload)]
    (report / f'{pid}-{name}.json').write_text(json.dumps(items,ensure_ascii=False,indent=2))


@pytest.mark.parametrize('image_format,depth', [
    pytest.param('png',0,id='png-root'), pytest.param('jpeg',0,id='jpeg-root'),
    pytest.param('svg',0,id='svg-root'), pytest.param('webp',0,id='webp-root'),
    pytest.param('jpeg',1,id='jpeg-group'), pytest.param('png',2,id='png-nested-group'),
])
def test_template_extended_formats_groups(content_authed_page, ui_base_url, api_client,
        content_auth_token, content_disposable_template, image_format, depth):
    page, pid = content_authed_page, content_disposable_template
    seeded, image = _seed_extended_image(api_client,content_auth_token,pid,image_format,depth)
    if depth:
        # Обычная группа не имеет режима редактирования дочерних объектов:
        # ParentItem.shouldShowLocked + useLayerSelection.handleSelect(parentGroup).
        # Характеризация сохранности обоих режимов внутри группы, без force/Store-инъекций.
        from tests.ui.editor_content_helpers import open_editor
        for value in [True,False]:
            current=get_presentation_json(api_client,content_auth_token,pid)
            next(x for x in _nested_items(current) if x['id']==9101)['isImagePlaceholder']=value
            set_presentation_json(api_client,content_auth_token,pid,current)
            open_editor(page,f'{ui_base_url}/dashboard/edit_web_template?presentation_id={pid}')
            group=page.locator(f'#editorLayer #item_parent[data-id="{9200+depth-1}"]')
            expect(group).to_be_visible(timeout=15000)
            box=group.bounding_box()
            page.mouse.click(box['x']+box['width']*.5,box['y']+box['height']*.5)
            expect(page.get_by_role('menuitem',name='Template image mode',exact=True)).to_have_count(0)
            final=get_presentation_json(api_client,content_auth_token,pid)
            child=next(x for x in _nested_items(final) if x['id']==9101)
            assert child['isImagePlaceholder'] is value
            assert _media_digest(api_client,child['media'])==_media_digest(api_client,image['media'])
            assert [(x['id'],x.get('groupId')) for x in _nested_items(final)]==[(x['id'],x.get('groupId')) for x in _nested_items(seeded)]
            _extended_evidence(page,pid,f'group-{value}',final)
        return
    _extended_select(page,ui_base_url,pid)
    try:
        for value in [True, False]:
            _extended_mode(page,value)
            current = wait_for_presentation_json(page,api_client,content_auth_token,pid,
                lambda p: next(x for x in _nested_items(p) if x['id']==9101).get('isImagePlaceholder') is value,
                description=f'{image_format}, группа {depth}: режим {value}',timeout_ms=20000)
            result = next(x for x in _nested_items(current) if x['id']==9101)
            assert _media_digest(api_client, result.get('media')) == _media_digest(api_client, image.get('media')), 'Изменились байты изображения'
            for key in ['mimeType','groupId','cropLeft','cropTop','croppedWidth','croppedHeight']:
                assert result.get(key)==image.get(key), f'Переключение режима изменило {key}'
            assert [(x['id'],x.get('groupId')) for x in _nested_items(current)] == [(x['id'],x.get('groupId')) for x in _nested_items(seeded)]
        _extended_select(page,ui_base_url,pid)
        tool = page.get_by_role('menuitem',name='Template image mode',exact=True)
        tool.click()
        expect(page.get_by_role('menuitemradio').nth(1)).to_have_attribute('aria-checked','true')
        tool.click()
    finally:
        _extended_evidence(page,pid,'formats-groups',get_presentation_json(api_client,content_auth_token,pid))


@pytest.mark.parametrize('initial', [False,True],ids=['original-crop-mode','placeholder-crop-mode'])
def test_template_extended_actual_crop(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_template,initial):
    page,pid=content_authed_page,content_disposable_template
    seeded,image=_seed_extended_image(api_client,content_auth_token,pid)
    if initial:
        image_in=next(x for x in _nested_items(seeded) if x['id']==9101)
        image_in['isImagePlaceholder']=True
        set_presentation_json(api_client,content_auth_token,pid,seeded)
    target=_extended_select(page,ui_base_url,pid)
    try:
        crop=page.locator('div[class*="media_crop_button-"]').filter(has_text='Обрезать')
        expect(crop).to_be_visible()
        crop.click()
        box=target.bounding_box()
        assert box
        # Внутренняя часть маски перемещает изображение, клик снаружи применяет.
        page.mouse.move(box['x']+box['width']*.5,box['y']+box['height']*.5)
        page.mouse.down()
        page.mouse.move(box['x']+box['width']*.5+35,box['y']+box['height']*.5+18,steps=8)
        page.mouse.up()
        page.mouse.click(box['x']+box['width']+45,box['y']+box['height']+45)
        cropped=wait_for_presentation_json(page,api_client,content_auth_token,pid,
            lambda p: any(abs(next(x for x in _nested_items(p) if x['id']==9101).get(k,0)-image.get(k,0))>1 for k in ['cropLeft','cropTop']),
            description='Реальная UI-обрезка сохранена',timeout_ms=20000)
        geometry={k:next(x for x in _nested_items(cropped) if x['id']==9101).get(k) for k in ['cropLeft','cropTop','croppedWidth','croppedHeight','width','height']}
        target.click()
        _extended_mode(page,not initial)
        changed=wait_for_presentation_json(page,api_client,content_auth_token,pid,
            lambda p: next(x for x in _nested_items(p) if x['id']==9101).get('isImagePlaceholder') is not initial,
            description='Режим после обрезки сохранён',timeout_ms=20000)
        _extended_select(page,ui_base_url,pid)
        final=get_presentation_json(api_client,content_auth_token,pid)
        result=next(x for x in _nested_items(final) if x['id']==9101)
        assert all(result.get(k)==v for k,v in geometry.items()), 'Смена режима потеряла обрезку'
        assert _media_digest(api_client,result['media'])==_media_digest(api_client,image['media'])
    finally:
        _extended_evidence(page,pid,'crop',get_presentation_json(api_client,content_auth_token,pid))


@pytest.mark.parametrize('kind', ['image','svg','text'])
def test_template_extended_figma_controls(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_template,kind):
    """Сравнение с измеримыми свойствами Figma; runtime не утверждается baseline."""
    page,pid=content_authed_page,content_disposable_template
    page.set_viewport_size({'width':1728,'height':900})
    if kind=='text':
        payload=get_presentation_json(api_client,content_auth_token,pid)
        selected=next(x for x in _all_items(payload) if x['type']=='text')
        item_id=int(selected['id'])
        _open_and_select(page,ui_base_url,pid,item_id=item_id,item_type='text',template_mode=True)
    else:
        _seed_extended_image(api_client,content_auth_token,pid,'svg' if kind=='svg' else 'png')
        _extended_select(page,ui_base_url,pid)
    tool=page.get_by_role('menuitem',name=f'Template {"text" if kind=="text" else "image"} mode',exact=True)
    report=Path(os.environ['QA_TASK_REPORT_DIR'])
    differences=[]; states=[]
    def measure(locator,name,expected):
        actual=locator.evaluate('''e=>{let s=getComputedStyle(e),r=e.getBoundingClientRect();return {height:r.height,width:r.width,fontSize:s.fontSize,fontFamily:s.fontFamily,fontWeight:s.fontWeight,borderRadius:s.borderRadius,backgroundColor:s.backgroundColor,color:s.color,padding:s.padding,visible:r.width>0&&r.height>0,icons:e.querySelectorAll('svg').length}}''')
        states.append({'name':name,'actual':actual,'expected':expected})
        for prop,value in expected.items():
            ok=abs(actual[prop]-value)<=1 if isinstance(value,(int,float)) else value.lower() in str(actual[prop]).lower()
            if not ok: differences.append(f'{name}: {prop}={actual[prop]}, Figma={value}')
    expect(tool).to_be_visible()
    page.evaluate('document.fonts.ready')
    # Макеты 14795:158355,14795:158391,14806:333603: кнопка 32px, текст Manrope 12/600.
    measure(tool,'Кнопка Шаблон',{'height':32,'icons':1})
    label=tool.get_by_text('Шаблон',exact=True)
    measure(label,'Подпись кнопки',{'fontSize':'12px','fontFamily':'Manrope','fontWeight':'600'})
    page.screenshot(path=str(report/f'{pid}-figma-{kind}-normal.png'))
    tool.click()
    options=page.get_by_role('menuitemradio')
    expect(options).to_have_count(3 if kind=='text' else 2)
    measure(options.first.locator('..'),'Контейнер меню',{'width':290 if kind=='text' else 271,'borderRadius':'26px','backgroundColor':'rgb(242, 243, 245)'})
    measure(tool,'Активная кнопка',{})
    for index in range(options.count()):
        # Источник dropdown 14799:333255 и текстовый 14806:333603.
        active_option=options.nth(index).get_attribute('aria-checked')=='true'
        measure(options.nth(index),f'Пункт {index+1}',{'height':48,'borderRadius':'24px','backgroundColor':'rgb(26, 26, 27)' if active_option else 'rgba(0, 0, 0, 0)','color':'rgb(242, 243, 245)' if active_option else 'rgb(26, 26, 27)','icons':1})
        measure(options.nth(index).locator('span').last,f'Текст пункта {index+1}',{'fontSize':'14px','fontFamily':'Manrope'})
    page.screenshot(path=str(report/f'{pid}-figma-{kind}-dropdown.png'))
    tool.click()
    side=page.locator('[title="Шаблон"][class*="side_menu_option"]').filter(has=page.locator('button[aria-pressed]'))
    if not side.is_visible(): page.locator('[class*="right_button"]:visible').click()
    expect(side).to_be_visible()
    page.screenshot(path=str(report/f'{pid}-figma-{kind}-sidebar.png'))
    measure(side.get_by_text('Шаблон',exact=True),'Заголовок секции',{'fontSize':'12px','fontFamily':'Manrope','fontWeight':'600'})
    tabs=side.locator('button[aria-pressed]').first.locator('..')
    measure(tabs,'Панель выбора режима',{'height':48,'borderRadius':'50px'})
    active=side.locator('button[aria-pressed="true"]')
    measure(active,'Выбранная кнопка панели',{'borderRadius':'24px','backgroundColor':'rgb(26, 26, 27)'})
    # Источники боковых панелей14982:371806/372249: Шаблон и комментарий над остальными секциями.
    positions=page.locator('[class*="side_menu_option"][title]:visible').evaluate_all('(es)=>es.map(e=>({title:e.title,y:e.getBoundingClientRect().y}))')
    states.append({'name':'Порядок секций','actual':positions})
    (report/f'{pid}-figma-{kind}.json').write_text(json.dumps({'source_nodes':['14795:158355','14795:158391','14806:333603','14799:333255','14982:371806','14982:372249'],'states':states,'differences':differences},ensure_ascii=False,indent=2))
    assert not differences, '\n'.join(differences)


@pytest.fixture
def generation_disposable_template(api_client, content_auth_token, content_authed_page):
    """Штатная копия личного шаблона: JSON и файлы предпросмотра."""
    from tests.ui.test_editor_generation_custom_font import _my_templates
    assert os.getenv('QA_CONTENT_ALLOW_DISPOSABLE', '').lower() == 'true'
    source_id = int(os.environ['QA_CONTENT_TEMPLATE_ID'])
    pid = duplicate_disposable_template(api_client, content_auth_token, source_id)
    report = Path(os.environ['QA_TASK_REPORT_DIR'])
    report.mkdir(parents=True, exist_ok=True)
    receipt = {'source': source_id, 'owned_duplicate': pid, 'cleanup': 'PENDING'}
    receipt_path = report / f'{pid}-generation-fixture.json'
    try:
        template = next(t for t in _my_templates(api_client, content_auth_token) if int(t['web_id']) == pid)
        response = authorized_get(api_client, "/api/v3/animated-powerpoint-template", content_auth_token, params={"template_id": template["id"], "title": "my"})
        expect_status(response, (200,))
        data = response.json()['data']
        covers = data.get('slide_covers')
        receipt.update(template_id=template['id'], slide_covers=covers)
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        assert isinstance(covers, list) and covers, 'Копия шаблона не готова: отсутствуют файлы предпросмотра'
        receipt['cover_statuses'] = []
        for cover in covers:
            path = cover.get('hd_url') or cover.get('small_url')
            assert path, 'Запись предпросмотра не содержит URL'
            preview = api_client.get(path)
            receipt['cover_statuses'].append(preview.status_code)
            assert preview.status_code == 200, 'Файл предпросмотра недоступен'
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        assert get_presentation_json(api_client, content_auth_token, pid)['slides'], 'Нет слайдов шаблона'
        yield pid, template
    finally:
        content_authed_page.goto('about:blank', wait_until='commit')
        result = delete_presentation(api_client, content_auth_token, pid,
            owner='28388-owned-template-duplicate', raise_on_failure=True)
        receipt['cleanup'] = str(result)
        receipt['absent_from_catalog'] = all(int(t['web_id']) != pid for t in _my_templates(api_client, content_auth_token))
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        assert receipt['absent_from_catalog'], 'Собственная копия осталась в каталоге после удаления'


def test_template_extended_real_generation(content_authed_page,ui_base_url,api_client,
        content_auth_token,generation_disposable_template):
    """Реальный ИИ-процесс на полноценном личном шаблоне; без подмены ответов."""
    from copy import deepcopy
    from urllib.parse import parse_qs,urlparse
    from tests.ui.test_editor_dashboard_ai_layer import _generated_template_text_is_complete
    page = content_authed_page
    pid, template = generation_disposable_template
    report = Path(os.environ['QA_TASK_REPORT_DIR'])
    generated_id = None
    receipt = {'source': pid, 'template_id': template['id'], 'steps': [], 'ai_transport': []}
    page.on('response', lambda r: receipt['ai_transport'].append({'path':urlparse(r.url).path,'status':r.status}) if r.request.method=='POST' and any(x in urlparse(r.url).path.lower() for x in ['gpt','generate','llm','completion']) else None)
    def record(step):
        receipt['steps'].append(step)
        (report/f'{pid}-generation.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    page.on('pageerror',lambda error: (receipt.setdefault('page_errors',[]).append(error.stack),record('JavaScript exception')))
    try:
        payload = get_presentation_json(api_client,content_auth_token,pid)
        base_image = deepcopy(next(x for x in _all_items(payload) if x['type']=='image'))
        first_pair = []
        # В каждом доступном макете есть оригинал и заглушка: выбор ИИ не влияет на предусловия.
        for slide_index, slide in enumerate(payload['slides']):
            texts = [x for x in slide['items'] if x['type']=='text']
            assert texts, 'В каждом макете нужны текстовые слоты'
            pair = []
            for index, value in enumerate([True, False]):
                image = deepcopy(base_image)
                image.update(id=pid*100+slide_index*10+index+1,slideId=slide['id'],left=100+index*650,top=450,
                    width=420,height=210,croppedWidth=420,croppedHeight=210,cropLeft=0,cropTop=0,
                    groupId=None,isImagePlaceholder=(value if slide_index else False),isTemp=False)
                pair.append(image)
            slide['items'] = texts + pair
            if slide_index == 0:
                first_pair = pair
        payload['maxId'] = pid*100+len(payload['slides'])*10+5
        payload['isTemplate'] = True
        payload['title'] = f'QA 28388 generation {pid}'
        set_presentation_json(api_client,content_auth_token,pid,payload)
        for image,value in zip(first_pair,[True,False]):
            _open_and_select(page,ui_base_url,pid,item_id=image['id'],item_type='image',template_mode=True)
            _extended_mode(page,value)
            wait_for_presentation_json(page,api_client,content_auth_token,pid,
                lambda p,i=image['id'],v=value: _item(p,i).get('isImagePlaceholder') is v,
                description='Настройка изображения шаблона сохранена',timeout_ms=20000)
        registered = get_presentation_json(api_client,content_auth_token,pid)
        (report/f'{pid}-prepared-template.json').write_text(json.dumps(registered,ensure_ascii=False))
        assert base_image.get('media'), 'У исходного изображения отсутствует media'
        original_items = [x for x in _nested_items(registered) if x.get('type')=='image' and x.get('isImagePlaceholder') is False]
        assert original_items and all(x.get('media') for x in original_items), 'До ИИ у оригинального изображения отсутствует media'
        layouts = registered.get('templateList')
        if isinstance(layouts, str):
            layouts = json.loads(layouts)
        assert isinstance(layouts, list) and layouts, 'Нет сохранённых макетов для генерации'
        for layout in layouts:
            images = [x for x in layout.get('items', []) if x.get('type') == 'image']
            if not layout.get('items'):
                continue  # Служебный пустой макет не участвует в подборе содержимого.
            assert any(x.get('isImagePlaceholder') is False and x.get('media') for x in images), 'Макет не содержит оригинальное изображение'
            assert any(x.get('isImagePlaceholder') and x.get('isTemp') and not x.get('media') for x in images), 'Макет не содержит готовую заглушку'
        record('Оба режима настроены через UI и сохранены')
        page.goto(f'{ui_base_url}/dashboard/presentations',wait_until='domcontentloaded')
        page.wait_for_load_state('networkidle',timeout=30000)
        page.get_by_role('button',name='Создать с ИИ Создать презентацию с помощью ИИ',exact=True).click(timeout=30000)
        iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
        expect(iframe).to_be_attached(timeout=20000)
        frame = iframe.content_frame
        frame.locator('textarea#editContent').fill('Создай два слайда о солнечной энергии: преимущества и применение. Каждый слайд — заголовок и два коротких предложения.')
        frame.locator('#guide-create-presentation-picture').get_by_text('Нет',exact=True).click()
        frame.locator('#guide-create-presentation-btn').click()
        choose = frame.get_by_role('button',name='Выбрать шаблон')
        expect(choose).to_be_visible(timeout=180000)
        record('ИИ построил структуру')
        choose.click()
        own = page.get_by_text(re.compile(r'^(Мои|Ваши|Личные) шаблоны$'))
        control = own.locator('xpath=ancestor-or-self::*[self::button or @role="tab" or @role="radio"][1]')
        if control.get_attribute('data-state')!='on' and control.get_attribute('aria-checked')!='true':
            control.click()
        # Карточки здесь DIV, ссылка создания существует только у выбранного шаблона.
        card = page.locator('div[class*="TemplateStep_templateCard"]').filter(
            has=page.locator(f'img[src*="{template["id"]}"]'))
        expect(card).to_have_count(1,timeout=30000)
        card.click()
        selected = page.locator(f'a[href*="presentation_id={pid}"]').filter(has_text='Создать презентацию')
        expect(selected).to_be_visible(timeout=30000)
        page.screenshot(path=str(report/f'{pid}-generation-picker.png'))
        record('Выбрана собственная копия с подтверждёнными обложками')
        selected.click()
        page.wait_for_url(lambda u: urlparse(str(u)).path=='/dashboard/edit_pres' and parse_qs(urlparse(str(u)).query).get('presentation_id',[str(pid)])[0]!=str(pid),timeout=180000)
        generated_id = int(parse_qs(urlparse(page.url).query)['presentation_id'][0])
        receipt['generated'] = generated_id
        assert generated_id != pid
        record('Начата реальная генерация на собственном шаблоне')
        generated = wait_for_presentation_json(page,api_client,content_auth_token,generated_id,
            _generated_template_text_is_complete,description='Реальные тексты ИИ заполнены',timeout_ms=180000)
        def check_images(data):
            images = [x for x in _nested_items(data) if x['type']=='image']
            kept = [x for x in images if x.get('media')==base_image.get('media') and not x.get('isTemp')]
            placeholders = [x for x in images if x.get('isImagePlaceholder') and x.get('isTemp') and not x.get('media')]
            assert kept, 'Оригинальное изображение потеряно при генерации'
            assert placeholders, 'Режим заглушки не применился при генерации без изображений'
            return {'original_count':len(kept),'placeholder_count':len(placeholders)}
        (report/f'{generated_id}-generated.json').write_text(json.dumps(generated,ensure_ascii=False))
        receipt.update(check_images(generated))
        assert get_presentation_json(api_client,content_auth_token,pid)['slides']==registered['slides'], 'Генерация изменила исходный шаблон'
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=30000)
        saved = get_presentation_json(api_client,content_auth_token,generated_id)
        assert len(saved['slides'])==len(generated['slides'])
        assert _generated_template_text_is_complete(saved)
        check_images(saved)
        expect(page.locator('#editorLayer #item_parent[data-type="image"]')).not_to_have_count(0)
        record('Генерация, оба режима, сохранение и повторное открытие PASS')
    finally:
        page.screenshot(path=str(report/f'{pid}-generation-final.png'))
        receipt['url_path'] = urlparse(page.url).path
        page.goto('about:blank',wait_until='commit')
        if generated_id is not None:
            result = delete_presentation(api_client,content_auth_token,generated_id,owner='28388-ui-generated',raise_on_failure=True)
            receipt['cleanup'] = {'id':generated_id,'result':str(result)}
        record('Очистка собственного результата завершена')


def _media_digest(api_client, media):
    """Нормализация data URI → cloud URL не меняет содержимое изображения."""
    import base64
    import hashlib
    assert media
    if media.startswith('data:'):
        content=base64.b64decode(media.split(',',1)[1])
    else:
        response=api_client.get(media)
        assert response.status_code==200
        content=response.content
    return hashlib.sha256(content).hexdigest()
