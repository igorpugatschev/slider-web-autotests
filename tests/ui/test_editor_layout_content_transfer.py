"""28912: содержимое слайда сохраняется при выборе совместимого макета."""
from copy import deepcopy
from collections import Counter
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from utils.ui_runtime import redact_diagnostic_text
from utils.test_layer_contracts import ExpectedStageDefect
from playwright.sync_api import expect
from config.settings import DATA_DIR

from tests.ui.editor_content_helpers import (
    create_disposable_presentation, delete_presentation, get_presentation_json,
    set_presentation_json, wait_for_presentation_json, open_editor,
)
from tests.ui.helpers.presentation_fixtures import _format_painter_presentation_json, _text_item, _shape_item
from tests.ui.test_editor_text_blocks import _focus_text_editor_for_typing

LOGGER = logging.getLogger(__name__)
REPORT = Path(os.environ.get('QA_LAYOUT_REPORT', '.reports/layout-content'))
MEDIA_FILE = os.environ.get('QA_LAYOUT_MEDIA_JSON', str(DATA_DIR / 'library_layout_images.json'))

class LayoutTransferDefect(ExpectedStageDefect):
    """Подтверждённая авария setImageRef при смене макета или повторном открытии."""


def library_media():
    assert MEDIA_FILE, 'QA_LAYOUT_MEDIA_JSON: нужен JSON с четырьмя доступными изображениями Библиотеки'
    urls = json.loads(Path(MEDIA_FILE).read_text())
    assert len(urls) == 4 and len(set(urls)) == 4, 'Нужны четыре разных URL'
    return urls
pytestmark = [pytest.mark.ui, pytest.mark.stage_delta]

@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path': executable} if executable else {})}


def leaves(items):
    for item in items:
        if item.get('type') == 'msoGroup':
            yield from leaves(item.get('shape_container', []))
        else:
            yield item


def plain(value):
    if isinstance(value, list):
        return ''.join(plain(x) for x in value)
    if isinstance(value, str):
        try:
            return plain(json.loads(value))
        except (ValueError, TypeError):
            return value
    if isinstance(value, dict):
        return value.get('text', '') + ''.join(plain(x) for x in value.get('content', []))
    return ''


