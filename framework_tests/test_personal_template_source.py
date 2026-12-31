"""Защита личного шаблона от записи при совпадении названий."""
from unittest.mock import MagicMock

import pytest

from tests.ui.helpers.ui_owned_document import create_ui_document


def test_same_title_with_another_source_stops_before_creation():
    page = MagicMock()
    dialog = page.get_by_role.return_value.filter.return_value
    link = dialog.get_by_role.return_value
    base = "http://127.0.0.1"
    link.get_attribute.return_value = f"{base}/dashboard/edit_pres?presentation_id=42"
    with pytest.raises(AssertionError, match="Выбран другой шаблон"):
        create_ui_document(page, base, None, None, personal_source=41)
    page.wait_for_url.assert_not_called()
    page.remove_listener.assert_called_once()
