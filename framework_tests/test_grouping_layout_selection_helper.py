"""Контракт helper'а рамочного выделения для 29266."""
from unittest.mock import Mock

from tests.ui import test_editor_quick_menu_grouping_layout as layout


def test_select_two_texts_helper_is_available():
    board = {"x": 0, "y": 0, "width": 1000, "height": 800}
    boxes = [
        {"x": 100, "y": 100, "width": 50, "height": 20},
        {"x": 200, "y": 100, "width": 50, "height": 20},
    ]

    def locator(selector):
        box = board if "#board" in selector else boxes[0] if 'data-id="1000"' in selector else boxes[1]
        return Mock(bounding_box=Mock(return_value=box))

    page = Mock()
    page.locator.side_effect = locator
    layout._select_two_texts(page, 1000, 1001)
    assert page.mouse.down.called
    assert page.mouse.up.called