def doc(value):
    return {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': value}]}]}


def card_items(slide_id, count=4, *, target=False, nested=False, long=False):
    items = []
    base = slide_id * 1000
    image_height = 280 if target else 200
    title = _text_item(id=base+1, slideId=slide_id, textType='title', fontFamily='Arial', fontSize=48,
                       top=35, left=100, width=1700, height=100, isTextToLorem='normal',
                       value=doc('Новый макет' if target else 'Четыре направления развития'))
    items.append(title)
    for index in range(count):
        left = 100 + (index % 4)*440
        top = 190 + (index // 4)*410
        marker = index+1
        body = f'Карточка {marker}: исходный текст сохраняется целиком.'
        if long and index == 0:
            body = ' '.join([body]*8)
        heading = _text_item(id=base+10+index*10, slideId=slide_id, textType='title', fontFamily='Arial',
            fontSize=28, left=left, top=top+image_height+15, width=390, height=55, isTextToLorem='normal',
            value=doc(f'Заголовок {marker}' if not target else f'Плейсхолдер заголовка {marker}'))
        text = _text_item(id=base+11+index*10, slideId=slide_id, fontFamily='Arial', fontSize=24,
            left=left, top=top+image_height+80, width=390, height=240, isTextToLorem='normal',
            value=doc(body if not target else f'Плейсхолдер текста {marker}'))
        image = _shape_item(id=base+12+index*10, slideId=slide_id, type='image', value='',
            media=library_media()[index % 4], mimeType='png', isImagePlaceholder=True,
            isTemp=target, isGenerating=False, fitType='cover', top=top, left=left,
            width=390, height=image_height, croppedWidth=390, croppedHeight=image_height, cropLeft=0, cropTop=0)
        group = [image, heading, text]
        if nested:
            for item in group:
                item['left'] -= left
                item['top'] -= top
            items.append({'id':base+100+index,'slideId':slide_id,'type':'msoGroup','left':left,
                'top':top,'width':390,'height':image_height+310,'angle':0,'opacity':1,'zIndex':index+1,
                'shape_container':group,'parentId':None,'groupId':None,'options':[]})
        else:
            items.extend(group)
    return items


def payload_for(*, nested=False, long=False, max_id=3000):
    payload = _format_painter_presentation_json()
    payload['title'] = 'QA 28912 — одноразовая проверка смены макета'
    payload['customFontFamilies'] = []  # Все поля этой фикстуры используют Arial.
    for font in payload['fonts'].values():
        font['fontFamily'] = 'Arial'
    seed = deepcopy(payload['slides'][0])
    slides = []
    for sid in (1, 2):
        slide = deepcopy(seed)
        slide.update(id=sid, order=sid, items=card_items(sid, nested=nested, long=long), generationMode='generative')
        slides.append(slide)
    payload.update(slides=slides, slideMaxId=2, maxId=max_id)
    layouts = [{'id':0,'items':[]}]
    for sid, count, grouped in [(10,4,False),(11,4,True),(12,3,False),(13,5,False)]:
        layout = deepcopy(seed)
        layout.update(id=sid,order=sid,items=card_items(sid,count,target=True,nested=grouped))
        for item in leaves(layout['items']):
            if item['type']=='text':
                item['top'] += 15
        layouts.append(layout)
    payload['templateList'] = json.dumps(layouts, ensure_ascii=False)
    return payload


def content(slide):
    items=list(leaves(slide['items']))
    return {'texts':Counter(plain(i.get('value')).strip() for i in items if i['type']=='text'),
            'images':Counter(i.get('media') for i in items if i['type']=='image')}


AI_IMAGE_MARKERS={'/static/images/default_icon.svg','/static/images/1_bit.png'}


def geometry(slide):
    """Положение и размер объектов слайда: по ним видно, что применился новый макет."""
    return [(i.get('type'),i.get('left'),i.get('top'),i.get('width'),i.get('height'))
            for i in leaves(slide['items'])]


def assert_library_images_preserved(before_slide, after_slide, label):
    """Картинки из Библиотеки должны остаться теми же, а не быть сгенерированы заново."""
    before_media=[i.get('media') for i in leaves(before_slide['items']) if i.get('type')=='image']
    after_items=[i for i in leaves(after_slide['items']) if i.get('type')=='image']
    assert after_items, f'{label}: после смены макета на слайде нет изображений'
    after_media=[i.get('media') for i in after_items]
    assert after_media==before_media, f'{label}: изображения изменились: {before_media} -> {after_media}'
    for item in after_items:
        assert item.get('media'), f'{label}: изображение осталось без картинки'
        assert item.get('media') not in AI_IMAGE_MARKERS, f'{label}: вместо картинки подставилась служебная {item.get("media")}'
        assert item.get('isTemp') is False, f'{label}: слот остался placeholder, картинку сгенерируют заново'


@pytest.fixture
def layout_fixture(api_client, auth_token, request, authed_page):
    opts = getattr(request, 'param', {})
    REPORT.mkdir(parents=True,exist_ok=True)
    events=[]
    authed_page.on('request',lambda r:events.append({'method':r.method,'path':urlsplit(r.url).path}))
    payload = payload_for(**opts)
    pid = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(api_client, auth_token, pid, payload)
        saved=get_presentation_json(api_client, auth_token, pid)
        assert content(saved['slides'][1])==content(payload['slides'][1]), 'Подготовка: server read-back не совпал'
        yield pid, saved
    finally:
        authed_page.close()
        delete_presentation(api_client, auth_token, pid, owner='qa-28912')
        REPORT.joinpath(f'{pid}-lifecycle.json').write_text(json.dumps({'id':pid,'cleanup':'completed','requests':events},ensure_ascii=False,indent=2))


def open_last(page, base, pid, order=2):
    open_editor(page, f'{base}/dashboard/edit_pres?presentation_id={pid}')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    expect(page.get_by_role('button',name='Сменить макет слайда',exact=True)).to_be_visible(timeout=60000)
    preview=page.locator(f'[data-order="{order}"] [class*="slidePreview"]').first
    preview.click()
    expect(page.locator('#editorLayer [data-type="text"]').first).to_be_visible(timeout=30000)
    for text in ['Четыре направления развития',*[f'Заголовок {i}' for i in range(1,5)]]:
        expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
    # Ждём именно изображения слайда, а не любые img в слое редактора.
    images=page.locator('#editorLayer #item_parent[data-type="image"] img')
    expect(images).to_have_count(4,timeout=60000)
    page.wait_for_function("""() => {
        const images = [...document.querySelectorAll('#editorLayer #item_parent[data-type="image"] img')];
        return images.length === 4 && images.every(image => image.complete && image.naturalWidth > 0);
    }""",timeout=60000)
    page.wait_for_timeout(1200)
    REPORT.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(REPORT/f'{pid}-before.png'))


def choose(page, layout):
    page.get_by_role('button',name='Сменить макет слайда',exact=True).click()
    try:
        expect(page.get_by_text('Выберите новый макет шаблона слайда',exact=True)).to_be_visible()
    except AssertionError:
        REPORT.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(REPORT/'chooser-reopen-failure.png'))
        REPORT.joinpath('chooser-reopen-failure.txt').write_text(page.locator('body').inner_text())
        raise
    chooser=page.locator('[class*="side_edit_wrapper"]').filter(has=page.get_by_text('Выберите новый макет шаблона слайда',exact=True))
    chooser.get_by_test_id(f'template-item-{layout}').click()


