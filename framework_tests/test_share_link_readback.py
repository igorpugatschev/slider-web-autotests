"""Гостевая проверка не принимает ссылку на чужой или неполный документ."""
from unittest.mock import Mock

import pytest

from tests.ui import test_editor_share_link as sharing


@pytest.mark.parametrize("pid,slides", [(7, [1, 2]), (8, [1]), (8, [2, 1])])
def test_rejects_wrong_public_copy(monkeypatch, pid, slides):
    page = Mock(url="https://example.com/editor")
    guest = page.context.browser.new_context.return_value
    url = "https://example.com/s/sample"
    guest.new_page.return_value.locator.return_value.input_value.return_value = url
    guest.request.get.return_value.json.return_value = {"presentation_id": pid, "api": {"slides": slides}}
    response = Mock()
    response.json.return_value = {"data": {"url": url, "link": "sample"}}
    monkeypatch.setattr(sharing, "expect", Mock())
    with pytest.raises(AssertionError):
        sharing._verify_public_copy(page, response, 8, {"slides": [1, 2]})
    guest.close.assert_called_once()


def test_reader_rejects_editable_guest(monkeypatch, tmp_path):
    reader = Mock()
    editable = reader.frame_locator.return_value.locator.return_value
    def check(locator):
        assertion = Mock()
        if locator is editable:
            assertion.to_have_count.side_effect = AssertionError("Доступно редактирование")
        return assertion
    monkeypatch.setattr(sharing, "expect", check)
    with pytest.raises(AssertionError, match="Доступно редактирование"):
        sharing._check_reader(reader, "guest", "текст", tmp_path)


def test_share_roles_isolate_guest_and_other_account(monkeypatch, tmp_path):
    owner = Mock()
    state = tmp_path / "state.json"
    state.touch()
    monkeypatch.setenv("VALID_EMAIL", "owner@example.com")
    monkeypatch.setenv("SECOND_EMAIL", "owner@example.com")
    monkeypatch.setenv("THIRD_EMAIL", "reader@example.com")
    login = Mock(return_value=str(state))
    monkeypatch.setattr(sharing, "build_role_auth_storage_state", login)
    monkeypatch.setattr(sharing, "_check_reader", Mock())
    sharing._check_share_roles(owner, "https://example.com/s/sample", "текст", tmp_path,
                               "chromium", None, Mock(email_variable="VALID_EMAIL"))
    assert login.call_args.kwargs["role_spec"].email_variable == "THIRD_EMAIL"
    sessions = owner.context.browser.new_context.call_args_list
    assert [call.kwargs["storage_state"] for call in sessions] == [None, str(state)]
    assert not state.exists()
