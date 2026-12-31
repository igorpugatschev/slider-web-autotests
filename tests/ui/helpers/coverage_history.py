"""Независимый read-back пользовательской истории по стабильным ID."""
from copy import deepcopy
import json
import allure
from playwright.sync_api import expect
from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json


_GEOMETRY = ('id', 'type', 'slideId', 'left', 'top', 'width', 'height', 'angle',
             'pathData', 'svgShapeData', 'parentId', 'groupId')


def item_projection(payload, fields=_GEOMETRY):
    """Сериализованные поля объектов, включая детей; volatile поля исключены явно."""
    def project(item):
        result = {key: deepcopy(item[key]) for key in fields if key in item}
        for key in ('shape_container', 'groupItems'):
            if isinstance(item.get(key), list):
                result[key] = [project(child) for child in item[key]]
        return result
    return [
        {'id': slide['id'], 'order': slide['order'], 'items': [project(item) for item in slide.get('items', [])]}
        for slide in payload['slides']
    ]


def read_state(client, token, presentation_id, project=item_projection):
    return project(get_presentation_json(client, token, presentation_id))


def settled_state(page, client, token, presentation_id, predicate, project=item_projection,
                  description='Состояние дождалось ожидаемого предиката'):
    """Ждёт persisted-состояния по предикату и возвращает проекцию.

    `read_state` — немедленное чтение и может вернуть состояние до асинхронной
    записи UI-действия; для снятия `before`/`after` истории нужен именно wait.
    """
    return project(wait_for_presentation_json(
        page, client, token, presentation_id, predicate, description=description,
    ))


def assert_history_roundtrip(page, client, token, presentation_id, before, after,
                             project=item_projection, *, reload=True):
    """Проверяет две заранее наблюдённые стороны одного действия, а не лишь enabled."""
    assert before != after, 'История требует действительно изменённого состояния'
    def wait(expected, description):
        try:
            return wait_for_presentation_json(
                page, client, token, presentation_id,
                lambda payload: project(payload) == expected, description=description,
            )
        except AssertionError:
            actual = read_state(client, token, presentation_id, project)
            diagnostic = {'expected': expected, 'actual': actual}
            allure.attach(json.dumps(diagnostic, ensure_ascii=False),
                          name=description, attachment_type=allure.attachment_type.JSON)
            raise AssertionError(description + ': ' + json.dumps(diagnostic, ensure_ascii=False)) from None
    wait(after, 'Состояние действия сохранено до Undo')
    undo = page.get_by_role('button', name='Undo action', exact=True)
    expect(undo).to_be_enabled()
    undo.click()
    wait(before, 'Undo вернул точное исходное состояние')
    redo = page.get_by_role('button', name='Redo action', exact=True)
    expect(redo).to_be_enabled()
    redo.click()
    wait(after, 'Redo восстановил точное конечное состояние')
    if reload:
        page.reload(wait_until='domcontentloaded')
        expect(page.get_by_test_id('export-btn')).to_be_visible(timeout=60000)
        wait(after, 'Конечное состояние осталось после reload')


def changed_state(page, client, token, presentation_id, before, project=item_projection):
    payload = wait_for_presentation_json(
        page, client, token, presentation_id,
        lambda current: project(current) != before,
        description='Пользовательское действие изменило persisted состояние',
    )
    return project(payload)