def wait_transfer(page, api, token, pid, expected, changed_from=None, slide_index=1):
    def transferred(candidate):
        if content(candidate['slides'][slide_index]) != expected:
            return False
        return changed_from is None or item_ids(candidate['slides'][slide_index]) != changed_from
    try:
        return wait_for_presentation_json(page,api,token,pid,transferred,
            description='содержимое перенесено и сохранено в новом макете')
    except AssertionError:
        REPORT.mkdir(parents=True,exist_ok=True)
        current=get_presentation_json(api,token,pid)
        actual=content(current['slides'][slide_index])
        diagnostic={'expected':expected,'actual':actual,
            'ids':item_ids(current['slides'][slide_index]),
            'visible_text':page.locator('#editorLayer').inner_text(),
            'dialogs':page.get_by_role('dialog').all_text_contents(),
            'buttons':page.get_by_role('button').all_text_contents()}
        REPORT.joinpath(f'{pid}-mismatch.json').write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2))
        REPORT.joinpath(f'{pid}-document.json').write_text(json.dumps(current,ensure_ascii=False,indent=2))
        page.screenshot(path=str(REPORT/f'{pid}-mismatch.png'))
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
        page.locator(f'[data-order="{slide_index+1}"] [class*="slidePreview"]').first.click()
        diagnostic['reopened_text']=page.locator('#editorLayer').inner_text()
        page.screenshot(path=str(REPORT/f'{pid}-reopened.png'))
        REPORT.joinpath(f'{pid}-mismatch.json').write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2))
        raise AssertionError(f'Перенос не подтверждён: {json.dumps(diagnostic,ensure_ascii=False)[:3500]}') from None


