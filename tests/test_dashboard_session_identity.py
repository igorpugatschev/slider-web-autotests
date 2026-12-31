"""Stage-delta контракты безопасной идентичности Dashboard-сессии."""

from __future__ import annotations

import allure

import hashlib
import json

from utils.team_lifecycle import project_user_profile
from utils.api_steps import authorized_get


KNOWN_ROLES = frozenset({"Администратор", "Редактор", "Ожидает подтверждения"})


def _opaque(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _project_team(response) -> tuple[str, tuple[str, ...]]:
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    assert response.status_code == 200
    assert isinstance(payload, dict) and payload.get("success") is True
    assert isinstance(data, dict)
    pagination = data.get("pagination")
    rows = data.get("team")
    assert isinstance(pagination, dict)
    assert isinstance(rows, list)
    assert pagination == {
        "current_page": 1,
        "page_size": 100,
        "total_items": len(rows),
        "total_pages": 1,
        "has_next": False,
        "has_previous": False,
    }

    safe_rows: list[tuple[int, str, str]] = []
    admin_identities: list[str] = []
    for row in rows:
        assert isinstance(row, dict)
        member_id = row.get("id")
        email = row.get("email")
        role = row.get("role")
        assert isinstance(member_id, int) and member_id > 0
        assert isinstance(email, str)
        assert role in KNOWN_ROLES
        if role == "Администратор":
            assert email
            admin_identities.append(_opaque(email))
        safe_rows.append((member_id, _opaque(email), role))
    assert len({row[0] for row in safe_rows}) == len(safe_rows)
    return _opaque(safe_rows), tuple(admin_identities)


@allure.feature("Dashboard Authentication")
@allure.story("DASH-AUTH-T02: valid session identity is stable and team-admin bound")
def test_valid_session_returns_same_sanitized_identity_once(api_client, auth_token):

    first_response = authorized_get(api_client, "/api/v1/user", auth_token)
    second_response = authorized_get(api_client, "/api/v1/user", auth_token)
    first_payload = first_response.json()
    second_payload = second_response.json()
    first_profile = project_user_profile(first_response.status_code, first_payload)
    second_profile = project_user_profile(second_response.status_code, second_payload)

    assert first_profile == second_profile
    assert first_profile.license_class == "Business"
    assert first_profile.role_class == "Администратор"

    first_team_response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 100})
    second_team_response = authorized_get(api_client, "/api/v1/team/my_team", auth_token, params={"page": 1, "limit": 100})
    first_team_hash, first_admin_identities = _project_team(first_team_response)
    second_team_hash, second_admin_identities = _project_team(second_team_response)

    assert first_team_hash == second_team_hash
    assert first_admin_identities == second_admin_identities
    assert first_admin_identities == (first_profile.identity_hash,)
