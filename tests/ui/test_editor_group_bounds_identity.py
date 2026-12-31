"""Независимые границы группы и сохранённые child-идентификаторы.

Новый файл, а не переписывание test_grouping_merges_selected_texts: тот проверяет
только факт появления msoGroup в DOM. Здесь проверяется persisted-схема exact fd18
(FlatGroupStore.createGroup: children получают groupId, группа — type msoGroup),
bounds по фактической высоте текста, Undo/Redo до reload и DOM readback после.
"""
import pytest
from playwright.sync_api import expect

from tests.ui.helpers.coverage_history import (
    read_state, settled_state, assert_history_roundtrip, item_projection,
)
from tests.ui.helpers.selection_geometry import _union_bounds
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.editor_content_helpers import get_presentation_json
from tests.ui.test_editor_text_blocks import (
    _create_text_block, _type_and_save_text, _text_editor, _text_object,
    _click_near_text_block_outside_selection, _wait_for_snapshot_item_state,
    _selected_text_move_border,
)


_FIELDS = ('id', 'type', 'slideId', 'left', 'top', 'width', 'height',
           'angle', 'groupId', 'parentId', 'shapes', 'value')


def group_projection(payload):
    """Проекция без рекурсии по groupItems: membership хранится в groupId."""
    return item_projection(payload, _FIELDS)


def _item(state, item_id):
    return next((item for slide in state for item in slide['items']
                 if str(item.get('id')) == str(item_id)), None)


def _select_ids(page, ids):
    locator = '#editorLayer #item_parent[data-id="{0}"][data-inboard="1"]'
    page.locator(locator.format(ids[0])).click()
    page.wait_for_timeout(1000)
    for item_id in ids[1:]:
        page.locator(locator.format(item_id)).click(modifiers=['Shift'])
        page.wait_for_timeout(600)
    page.wait_for_timeout(1500)


def _group_item(state):
    groups = [item for slide in state for item in slide['items'] if item.get('type') == 'msoGroup']
    assert len(groups) == 1, f'Ожидалась ровно одна группа, получено {len(groups)}'
    return groups[0]


def _bbox(page, item_id):
    box = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]').bounding_box()
    assert box, f'Нет DOM-геометрии для {item_id}'
    return box


def _move_item_ui(page, client, token, pid, item_id, dx, dy):
    """Публичный drag мышью с подтверждением, что переместился объект, а не текст."""
    box_before = _bbox(page, item_id)
    # Persisted-геометрия полностью догоняет UI асинхронно: ждём её до снимка before drag.
    settled_state(page, client, token, pid,
                  lambda p: _item(group_projection(p), item_id) is not None,
                  group_projection, f'Сохранённая геометрия {item_id} появилась')
    state_before = read_state(client, token, pid, group_projection)
    item_before = _item(state_before, item_id)
    assert item_before, f'Нет сохранённой геометрии перед перемещением {item_id}'
    # Drag из центра текста только выделяет текст. Публичный object-move — верхняя
    # кромка рамки выделения (существующий паттерн test_editor_text_blocks.py:4995).
    _text_object(page, item_id).click(position={'x': 2, 'y': 2})
    # Публичная панель слоёв: выбрать именно свой text_id, а не первый «Текст».
    layer_menu = page.get_by_role('menuitem', name='Layer menu', exact=True)
    expect(layer_menu).to_be_visible(timeout=10_000)
    layer_menu.click()
    page.get_by_role('option', name='Показать слои', exact=True).click()
    layers = page.locator('[class*="layersMenuWorkingArea"]:visible')
    expect(layers).to_be_visible(timeout=10_000)
    # exact fd18: LayerRow title = getLayerDisplayName(item) = customLayerName или
    # "label layerNumber" (utils/layers/layerNames.ts:73) — НЕ numeric item.id.
    raw = get_presentation_json(client, token, pid)
    raw_item = next((item for slide in raw['slides'] for item in slide.get('items', [])
                     if str(item.get('id')) == str(item_id)), None)
    assert raw_item and raw_item.get('layerNumber'), (
        f'Нет сохранённого layerNumber для {item_id} — нельзя обосновать title слоя'
    )
    layer_title = f'Текст {raw_item["layerNumber"]}'
    own_row = layers.locator(f'span[title="{layer_title}"]')
    expect(own_row).to_have_count(1, timeout=10_000)
    own_row.locator('..').click()
    _wait_for_snapshot_item_state(page, item_id, selected=True, editing=False)
    border = _selected_text_move_border(page)
    frame = border.bounding_box()
    assert frame, f'Нет рамки перемещения для {item_id}'
    x, y = frame['x'] + frame['width'] / 2, frame['y'] + 1
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=12)
    page.mouse.up()
    settled_state(page, client, token, pid,
                  lambda p: (lambda current: current is not None
                             and (current['left'], current['top']) != (item_before['left'], item_before['top']))(
                      _item(group_projection(p), item_id)),
                  group_projection, f'Объект {item_id} переместился в сохранённой геометрии')
    for _ in range(40):
        box_after = _bbox(page, item_id)
        if abs(box_after['x'] - box_before['x']) > 5 or abs(box_after['y'] - box_before['y']) > 5:
            return
        page.wait_for_timeout(250)
    pytest.fail(f'DOM-геометрия {item_id} не изменилась после drag — объект не перемещён')