@pytest.mark.parametrize('layout_fixture',[{}, {'nested':True}, {'long':True}],indirect=True, ids=['four-cards','nested-source','long-text'])
def test_layout_content_survives_change_and_reopen(authed_page,ui_base_url,api_client,auth_token,layout_fixture):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1]); neighbor=deepcopy(before['slides'][0])
    source_ids=item_ids(before['slides'][1])
    REPORT.mkdir(parents=True,exist_ok=True)
    events=[]
    page.on('request',lambda r:events.append({'method':r.method,'path':urlsplit(r.url).path}))
    open_last(page,ui_base_url,pid)
    choose(page,11)
    saved=wait_transfer(page,api_client,auth_token,pid,expected,changed_from=source_ids)
    assert item_ids(saved['slides'][1]) != source_ids, 'Макет применён, но ID объектов не изменились'
    assert_library_images_preserved(before['slides'][1],saved['slides'][1],'второй слайд')
    assert geometry(saved['slides'][1])!=geometry(before['slides'][1]), 'Расположение объектов не изменилось — новый макет не применился'
    LOGGER.info('28912: macro layout11 content=%s; pid=%s',expected,pid)
    assert content(saved['slides'][0])==content(neighbor), 'Изменился соседний слайд'
    for text in expected['texts']:
        expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
    page.screenshot(path=str(REPORT/f'{pid}-transferred.png'))
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    for text in expected['texts']:
        expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
    assert content(get_presentation_json(api_client,auth_token,pid)['slides'][1])==expected
    assert not [e for e in events if any(s in e['path'].lower() for s in ['generate_image','generate_text','gigachat','/ai/generate'])], events
    REPORT.joinpath(f'{pid}-events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2))


@pytest.mark.parametrize('layout_fixture',[{}],indirect=True, ids=['first-slide'])
def test_layout_change_on_first_slide_keeps_text_and_images(authed_page,ui_base_url,api_client,auth_token,layout_fixture):
    """Смена макета на первом слайде: расположение меняется, текст и картинки из Библиотеки остаются."""
    page=authed_page
    pid,before=layout_fixture
    slide_index=0
    expected=content(before['slides'][slide_index])
    neighbor=deepcopy(before['slides'][1])
    source_ids=item_ids(before['slides'][slide_index])
    REPORT.mkdir(parents=True,exist_ok=True)
    events=[]
    page.on('request',lambda r:events.append({'method':r.method,'path':urlsplit(r.url).path}))
    open_last(page,ui_base_url,pid,order=1)
    choose(page,11)
    saved=wait_transfer(page,api_client,auth_token,pid,expected,changed_from=source_ids,slide_index=slide_index)
    assert item_ids(saved['slides'][slide_index])!=source_ids, 'Макет применён, но ID объектов не изменились'
    assert content(saved['slides'][1])==content(neighbor), 'Изменился соседний слайд'
    assert_library_images_preserved(before['slides'][slide_index],saved['slides'][slide_index],'первый слайд')
    assert geometry(saved['slides'][slide_index])!=geometry(before['slides'][slide_index]), 'Расположение объектов не изменилось — новый макет не применился'
    for text in expected['texts']:
        expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
    assert not [e for e in events if any(s in e['path'].lower() for s in ['generate_image','generate_text','gigachat','/ai/generate'])], events
    REPORT.joinpath(f'{pid}-first-slide-events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2))


def test_layout_captures_latest_editor_text(authed_page,ui_base_url,api_client,auth_token,layout_fixture):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1])
    expected['texts']=Counter(plain(i.get('value')).strip() for i in leaves(before['slides'][1]['items']) if i.get('type')=='text' and i.get('textType')!='title')
    old='Карточка 1: исходный текст сохраняется целиком.'
    new='Свежая правка непосредственно перед сменой макета 28912'
    del expected['texts'][old]
    expected['texts'][new]=1
    open_last(page,ui_base_url,pid)
    target=page.locator('#editorLayer #item_parent[data-id="2011"][data-type="text"][data-inboard="1"]').first
    target.dblclick()
    editor=page.locator('#editorLayer [role="textbox"][data-text-id="2011"]').first
    expect(editor).to_be_visible()
    _focus_text_editor_for_typing(page,'2011')
    editable=editor.locator('[contenteditable="true"]').first
    editable.press('ControlOrMeta+A')
    editable.press('Backspace')
    page.keyboard.insert_text(new)
    expect(editor).to_contain_text(new)
    choose(page,10)
    current=wait_for_presentation_json(page,api_client,auth_token,pid,
        lambda p:new in content(p['slides'][1])['texts'],description='Свежая правка перенесена')
    bodies=Counter(plain(i.get('value')).strip() for i in leaves(current['slides'][1]['items']) if i.get('type')=='text' and i.get('textType')!='title')
    assert bodies==expected['texts']
    assert content(current['slides'][1])['images']==expected['images']
    expect(page.locator('#editorLayer')).to_contain_text(new)
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    expect(page.locator('#editorLayer')).to_contain_text(new,timeout=30000)


