"""28418: независимые геометрические и визуальные контракты логических операций.

Основание: Wiki «Расширенные логические операции над фигурами», ФТ1–ФТ6,
и комментарии задачи о фигурных фотоконтейнерах. Данные каждого теста изолированы.
"""
from __future__ import annotations

import base64
from io import BytesIO
import json
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    get_presentation_json, set_presentation_json, wait_for_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import _shape_item
from tests.ui.test_editor_boolean_operations import (
    _presentation as _base_presentation, _open_editor, _item, _click_shape, _run_boolean_operation,
    _boolean_operation_menu_item, BOOLEAN_UNION_PATH,
)

OPERATIONS = ['Объединение', 'Вычитание', 'Пересечение', 'Разделение', 'Исключение']


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.getenv('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}


def _presentation(*items):
    payload = _base_presentation(*items)
    # ItemStore.addCurveShapeItem использует maxId до инкремента.
    # Следующий свободный ID обязан отличаться от каждого исходного объекта.
    payload['maxId'] = max(x['id'] for x in items) + 1
    return payload


def _photo():
    image = Image.new('RGB', (400, 300), '#CC2233')
    draw = ImageDraw.Draw(image)
    draw.rectangle((200, 0, 399, 149), fill='#2255CC')
    draw.rectangle((0, 150, 199, 299), fill='#22CC55')
    draw.rectangle((200, 150, 399, 299), fill='#FFCC22')
    out = BytesIO()
    image.save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode()


def _pair(kind='shape', rotated=False):
    a = _shape_item(id=4101, left=240, top=260, width=260, height=200,
        zIndex=20, value='', backgroundColor='#CC2233', opacity=1, radius=0,
        isFilled=True, backgroundColorOpacity=1)
    b = _shape_item(id=4102, left=360, top=340, width=260, height=200,
        zIndex=10, value='', backgroundColor='#2255CC', opacity=1, radius=0,
        isFilled=True, backgroundColorOpacity=1)
    if kind == 'fill':
        a.update(backgroundImage=_photo(), isCropped=True, cropLeft=0, cropTop=0,
            croppedWidth=320, croppedHeight=240, cropRotation=37 if rotated else 0,
            angle=45 if rotated else 0, originalImageWidth=400, originalImageHeight=300)
    if kind == 'raster':
        a.update(type='image', media=_photo(), mimeType='png', isTemp=False,
            isImagePlaceholder=False, croppedWidth=260, croppedHeight=200,
            cropLeft=0, cropTop=0, cropRotation=0, originalImageWidth=400,
            originalImageHeight=300)
    return a,b


def _items(payload):
    return payload['slides'][0]['items']


def _record(page, pid, label, payload):
    root = Path(os.environ['QA_TASK_REPORT_DIR'])
    root.mkdir(parents=True, exist_ok=True)
    safe = [{k: x.get(k) for k in ['id','type','left','top','width','height','angle',
        'opacity','backgroundColor','cropLeft','cropTop','croppedWidth','croppedHeight',
        'cropRotation','isImagePlaceholder']} for x in _items(payload)]
    (root / f'{pid}-{label}.json').write_text(json.dumps(safe,ensure_ascii=False,indent=2))
    page.screenshot(path=str(root / f'{pid}-{label}.png'))
    print(json.dumps({'step':label,'presentation_id':pid,'items':safe},ensure_ascii=False))


def _seed(page, base, api, token, pid, kind='shape', rotated=False):
    payload = _presentation(*_pair(kind,rotated))
    set_presentation_json(api,token,pid,payload)
    before = get_presentation_json(api,token,pid)
    assert _items(before) == _items(payload), 'Предусловие: API read-back отличается от фикстуры'
    _open_editor(page,base,pid)
    expect(_item(page,4101)).to_be_visible()
    expect(_item(page,4102)).to_be_visible()
    return before


def _select(page):
    _click_shape(page,4101,x_ratio=.12,y_ratio=.25)
    _click_shape(page,4102,x_ratio=.88,y_ratio=.75,shift=True)


def _saved(page,api,token,pid):
    return wait_for_presentation_json(page,api,token,pid,
        lambda p: all(x['id'] != 4102 for x in _items(p)),
        description='Операция заменяет исходные объекты',timeout_ms=15000)


def _contract_items(payload):
    # Поля UI-options восстанавливаются fetchItems и не являются данными слайда.
    keys=['id','type','shapeType','svgShapeData','left','top','width','height',
          'angle','opacity','backgroundColor','backgroundColorOpacity',
          'backgroundImage','stroke','gradient','borderGradient','cropLeft',
          'cropTop','croppedWidth','croppedHeight','cropRotation']
    return [{k:x.get(k) for k in keys} for x in _items(payload)]


def _current_origin(page,item):
    box=_item(page,item['id']).bounding_box()
    sx,sy=box['width']/item['width'],box['height']/item['height']
    return {'x':box['x']+(240-item['left'])*sx,
            'y':box['y']+(260-item['top'])*sy,'sx':sx,'sy':sy}


def _geometry_membership(page, origin):
    # Только DOM/SVG read-only: мировой oracle проверяется по видимой заливке,
    # без обращения к Store или вызова обработчиков приложения.
    return page.locator('#editorLayer #item_parent[data-type="shape"]').evaluate_all('''(roots, o) => {
      const points=[[280,280],[430,390],[590,500],[750,600]];
      return points.map(([x,y]) => roots.filter(root => [...root.querySelectorAll('svg path')]
        .filter(p => !p.closest('defs') && p.getAttribute('fill') !== 'none')
        .some(p => { const m=p.getScreenCTM(); if(!m) return false;
          const q=new DOMPoint(o.x+(x-240)*o.sx,o.y+(y-260)*o.sy).matrixTransform(m.inverse());
          return p.isPointInFill(q); })).length);
    }''',origin)


@pytest.mark.parametrize('operation',OPERATIONS,ids=['union','subtract','intersect','divide','xor'])
def test_boolean_geometry_and_reopen(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_presentation,operation):
    page,pid=content_authed_page,content_disposable_presentation
    _seed(page,ui_base_url,api_client,content_auth_token,pid)
    _select(page)
    _run_boolean_operation(page,operation)
    saved=_saved(page,api_client,content_auth_token,pid)
    _record(page,pid,'result',saved)
    expected={'Объединение':[1,1,1,0], 'Вычитание':[1,0,0,0],
        'Пересечение':[0,1,0,0], 'Разделение':[1,1,1,0], 'Исключение':[1,0,1,0]}[operation]
    origin=_current_origin(page,_items(saved)[0])
    membership=_geometry_membership(page,origin)
    print('membership',membership,'expected',expected)
    expected_count=3 if operation=='Разделение' else 1
    assert len(_items(saved)) == expected_count, f'{operation}: ожидается {expected_count} объектов, получено {len(_items(saved))}; membership={membership}'
    assert membership == expected, f'{operation}: потеря или неверная заливка областей'
    _open_editor(page,ui_base_url,pid)
    persisted=get_presentation_json(api_client,content_auth_token,pid)
    _record(page,pid,'reopened',persisted)
    assert _contract_items(persisted)==_contract_items(saved)
    assert _geometry_membership(page,_current_origin(page,_items(persisted)[0]))==expected


@pytest.mark.parametrize('operation',OPERATIONS,ids=['union','subtract','intersect','divide','xor'])
def test_raster_shape_operations_available(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_presentation,operation):
    page,pid=content_authed_page,content_disposable_presentation
    _seed(page,ui_base_url,api_client,content_auth_token,pid,'raster')
    assert _item(page,4101).get_attribute('data-type')=='image'
    expect(_item(page,4101).locator('image, img').first).to_be_visible()
    _select(page)
    _record(page,pid,'raster-selected',get_presentation_json(api_client,content_auth_token,pid))
    board=page.locator('#editorLayer [data-cur-board="current"]')
    opener=board.locator(f'#editContent:has(> svg[viewBox="0 0 18 18"] > path[d^="{BOOLEAN_UNION_PATH}"])')
    assert opener.count()==1, f'ФТ6: операция {operation} недоступна для изображения и фигуры'
    _run_boolean_operation(page,operation)
    saved=_saved(page,api_client,content_auth_token,pid)
    _record(page,pid,'raster-result',saved)
    assert len(_items(saved))==(3 if operation=='Разделение' else 1)
    _open_editor(page,ui_base_url,pid)
    assert _contract_items(get_presentation_json(api_client,content_auth_token,pid))==_contract_items(saved)


@pytest.mark.parametrize('operation',['Вычитание','Пересечение','Разделение'],ids=['subtract','intersect','divide'])
def test_image_fill_rotation_and_fragments(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_presentation,operation):
    page,pid=content_authed_page,content_disposable_presentation
    rotated=operation!='Разделение'
    before=_seed(page,ui_base_url,api_client,content_auth_token,pid,'fill',rotated)
    expect(_item(page,4101).locator('image').first).to_be_visible()
    _select(page)
    _run_boolean_operation(page,operation)
    saved=_saved(page,api_client,content_auth_token,pid)
    _record(page,pid,'fill-result',saved)
    assert len(_items(saved))==(3 if operation=='Разделение' else 1)
    for result in _items(saved):
        assert result.get('backgroundImage')==_items(before)[0]['backgroundImage']
        if rotated:
            assert result.get('cropRotation')==pytest.approx(82)
        root=_item(page,result['id'])
        mask=root.evaluate("""root => {
          const images=[...root.querySelectorAll('image,img')];
          const paths=[...root.querySelectorAll('[fill]')].filter(p=>!p.closest('defs'));
          return {images:images.length, clipped:images.some(img=>{
            const clip=img.closest('[clip-path]');
            if(clip && clip.getAttribute('clip-path')?.includes('clipPath_')) return true;
            const pattern=img.closest('pattern');
            return pattern && paths.some(p=>(p.getAttribute('fill')||'').includes('#'+pattern.id) && (p.getAttribute('d') || p.closest('[clip-path]')));
          }), nodes:[...root.querySelectorAll('image,img,pattern,[clip-path]')].map(e=>({tag:e.tagName,id:e.id,clip:e.getAttribute('clip-path')}))};
        }""")
        print('image_mask',result['id'],mask)
        assert mask['images']>=1 and mask['clipped'], 'Изображение не ограничено контуром результата'
    _open_editor(page,ui_base_url,pid)
    assert _contract_items(get_presentation_json(api_client,content_auth_token,pid))==_contract_items(saved)
    _record(page,pid,'fill-reopened',saved)


def test_disjoint_intersection_disabled(content_authed_page,ui_base_url,api_client,
        content_auth_token,content_disposable_presentation):
    page,pid=content_authed_page,content_disposable_presentation
    a,b=_pair(); b['left']=700
    payload=_presentation(a,b)
    set_presentation_json(api_client,content_auth_token,pid,payload)
    assert _items(get_presentation_json(api_client,content_auth_token,pid))==_items(payload)
    _open_editor(page,ui_base_url,pid)
    _select(page)
    expect(_boolean_operation_menu_item(page,'Пересечение')).to_have_attribute('aria-disabled','true')
    _record(page,pid,'disjoint-disabled',payload)
