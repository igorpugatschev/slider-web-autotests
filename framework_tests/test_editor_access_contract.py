"""Код отказа не гарантирует, что в ответ не попали слайды."""
from unittest.mock import Mock

import pytest

from tests.ui.test_editor_access_paths import _denied, public_source


def test_access_refusal_rejects_data():
    response = Mock(status_code=403, headers={"content-type": "application/json"}, text="{}")
    response.json.return_value = {"success": False}
    _denied(response, 403)
    response.json.return_value["api"] = {"slides": [{"items": []}]}
    with pytest.raises(AssertionError):
        _denied(response, 403)


def test_source_rejects_modified_cache(monkeypatch, tmp_path):
    page = Mock()
    page.evaluate.side_effect = [[], ["чужая правка"]]
    module = "tests.ui.test_editor_access_paths"
    source = Mock(status_code=200)
    source.json.return_value = {"template_source": True}
    monkeypatch.setattr(module + ".authorized_get", Mock(return_value=source))
    monkeypatch.setattr(module + ".authorized_post", Mock(return_value=Mock(
        status_code=403, text="", headers={})))
    scope = public_source.__wrapped__(page, "", Mock(), None, Mock(), tmp_path)
    next(scope)
    with pytest.raises(AssertionError, match="кэш"):
        next(scope)