@pytest.mark.parametrize('layout',[12,13], ids=['fewer-slots','more-slots'])
def test_incompatible_layout_cancel_keeps_source(authed_page,ui_base_url,api_client,auth_token,layout_fixture,layout):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1])
    source_ids=item_ids(before['slides'][1])
    open_last(page,ui_base_url,pid)
    choose(page,layout)
    cancel=page.get_by_role('button',name='Отмена',exact=True)
    expect(cancel).to_be_visible(timeout=15000)
    expect(page.get_by_text('При изменении макета слайда Ai адаптирует',exact=False)).to_be_visible()
    cancel.click()
    expect(cancel).to_be_hidden()
    assert content(get_presentation_json(api_client,auth_token,pid)['slides'][1])==expected
    for text in expected['texts']:
        expect(page.locator('#editorLayer')).to_contain_text(text)
    choose(page,10)
    wait_transfer(page,api_client,auth_token,pid,expected,changed_from=source_ids)


def item_ids(slide):
    return sorted(str(i['id']) for i in leaves(slide['items']))


def test_layout_undo_redo_restores_observed_states(authed_page,ui_base_url,api_client,auth_token,layout_fixture):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1])
    original_ids=item_ids(before['slides'][1])
    open_last(page,ui_base_url,pid)
    choose(page,11)
    saved=wait_for_presentation_json(page,api_client,auth_token,pid,
        lambda p:item_ids(p['slides'][1])!=original_ids,description='Новый макет сохранён для проверки истории')
    actual_after_change=content(saved['slides'][1])
    page.keyboard.press('Escape')
    page.get_by_role('button',name='Undo action',exact=True).click()
    undone=wait_for_presentation_json(page,api_client,auth_token,pid,
        lambda p:content(p['slides'][1])==expected and not any(i['type']=='msoGroup' for i in p['slides'][1]['items']),description='Undo вернул исходный макет')
    assert content(undone['slides'][1])==expected
    page.get_by_role('button',name='Redo action',exact=True).click()
    redone=wait_for_presentation_json(page,api_client,auth_token,pid,
        lambda p:content(p['slides'][1])==actual_after_change and any(i['type']=='msoGroup' for i in p['slides'][1]['items']),description='Redo вернул новый макет')
    assert content(redone['slides'][1])==actual_after_change
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    for text in actual_after_change['texts']:
        if text:
            expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)


def test_failed_recrop_preserves_library_urls_and_recovers(authed_page,ui_base_url,api_client,auth_token,layout_fixture):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1])['images']
    source_ids=item_ids(before['slides'][1])
    open_last(page,ui_base_url,pid)
    failed=[]
    pattern='**'+library_media()[0]
    def abort_image(route):
        failed.append(route.request.url)
        route.abort('failed')
    page.route(pattern,abort_image)
    try:
        choose(page,11)
        current=wait_for_presentation_json(page,api_client,auth_token,pid,
            lambda p:content(p['slides'][1])['images']==expected and item_ids(p['slides'][1])!=source_ids,
            description='После ошибки перекропа исходные URL сохранены',timeout_ms=60000)
        assert failed, 'Отказ не воспроизведён: route не перехватил загрузку'
        assert content(current['slides'][0])==content(before['slides'][0])
    finally:
        page.unroute(pattern,abort_image)
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    assert content(get_presentation_json(api_client,auth_token,pid)['slides'][1])['images']==expected
    page.screenshot(path=str(REPORT/f'{pid}-recrop-recovered.png'))
    REPORT.joinpath(f'{pid}-recrop.json').write_text(json.dumps({'injected_failures':len(failed),'images':expected},ensure_ascii=False,indent=2))


