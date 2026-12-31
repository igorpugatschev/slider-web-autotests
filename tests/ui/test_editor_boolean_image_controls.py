"""28418: UI-прозрачность и фигурные фотоконтейнеры, отдельные документы."""
import pytest
from playwright.sync_api import expect
from tests.ui.test_editor_boolean_image_operations import (
    _seed, _select, _saved, _record, _items, _item, _click_shape,
    _run_boolean_operation, _open_editor, browser_type_launch_args,
    _presentation, _pair,
)
from tests.ui.editor_content_helpers import (
    get_presentation_json,set_presentation_json,wait_for_presentation_json,open_editor,
)


def test_ui_opacity_survives_load_save_and_union(content_authed_page,ui_base_url,
        api_client,content_auth_token,content_disposable_presentation):
    page,pid=content_authed_page,content_disposable_presentation
    _seed(page,ui_base_url,api_client,content_auth_token,pid)
    _click_shape(page,4101,x_ratio=.12)
    field=page.locator('[title="Прозрачность"] input:not([type="range"])')
    if not field.is_visible():
        page.locator('[class*="right_button"]:visible').click()
    expect(field).to_have_count(1)
    field.fill('20'); field.press('Enter'); field.press('Tab')
    before=wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p: _items(p)[0]['opacity']==pytest.approx(.8),
        description='UI 20% прозрачности сохраняет opacity0.8')
    _record(page,pid,'opacity-ui-saved',before)
    _open_editor(page,ui_base_url,pid)
    control=get_presentation_json(api_client,content_auth_token,pid)
    assert _items(control)[0]['opacity']==pytest.approx(.8), 'Прозрачность потерялась до логической операции'
    _click_shape(page,4101,x_ratio=.12)
    if not field.is_visible():
        page.locator('[class*="right_button"]:visible').click()
    displayed=field.input_value()
    print('reopened_transparency_display',displayed,'persisted_opacity',_items(control)[0]['opacity'])
    _record(page,pid,'opacity-ui-reopened',control)
    _select(page); _run_boolean_operation(page,'Объединение')
    saved=_saved(page,api_client,content_auth_token,pid)
    _record(page,pid,'opacity-union',saved)
    _open_editor(page,ui_base_url,pid)
    reopened=get_presentation_json(api_client,content_auth_token,pid)
    _record(page,pid,'opacity-reopened',reopened)
    assert _items(saved)[0]['opacity']==pytest.approx(.8), 'Объединение сбросило установленную пользователем прозрачность'
    assert _items(reopened)[0]['opacity']==pytest.approx(.8)
    print('opacity_union_persistence','PASS')
    assert displayed=='20', f'Отдельное расхождение UI: введено 20%, показано {displayed}%; opacity и Union сохранены корректно'


def test_shaped_photo_template_container_available(content_authed_page,ui_base_url,
        api_client,content_auth_token,content_disposable_presentation):
    page,pid=content_authed_page,content_disposable_presentation
    _seed(page,ui_base_url,api_client,content_auth_token,pid,'fill')
    # Сначала получаем непроизвольный контур настоящей пользовательской операцией.
    _select(page); _run_boolean_operation(page,'Вычитание')
    saved=_saved(page,api_client,content_auth_token,pid)
    saved['isTemplate']=True
    set_presentation_json(api_client,content_auth_token,pid,saved)
    assert get_presentation_json(api_client,content_auth_token,pid)['isTemplate'] is True
    open_editor(page,f'{ui_base_url}/dashboard/edit_web_template?presentation_id={pid}')
    target=_item(page,4101)
    expect(target.locator('image').first).to_be_visible()
    _click_shape(page,4101,x_ratio=.15,y_ratio=.2)
    _record(page,pid,'photo-template-selected',get_presentation_json(api_client,content_auth_token,pid))
    panel=page.locator('[class*="right_button"]:visible')
    if panel.count():
        panel.click()
    template=page.locator('[title="Шаблон"]')
    _record(page,pid,'photo-template-sidebar',get_presentation_json(api_client,content_auth_token,pid))
    expect(template).to_have_count(1,timeout=5000)
    buttons=template.locator('button')
    print('template_buttons',buttons.count())
    # Семантика выбора подтверждается UI и сохранённым флагом, не API-инъекцией.
    expect(buttons).to_have_count(2)
    buttons.nth(0).click()
    final=wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p: _items(p)[0].get('isImagePlaceholder') is True,
        description='Фигурный контейнер сохраняет режим заглушки')
    _record(page,pid,'photo-template-placeholder',final)


def test_raster_template_container_roundtrip(content_authed_page,ui_base_url,
        api_client,content_auth_token,content_disposable_presentation):
    """28388: обычное изображение в шаблоне переключается заглушка ↔ оригинал."""
    page,pid=content_authed_page,content_disposable_presentation
    payload=_presentation(_pair('raster')[0])
    payload['isTemplate']=True
    set_presentation_json(api_client,content_auth_token,pid,payload)
    before=get_presentation_json(api_client,content_auth_token,pid)
    assert _items(before)==_items(payload), 'Предусловие: API read-back отличается от фикстуры'
    assert before['isTemplate'] is True
    seeded=_items(before)[0]['media']
    open_editor(page,f'{ui_base_url}/dashboard/edit_web_template?presentation_id={pid}')
    expect(_item(page,4101).locator('img').first).to_be_visible()
    _click_shape(page,4101,x_ratio=.5,y_ratio=.5)
    _record(page,pid,'raster-template-selected',before)
    panel=page.locator('[class*="right_button"]:visible')
    if panel.count():
        panel.click()
    template=page.locator('[title="Шаблон"]')
    expect(template).to_have_count(1,timeout=5000)
    buttons=template.locator('button')
    # Панель шаблонного изображения не должна исчезнуть для обычного растра.
    expect(buttons).to_have_count(2)
    buttons.nth(0).click()
    placeholder=wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p: _items(p)[0].get('isImagePlaceholder') is True,
        description='Изображение переходит в режим заглушки')
    _record(page,pid,'raster-template-placeholder',placeholder)
    buttons.nth(1).click()
    restored=wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p: _items(p)[0].get('isImagePlaceholder') is False,
        description='Изображение возвращается к оригиналу')
    _record(page,pid,'raster-template-original',restored)
    kept=_items(placeholder)[0].get('media')
    media=_items(restored)[0].get('media')
    print('raster_container_roundtrip','PASS','seeded_kind',
        seeded.split(':')[0] if ':' in seeded else '/static',
        'placeholder_media',kept,'restored_media',media)
    # Изображение могло быть перезалито при загрузке в шаблон (data-URI → файл хранения).
    # Oracle: режим заглушки не подменяет картинку заглушкой-иконкой и не теряет её.
    stub={'/static/images/loadImg.png','/static/images/default_icon.svg',
        '/static/images/1_bit.png'}
    assert media not in stub, f'Возврат к оригиналу оставил служебную заглушку {media}'
    assert media, 'Смена контейнера потеряла изображение: media пуст'
    assert media==kept, 'Смена контейнера изменила изображение между режимами'
    expect(_item(page,4101).locator('img').first).to_be_visible()


@pytest.fixture(scope='session',autouse=True)
def record_browser_version(browser):
    print('browser_version',browser.version)