def _type_multiline(page, item_id, lines):
    """Реальные Enter+typing: получить несколько строк и разную высоту DOM."""
    editable = _text_editor(page, item_id).locator('[contenteditable="true"]').first
    expect(editable).to_be_visible(timeout=10_000)
    editable.click()
    for index, line in enumerate(lines):
        if index:
            page.keyboard.press('Enter')
        page.keyboard.insert_text(line)
    _click_near_text_block_outside_selection(page, item_id)


@pytest.fixture
def group_document(content_authed_page, ui_base_url, api_client, content_auth_token):
    doc = create_ui_document(content_authed_page, ui_base_url, api_client, content_auth_token)
    ids = []
    try:
        for lines, dy in ((('A',), -130), (('Б', 'Б', 'Б'), 130)):
            item_id = _create_text_block(doc.page, 'Основной текст', 'main')
            _type_multiline(doc.page, item_id, lines)
            # Разносим сразу после создания, пока объект сверху и клик не перехвачен.
            _move_item_ui(doc.page, doc.client, doc.token, doc.id, item_id, 0, dy)
            ids.append(item_id)
        settled_state(doc.page, doc.client, doc.token, doc.id,
                      lambda p: all(any(text in str(item.get('value'))
                                        for slide in p['slides'] for item in slide.get('items', []))
                                    for text in ('A', 'Б')),
                      group_projection, 'Оба UI-текста сохранены')
        boxes = [_bbox(doc.page, item_id) for item_id in ids]
        heights = [box['height'] for box in boxes]
        assert heights[0] < heights[1], f'Тексты должны иметь разную фактическую высоту: {heights}'
        for first, second in zip(boxes, boxes[1:]):
            overlap = (min(first['x'] + first['width'], second['x'] + second['width'])
                       > max(first['x'], second['x'])
                       and min(first['y'] + first['height'], second['y'] + second['height'])
                       > max(first['y'], second['y']))
            assert not overlap, f'UI-объекты перекрываются перед выбором: {boxes}'
        doc.child_ids = ids
        yield doc
    finally:
        dispose_ui_document(doc)