@pytest.mark.parametrize('layout_fixture,reopen_between',[
    pytest.param({'max_id':9999},False,id='initial-continuous',marks=pytest.mark.xfail(
        strict=True, raises=LayoutTransferDefect, reason='QA-28912-REPEATED-LAYOUT-CRASH (maxId=9999, коллизия ID 10012)')),
    pytest.param({'max_id':20000},False,id='separate-continuous'),
    pytest.param({'max_id':9999},True,id='initial-reopen',marks=pytest.mark.xfail(
        strict=True, raises=LayoutTransferDefect, reason='QA-28912-REOPEN-LAYOUT-CRASH (maxId=9999, коллизия ID 10012)')),
    pytest.param({'max_id':20000},True,id='separate-reopen'),
],indirect=['layout_fixture'])
def test_repeated_compatible_layouts_preserve_original_content(authed_page,ui_base_url,api_client,auth_token,layout_fixture,reopen_between,layout_browser_errors):
    page=authed_page
    pid,before=layout_fixture
    expected=content(before['slides'][1])
    open_last(page,ui_base_url,pid)
    transitions = []
    current = before
    source_ids = [item['id'] for slide in before['slides'] for item in leaves(slide['items'])]
    assert len(source_ids) == len(set(source_ids)), 'Подготовка: повторяются ID объектов'
    assert before['maxId'] > max(source_ids), 'Подготовка: счётчик ID пересекается с исходными объектами'
    for layout in [10,11,10]:
        if reopen_between and transitions:
            try:
                page.reload(wait_until='domcontentloaded')
                expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
                page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
            except Exception:
                REPORT.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(REPORT/f'{pid}-reopen-failure.png'))
                REPORT.joinpath(f'{pid}-reopen-failure.txt').write_text(page.locator('body').inner_text())
                if any('Item types mismatch' in error and 'setImageRef' in error
                        for error in layout_browser_errors):
                    raise LayoutTransferDefect('Повторное открытие после смены макета: setImageRef / Item types mismatch') from None
                raise
        previous_ids = item_ids(current['slides'][1])
        try:
            choose(page,layout)
            current = wait_for_presentation_json(page,api_client,auth_token,pid,
                lambda p: item_ids(p['slides'][1]) != previous_ids and content(p['slides'][1]) == expected,
                description=f'Макет {layout} действительно заменён и содержимое сохранено')
            for text in expected['texts']:
                expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
            expect(page.get_by_text('Выберите новый макет шаблона слайда',exact=True)).to_be_hidden()
            expect(page.get_by_role('button',name='Сменить макет слайда',exact=True)).to_be_enabled()
            transitions.append({'layout':layout,'status':'PASS','before_ids':previous_ids,
                                'after_ids':item_ids(current['slides'][1])})
            page.screenshot(path=str(REPORT/f'{pid}-layout-{len(transitions)}-{layout}.png'))
        except Exception:
            current = get_presentation_json(api_client,auth_token,pid)
            transitions.append({'layout':layout,'status':'FAILED','before_ids':previous_ids,
                                'after_ids':item_ids(current['slides'][1]),
                                'visible_text':page.locator('body').inner_text()})
            REPORT.joinpath(f'{pid}-failed-document.json').write_text(json.dumps(current,ensure_ascii=False,indent=2))
            page.screenshot(path=str(REPORT/f'{pid}-repeated-failure.png'))
            if ('Непредвиденная ошибка' in transitions[-1]['visible_text']
                    and any('Item types mismatch' in error and 'setImageRef' in error
                            for error in layout_browser_errors)):
                raise LayoutTransferDefect('Аварийный экран редактора: setImageRef / Item types mismatch') from None
            raise
        finally:
            REPORT.joinpath(f'{pid}-transitions.json').write_text(json.dumps(transitions,ensure_ascii=False,indent=2))
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    for text in expected['texts']:
        expect(page.locator('#editorLayer')).to_contain_text(text,timeout=30000)
    assert content(get_presentation_json(api_client,auth_token,pid)['slides'][1]) == expected


@pytest.fixture(autouse=True)
def layout_browser_errors(authed_page, request):
    errors = []
    authed_page.on('pageerror', lambda error: errors.append(redact_diagnostic_text(str(error))))
    authed_page.on('console', lambda message: errors.append(redact_diagnostic_text(message.text)) if message.type == 'error' else None)
    yield errors
    REPORT.mkdir(parents=True, exist_ok=True)
    (REPORT / (request.node.name + '-errors.json')).write_text(json.dumps(errors, ensure_ascii=False, indent=2))


