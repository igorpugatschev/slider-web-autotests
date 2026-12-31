"""Контракт helpers для task-owned UI-теста 29188."""

from unittest.mock import Mock

from tests.ui.test_editor_smart_block_chain_control import (
    _all_items,
    _item_locator,
    _smart_object,
)


def test_smart_block_chain_control_helpers_are_available():
    payload = {
        "slides": [
            {
                "items": [
                    {"id": 1, "type": "text"},
                    {"id": 2, "type": "msoGroup", "smartRepeat": {"version": 1}},
                ]
            }
        ]
    }
    assert len(_all_items(payload)) == 2
    assert _smart_object(payload)["id"] == 2

    page = Mock()
    _item_locator(page, 1)
    page.locator.assert_called_once()