def test_group_bounds_cover_visible_children_and_persist_identities(group_document):
    """Группировка двух UI-текстов: union bounds, child-идентификаторы, история, reload."""
    doc = group_document
    ids = [str(item_id) for item_id in doc.child_ids]
    before = read_state(doc.client, doc.token, doc.id, group_projection)
    control_before = _item(before, doc.text_id)
    dom_children_before = {item_id: _bbox(doc.page, item_id) for item_id in ids}

    _select_ids(doc.page, ids)
    doc.page.get_by_role('menuitem', name='Группировка', exact=True).click()
    after = settled_state(doc.page, doc.client, doc.token, doc.id,
                          lambda p: any(item.get('type') == 'msoGroup'
                                        for slide in p['slides'] for item in slide.get('items', [])),
                          group_projection, 'Группа создана и сохранена')
    group = _group_item(after)
    children = [_item(after, item_id) for item_id in ids]
    assert all(child is not None for child in children), 'Дети исчезли из payload после группировки'
    assert {str(child['id']) for child in children} == set(ids)
    assert all(child.get('groupId') == group['id'] for child in children), (
        'children должны хранить groupId новой группы (exact fd18 FlatGroupStore)'
    )
    assert {str(value) for value in group.get('shapes', [])} == set(ids), (
        'msoGroup.shapes должен содержать ровно выбранные child ID (exact fd18 FlatGroupStore)'
    )
    assert group.get('parentId') in (None, ''), 'Верхнеуровневая группа не имеет parentId'
    assert _item(after, doc.text_id) == control_before, 'Контрольный объект изменился'

    # Точные границы, а не «покрывает с запасом»: model bounds округляются в createGroup.
    model_boxes = [{'x': child['left'], 'y': child['top'],
                    'width': child['width'], 'height': child['height']} for child in children]
    bounds = _union_bounds(*model_boxes)
    assert bounds, 'Не удалось вычислить union children'
    for group_key, union_key in (('left', 'x'), ('top', 'y'), ('width', 'width'), ('height', 'height')):
        assert abs(group[group_key] - bounds[union_key]) <= 2, (
            f'{group_key}: group={group[group_key]}, union(children)={bounds[union_key]}'
        )

    dom_union = _union_bounds(*dom_children_before.values())
    assert dom_union, 'Не удалось вычислить DOM union детей'
    dom_group = _bbox(doc.page, group['id'])
    for group_key, union_key in (('x', 'x'), ('y', 'y'), ('width', 'width'), ('height', 'height')):
        assert abs(dom_group[group_key] - dom_union[union_key]) <= 3, (
            f'DOM {group_key}: group={dom_group[group_key]}, union={dom_union[union_key]}'
        )
    for item_id, box in dom_children_before.items():
        assert dom_group['x'] <= box['x'] + 3, f'Группа не покрывает child {item_id} слева'
        assert dom_group['y'] <= box['y'] + 3, f'Группа не покрывает child {item_id} сверху'
        assert (dom_group['x'] + dom_group['width'] >= box['x'] + box['width'] - 3), (
            f'Группа не покрывает child {item_id} справа'
        )
        assert (dom_group['y'] + dom_group['height'] >= box['y'] + box['height'] - 3), (
            f'Группа не покрывает child {item_id} снизу'
        )

    # История проверяется до reload; после Redo — persisted/DOM readback.
    assert_history_roundtrip(doc.page, doc.client, doc.token, doc.id,
                             before, after, group_projection, reload=False)
    doc.page.reload(wait_until='domcontentloaded')
    expect(doc.page.get_by_test_id('export-btn')).to_be_visible(timeout=60000)
    reloaded = settled_state(doc.page, doc.client, doc.token, doc.id,
                             lambda p: group_projection(p) == after,
                             group_projection, 'Группа и child-ID сохранились после reload')
    reloaded_group = _group_item(reloaded)
    assert reloaded_group['id'] == group['id']
    assert all(_item(reloaded, item_id).get('groupId') == group['id'] for item_id in ids)
    assert {str(value) for value in reloaded_group.get('shapes', [])} == set(ids)
    reloaded_children = [_item(reloaded, item_id) for item_id in ids]
    reloaded_boxes = [{'x': child['left'], 'y': child['top'],
                       'width': child['width'], 'height': child['height']}
                      for child in reloaded_children]
    reloaded_union = _union_bounds(*reloaded_boxes)
    assert reloaded_union, 'Не удалось вычислить union children после reload'
    for group_key, union_key in (('left', 'x'), ('top', 'y'), ('width', 'width'), ('height', 'height')):
        assert abs(reloaded_group[group_key] - reloaded_union[union_key]) <= 2, (
            f'После reload {group_key}: group={reloaded_group[group_key]}, '
            f'union(children)={reloaded_union[union_key]}'
        )
    reloaded_dom_union = _union_bounds(*[_bbox(doc.page, item_id) for item_id in ids])
    reloaded_dom_group = _bbox(doc.page, group['id'])
    for key in ('x', 'y', 'width', 'height'):
        assert abs(reloaded_dom_group[key] - reloaded_dom_union[key]) <= 3, (
            f'DOM после reload {key}: group={reloaded_dom_group[key]}, union={reloaded_dom_union[key]}'
        )
    for item_id in ids + [group['id']]:
        expect(doc.page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')).to_have_count(1)