def test_layout_legacy_main_document_keeps_headings(authed_page, ui_base_url, api_client, auth_token, layout_fixture):
    pid, before = layout_fixture
    expected = content(before['slides'][1])
    source_ids = item_ids(before['slides'][1])
    layouts = json.loads(before['templateList'])
    for slide in layouts:
        for item in leaves(slide['items']):
            if item.get('textType') == 'title':
                item['value']['attrs'] = {'textType': 'main'}
    before['templateList'] = json.dumps(layouts, ensure_ascii=False)
    set_presentation_json(api_client, auth_token, pid, before)
    saved = get_presentation_json(api_client, auth_token, pid)
    assert json.loads(saved['templateList']) == layouts
    open_last(authed_page, ui_base_url, pid)
    choose(authed_page, 11)
    wait_transfer(authed_page, api_client, auth_token, pid, expected, changed_from=source_ids)
    authed_page.reload(wait_until='domcontentloaded')
    expect(authed_page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    authed_page.locator('[data-order="2"] [class*="slidePreview"]').first.click()
    for text in expected['texts']:
        expect(authed_page.locator('#editorLayer')).to_contain_text(text, timeout=30000)


def test_layout_insufficient_tokens_close_reopens_chooser(authed_page, ui_base_url, api_client, auth_token, layout_fixture):
    page = authed_page
    pid, before = layout_fixture
    expected = content(before['slides'][1])
    intercepted = []
    def zero_balance(route):
        response = route.fetch()
        payload = response.json()
        assert payload.get('success') is True and 'amount' in payload['data']
        payload['data']['amount'] = 0
        intercepted.append(True)
        route.fulfill(response=response, json=payload)
    pattern = '**/api/tokens*'
    page.route(pattern, zero_balance)
    try:
        open_last(page, ui_base_url, pid)
        assert intercepted, 'Предусловие: браузер не получил контролируемый нулевой баланс'
        choose(page, 13)
        title = page.get_by_text('Недостаточно токенов ИИ', exact=True)
        expect(title).to_be_visible(timeout=15000)
        page.get_by_role('button', name='Закрыть', exact=True).click()
        expect(title).to_be_hidden()
        assert content(get_presentation_json(api_client, auth_token, pid)['slides'][1]) == expected
        page.get_by_role('button', name='Сменить макет слайда', exact=True).click()
        expect(page.get_by_text('Выберите новый макет шаблона слайда', exact=True)).to_be_visible()
        chooser = page.locator('[class*="side_edit_wrapper"]').filter(has=page.get_by_text('Выберите новый макет шаблона слайда', exact=True))
        expect(chooser.get_by_test_id('template-item-10')).to_be_visible()
        assert content(get_presentation_json(api_client, auth_token, pid)['slides'][1]) == expected
    finally:
        page.unroute(pattern, zero_balance)


def template_image_ids(templates):
    """ID изображений в реальных шаблонах редактора (диапазон 10000+)."""
    ids = set()
    for layout in templates:
        for item in leaves(layout.get('items') or []):
            if item.get('type') == 'image' and item.get('id') is not None:
                ids.add(int(item['id']))
    return sorted(ids)


def first_layout_image_id(templates):
    """ID изображения самого первого макета с картинками — его галерея рендерит первой."""
    for layout in templates:
        ids = [int(item['id']) for item in leaves(layout.get('items') or [])
               if item.get('type') == 'image' and item.get('id') is not None]
        if ids:
            return min(ids)
    raise AssertionError('В реальных шаблонах нет изображений')


@pytest.fixture
def collision_layout_fixture(api_client, auth_token, authed_page, request):
    """Документ с реальными шаблонами редактора.

    Параметр `collide` решает, совпадает ли ID текстового объекта слайда с ID изображения
    одного из реальных макетов. Остальное содержимое документа в обоих случаях одинаково,
    поэтому контроль отделяет коллизию ID от остальных условий.
    """
    opts = getattr(request, 'param', {}) or {}
    collide = bool(opts.get('collide'))
    pid = create_disposable_presentation(api_client, auth_token)
    try:
        document = get_presentation_json(api_client, auth_token, pid)
        raw_templates = document.get('templateList')
        if not raw_templates:
            raw_templates = json.loads(
                (DATA_DIR / 'presentation_requests' / 'create_from_template_1765.json').read_text())['templateList']
        templates = json.loads(raw_templates) if isinstance(raw_templates, str) else raw_templates
        assert templates, 'Нужен реальный список шаблонов редактора'
        collision_id = first_layout_image_id(templates)
        seed = deepcopy(document['slides'][0])
        slides = []
        for sid in (1, 2):
            slide = deepcopy(seed)
            slide.update(id=sid, order=sid, items=card_items(sid), generationMode='generative')
            slides.append(slide)
        title = next(item for item in slides[1]['items'] if item.get('type') == 'text')
        title['id'] = collision_id if collide else 2999
        document.update(slides=slides, slideMaxId=2, maxId=3000, templateList=json.dumps(templates, ensure_ascii=False))
        set_presentation_json(api_client, auth_token, pid, document)
        saved = get_presentation_json(api_client, auth_token, pid)
        assert json.loads(saved['templateList']) == templates, 'Реальный список шаблонов не сохранился'
        assert str(title['id']) in item_ids(saved['slides'][1]), 'Подготовленный объект не сохранён'
        yield pid, saved, collision_id
    finally:
        authed_page.close()
        delete_presentation(api_client, auth_token, pid, owner='qa-28912')


@pytest.mark.xfail(strict=True, raises=LayoutTransferDefect,
                   reason='QA-28912-PREVIEW-ID-COLLISION: превью макета пишет ref в боевой ItemStore')
@pytest.mark.parametrize('collision_layout_fixture', [{'collide': True}], indirect=True)
def test_layout_gallery_open_collides_with_template_image_id(authed_page, ui_base_url, api_client, auth_token,
                                                             collision_layout_fixture, layout_browser_errors):
    """Реальный шаблон и текст с совпадающим ID: редактор/галерея падают с Item types mismatch."""
    page = authed_page
    pid, before, collision_id = collision_layout_fixture
    REPORT.mkdir(parents=True, exist_ok=True)
    try:
        open_last(page, ui_base_url, pid)
        page.get_by_role('button', name='Сменить макет слайда', exact=True).click()
        expect(page.get_by_text('Выберите новый макет шаблона слайда', exact=True)).to_be_visible(timeout=15000)
    except AssertionError:
        page.screenshot(path=str(REPORT / f'{pid}-gallery-collision.png'))
        try:
            REPORT.joinpath(f'{pid}-gallery-collision.txt').write_text(page.locator('body').inner_text())
        except AssertionError:
            pass
        if any('Item types mismatch' in error and 'setImageRef' in error for error in layout_browser_errors):
            raise LayoutTransferDefect(
                f'Редактор/галерея макетов: setImageRef / Item types mismatch для ID {collision_id}') from None
        raise
    pytest.xfail(f'QA-28912-PREVIEW-ID-COLLISION не воспроизводится для ID {collision_id}: обновите ожидание')


@pytest.mark.parametrize('collision_layout_fixture', [{'collide': False}], indirect=True)
def test_layout_gallery_opens_without_id_collision(authed_page, ui_base_url, api_client, auth_token,
                                                    collision_layout_fixture, layout_browser_errors):
    """Контроль: тот же документ с реальными шаблонами, но без коллизии ID открывается без ошибок."""
    page = authed_page
    pid, before, collision_id = collision_layout_fixture
    open_last(page, ui_base_url, pid)
    page.get_by_role('button', name='Сменить макет слайда', exact=True).click()
    expect(page.get_by_text('Выберите новый макет шаблона слайда', exact=True)).to_be_visible(timeout=15000)
    assert not any('Item types mismatch' in error for error in layout_browser_errors), (
        'Контрольный документ без коллизии ID не должен давать Item types mismatch')
