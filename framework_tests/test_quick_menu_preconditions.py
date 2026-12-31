from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.ui import test_editor_quick_menu_anchors as menus


def test_unlisted_document_cannot_be_claimed_or_deleted(monkeypatch):
    for symbol in ("_create_presentation_from_template", "_create_text_block"):
        monkeypatch.setattr(menus, symbol, Mock())
    monkeypatch.setattr(menus, "_fork_to_own_presentation", Mock(return_value=17))
    monkeypatch.setattr(menus, "DashboardPresentationsResponse", Mock())
    menus.DashboardPresentationsResponse.model_validate.return_value = SimpleNamespace(
        data=[SimpleNamespace(id=18)]
    )
    delete = Mock()
    monkeypatch.setattr(menus, "delete_presentation", delete)
    owned = Mock()
    fixture = menus.editor.__wrapped__(Mock(), "http://127.0.0.1", Mock(), "test", owned)
    with pytest.raises(AssertionError, match="Fork"):
        next(fixture)
    owned.created.assert_not_called()
    delete.assert_not_called()


def test_flip_requires_clearance_above_anchor(monkeypatch):
    monkeypatch.setattr(menus, "expect", Mock())
    anchor, popup = Mock(), Mock()
    anchor.page.viewport_size = {"width": 300}
    anchor.bounding_box.return_value = dict(x=100, y=200, width=40, height=20)
    popup.bounding_box.return_value = dict(x=90, y=140, width=100, height=60)
    menus.assert_position(anchor, popup, flip=True)
    popup.bounding_box.return_value["y"] = 165
    with pytest.raises(AssertionError):
        menus.assert_position(anchor, popup, flip=True)
