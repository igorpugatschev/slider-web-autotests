from __future__ import annotations

import json

import pytest

from models.team_lifecycle import (
    InvitationTokenError,
    TeamProfileSchemaError,
    TeamDeltaError,
    TeamEnvelopeSchemaError,
)
from utils.team_lifecycle import (
    attribute_exact_task_relation,
    collect_notification_inventory,
    collect_team_inventory,
    parse_invitation_content,
    project_complete_notification_pages,
    project_complete_team_pages,
    project_user_profile,
)


class _PagedTransport:
    def __init__(self, pages: dict[int, tuple[int, dict]]) -> None:
        self.pages = pages
        self.calls: list[int] = []

    def get_page(self, page: int, *, limit: int) -> tuple[int, dict]:
        self.calls.append(page)
        return self.pages[page]


def _pagination(*, total_items: int, current_page: int = 1, total_pages: int = 1) -> dict:
    return {
        "total_items": total_items,
        "total_pages": total_pages,
        "current_page": current_page,
        "page_size": 100,
        "has_next": current_page < total_pages,
        "has_previous": current_page > 1,
    }


def _team_page(items: list[dict] | None, *, page: int = 1, pages: int = 1, total: int | None = None) -> tuple[int, dict]:
    if items is None:
        return 200, {"success": True, "data": None}
    return 200, {
        "success": True,
        "data": {
            "team": items,
            "pagination": _pagination(total_items=len(items) if total is None else total, current_page=page, total_pages=pages),
        },
    }


def _member(member_id: int, email: str, role: str) -> dict:
    return {"id": member_id, "email": email, "role": role}


def test_successful_null_team_data_is_exact_empty_json_safe_projection() -> None:
    rows, projection = project_complete_team_pages([_team_page(None)])

    assert rows == ()
    assert projection.item_count == 0
    assert projection.data_kind == "null"
    assert json.loads(json.dumps(projection.to_dict())) == projection.to_dict()


def test_user_profile_projection_is_opaque_nullable_and_json_safe() -> None:
    identity = "user" + "@" + "example.test"
    projection = project_user_profile(
        200,
        {"success": True, "data": {"email": identity, "license": {"name": "Business"}, "role": None}},
    )

    assert projection.license_class == "Business"
    assert projection.role_class is None
    assert projection.identity_hash
    assert identity not in repr(projection)
    assert identity not in json.dumps(projection.to_dict())


@pytest.mark.parametrize(
    "status,payload",
    [
        (401, {"success": False, "data": None}),
        (200, {"success": True, "data": None}),
        (200, {"success": True, "data": {"email": "", "license": {"name": "Free"}, "role": None}}),
        (200, {"success": True, "data": {"email": "u" + "@" + "example.test", "license": "Free"}}),
        (200, {"success": True, "data": {"email": "u" + "@" + "example.test", "license": {"name": "Free"}}}),
    ],
)
def test_user_profile_malformed_or_status_forms_fail_closed(status: int, payload: dict) -> None:
    with pytest.raises(TeamProfileSchemaError):
        project_user_profile(status, payload)


@pytest.mark.parametrize(
    "page",
    [
        (401, {"success": False, "data": None}),
        (200, {"success": True, "data": {}}),
        (200, {"success": True, "data": {"team": None, "pagination": {}}}),
    ],
)
def test_team_null_or_malformed_forms_fail_closed(page: tuple[int, dict]) -> None:
    with pytest.raises(TeamEnvelopeSchemaError):
        project_complete_team_pages([page])


def test_team_pagination_requires_complete_unique_stable_identity() -> None:
    first = _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")], page=1, pages=2, total=2)
    second = _team_page([_member(2, "member" + "@" + "example.test", "Редактор")], page=2, pages=2, total=2)

    rows, projection = project_complete_team_pages([first, second])

    assert [row.member_id for row in rows] == [1, 2]
    assert projection.item_count == 2
    assert projection.admin_count == 1
    assert projection.editor_count == 1


def test_team_pagination_rejects_duplicate_or_incomplete_pages() -> None:
    first = _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")], page=1, pages=2, total=2)

    with pytest.raises(TeamEnvelopeSchemaError):
        project_complete_team_pages([first])

    second = _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")], page=2, pages=2, total=2)
    with pytest.raises(TeamEnvelopeSchemaError):
        project_complete_team_pages([first, second])


def test_team_collector_fetches_until_terminal_page() -> None:
    transport = _PagedTransport({
        1: _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")], page=1, pages=2, total=2),
        2: _team_page([_member(2, "member" + "@" + "example.test", "Редактор")], page=2, pages=2, total=2),
    })

    rows, projection = collect_team_inventory(transport)

    assert transport.calls == [1, 2]
    assert len(rows) == projection.item_count == 2


def test_collector_rejects_page_cap_and_total_drift() -> None:
    cap_transport = _PagedTransport({
        page: _team_page([], page=page, pages=101, total=0) for page in range(1, 101)
    })
    with pytest.raises(TeamEnvelopeSchemaError, match="cap"):
        collect_team_inventory(cap_transport)

    drift = _PagedTransport({
        1: _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")], page=1, pages=2, total=2),
        2: _team_page([], page=2, pages=2, total=1),
    })
    with pytest.raises(TeamEnvelopeSchemaError, match="drift"):
        collect_team_inventory(drift)


