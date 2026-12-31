"""Офлайн-контракты helpers для 28976: реальный вызов под моками браузера."""
from unittest.mock import MagicMock, patch
from pathlib import Path

import pytest

from tests.ui import test_editor_slide_background_picker as sb


def test_document_contract():
    page = MagicMock()
    page.locator.return_value.is_visible.return_value = False
    api = MagicMock()
    api.get.return_value.raise_for_status.return_value = None
    api.get.return_value.json.return_value = {"data": [{"id": 42}]}
    res = MagicMock()
    res.namespace = "QA"
    with patch.object(sb, '_create_presentation_from_template', return_value='src'), \
         patch.object(sb, '_create_text_block'), \
         patch.object(sb, '_fork_to_own_presentation', return_value=42), \
         patch.object(sb, 'DashboardPresentationsResponse') as model, \
         patch.object(sb, 'expect'), \
         patch.object(sb, 'delete_presentation'):
        model.model_validate.return_value.data = [MagicMock(id=42)]
        gen = sb.document.__wrapped__(page, 'http://base', api, 'token', res)
        assert next(gen) == (page, 42, 'QA')
        try:
            gen.close()
        except (RuntimeError, TypeError):
            pass
    res.require_owned.assert_called_with('presentation', 42)
    res.created.assert_called_with('presentation', 42)


def test_photo_contract(tmp_path):
    path = sb.photo.__wrapped__(tmp_path)
    assert path.exists() and path.name == 'фон.png'


def test_picker_contract():
    page = MagicMock()
    replace = page.get_by_text.return_value.filter.return_value
    replace.is_visible.return_value = False
    with patch.object(sb, '_open_additional_slide_menu') as menu:
        sb._picker(page)
    menu.assert_called_once_with(page)
    replace.click.assert_called_once_with()


def test_tab_contract():
    page = MagicMock()
    result = sb._tab(page, 'Загрузить')
    page.get_by_text.assert_called_once_with('Загрузить', exact=True)
    assert result is page.get_by_text.return_value.filter.return_value


def test_upload_contract(tmp_path):
    page = MagicMock()
    path = tmp_path / 'x.png'
    with patch.object(sb, '_tab') as tab:
        sb._upload(page, path)
    tab.assert_called_once_with(page, 'Загрузить')
    tab.return_value.click.assert_called_once_with()
    page.locator.assert_called_once_with('input[name="media_img"]')
    page.locator.return_value.set_input_files.assert_called_once_with(path)


def test_appearance_contract():
    page = MagicMock()
    page.locator.return_value.evaluate.return_value = ['rgb(1,2,3)', 'none']
    assert sb._appearance(page) == ['rgb(1,2,3)', 'none']
    page.locator.assert_called_once_with(sb.BOARD)


def test_decoded_contract():
    page = MagicMock()
    sb._decoded(page, 'old', local=True)
    _, kwargs = page.wait_for_function.call_args
    assert kwargs['arg'] == [sb.BOARD, 'old', True]
    assert kwargs['timeout'] == 45000


def test_active_contract():
    page = MagicMock()
    with patch.object(sb, '_thumbnail_map', return_value=[{'id': 7, 'class': 'Active thumb'}]) as tmap:
        assert sb._active(page) == 7
    tmap.assert_called_once_with(page)


def test_saved_contract():
    page = MagicMock()
    payload = {'slides': [{'id': 9, 'bgMode': 'image', 'bgImage': 'url'}]}
    with patch.object(sb, 'wait_for_presentation_json', return_value=payload) as wait:
        assert sb._saved(page, 5, 'api', 'token', '9', 'url') == 'url'
    wait.assert_called_once()
