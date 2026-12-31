"""Проверка границы перехода из диалога шаблонов без обращения к стенду."""
from unittest.mock import MagicMock

import pytest

from tests.ui.test_editor_empty_slide_layout_picker import open_template


def test_template_link_must_stay_on_selected_environment():
    page = MagicMock()
    link = page.get_by_role.return_value.filter.return_value.get_by_role.return_value
    link.get_attribute.return_value = "https://other.example.com/dashboard/edit_pres?presentation_id=1"
    with pytest.raises(ValueError, match="выбранного стенда"):
        open_template(page, "https://selected.example.com", 934)
    link.click.assert_called_once_with()  # выбор группы, до перехода по ссылке