def test_exact_candidate_delta_attributes_one_task_owned_relation() -> None:
    before, _ = project_complete_team_pages([
        _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")])
    ])
    after, _ = project_complete_team_pages([
        _team_page([
            _member(1, "owner" + "@" + "example.test", "Администратор"),
            _member(2, "candidate" + "@" + "example.test", "Ожидает подтверждения"),
        ])
    ])

    relation = attribute_exact_task_relation(
        before,
        after,
        candidate_email="candidate" + "@" + "example.test",
    )

    assert relation.member_id == 2
    assert "candidate" + "@" + "example.test" not in repr(relation)
    assert "candidate_email=<redacted>" in repr(relation)


def test_delta_rejects_removed_or_multiple_relations() -> None:
    before, _ = project_complete_team_pages([
        _team_page([_member(1, "owner" + "@" + "example.test", "Администратор")])
    ])
    after, _ = project_complete_team_pages([
        _team_page([
            _member(2, "candidate" + "@" + "example.test", "Ожидает подтверждения"),
            _member(3, "other" + "@" + "example.test", "Ожидает подтверждения"),
        ])
    ])

    with pytest.raises(TeamDeltaError):
        attribute_exact_task_relation(before, after, candidate_email="candidate" + "@" + "example.test")


def test_successful_null_notification_data_is_exact_empty_projection() -> None:
    rows, projection = project_complete_notification_pages([(200, {"success": True, "data": None})])

    assert rows == ()
    assert projection.item_count == 0
    assert projection.data_kind == "null"


@pytest.mark.parametrize("items,kind", [(None, "null"), ([], "list")])
def test_notification_nullable_items_normalize_with_exact_data_kind(items, kind: str) -> None:
    payload = {"success": True, "data": {"items": items, "pagination": _pagination(total_items=0)}}
    rows, projection = project_complete_notification_pages([(200, payload)])
    assert rows == ()
    assert projection.data_kind == kind


def test_notification_collector_requires_stable_unique_complete_pages() -> None:
    first = (200, {"success": True, "data": {"items": [{"id": 1, "title": "safe", "content": "safe"}], "pagination": _pagination(total_items=2, current_page=1, total_pages=2)}})
    second = (200, {"success": True, "data": {"items": [{"id": 2, "title": "safe", "content": "safe"}], "pagination": _pagination(total_items=2, current_page=2, total_pages=2)}})
    transport = _PagedTransport({1: first, 2: second})
    rows, projection = collect_notification_inventory(transport)
    assert transport.calls == [1, 2]
    assert len(rows) == projection.item_count == 2

    duplicate = _PagedTransport({1: first, 2: (200, {"success": True, "data": {"items": [{"id": 1, "title": "safe", "content": "safe"}], "pagination": _pagination(total_items=2, current_page=2, total_pages=2)}})})
    with pytest.raises(TeamEnvelopeSchemaError):
        collect_notification_inventory(duplicate)


def test_invitation_parser_returns_redacted_memory_only_token() -> None:
    owner = "owner" + "@" + "example.test"
    synthetic_origin = "https:" + "//example.test"
    content = f"Вступить в команду: {synthetic_origin}/team/sign_in_team?owner={owner}&token_team=SYNTHETIC_TEAM_TOKEN_7E91"

    invitation = parse_invitation_content(content, expected_owner=owner)

    assert str(invitation.token_team) == "SYNTHETIC_TEAM_TOKEN_7E91"
    assert repr(invitation.token_team) == "<redacted>"
    assert "SYNTHETIC_TEAM_TOKEN_7E91" not in repr(invitation)
    assert invitation.to_dict() == {"owner": "<redacted>", "token_team": "<redacted>"}
    assert "SYNTHETIC_TEAM_TOKEN_7E91" not in json.dumps(invitation.to_dict())


@pytest.mark.parametrize(
    "content",
    [
        "no link",
        "https:" + "//example.test/team/sign_in_team?owner=wrong%40example.test&token_team=SYNTHETIC_TEAM_TOKEN_7E91",
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test",
        "https:" + "//example.test/other?owner=owner%40example.test&token_team=SYNTHETIC_TEAM_TOKEN_7E91",
    ],
)
def test_invitation_parser_fails_closed(content: str) -> None:
    with pytest.raises(InvitationTokenError):
        parse_invitation_content(content, expected_owner="owner" + "@" + "example.test")


@pytest.mark.parametrize(
    "content",
    [
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&token_team=ONE trailing",
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&token_team=ONE "
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&token_team=TWO",
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&token_team=ONE&extra=1",
        "https:" + "//example.test/team/sign_in_team?owner=owner%40example.test&owner=owner%40example.test&token_team=ONE",
    ],
)
def test_invitation_parser_rejects_non_exact_url_content(content: str) -> None:
    with pytest.raises(InvitationTokenError) as caught:
        parse_invitation_content(content, expected_owner="owner" + "@" + "example.test")
    assert "ONE" not in str(caught.value)
    assert "TWO" not in str(caught.value)
