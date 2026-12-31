"""Fail-closed lifecycle contract для task-owned Editor history fixtures."""

from __future__ import annotations

import pytest

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
)
from tests.ui.editor_regression_helpers import presentation_is_absent
from utils.team_lifecycle import project_user_profile


def _headers(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def test_owned_history_presentation_cleanup_is_exact_and_fail_closed(
    api_client, auth_token
) -> None:
    profile_response = api_client.get("/api/v1/user", headers=_headers(auth_token))
    profile = project_user_profile(
        profile_response.status_code, profile_response.json()
    )
    assert profile.license_class == "Business"
    assert profile.role_class == "Администратор"

    presentation_id: int | None = None
    absence_proven = False
    try:
        presentation_id = create_disposable_presentation(api_client, auth_token)
        get_presentation_json(api_client, auth_token, presentation_id)
        delete_response = api_client.delete(
            f"/api/v1/dashboard/presentation/{presentation_id}",
            headers=_headers(auth_token),
        )
        assert delete_response.status_code == 200

        absence_response = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": presentation_id, "mode": "get"},
            headers={**_headers(auth_token), "Content-Type": "application/json"},
        )
        if absence_response.status_code == 404:
            absence_proven = True
        else:
            assert absence_response.status_code == 200
            absence_payload = absence_response.json()
            assert isinstance(absence_payload, dict)
            absence_proven = (
                absence_payload.get("success") is False
                and absence_payload.get("error") == "No presentation"
            )
        assert absence_proven is True
    finally:
        if presentation_id is not None and not absence_proven:
            recovery = delete_presentation(
                api_client,
                auth_token,
                presentation_id,
                owner="history-t40-recovery",
                raise_on_failure=False,
            )
            recovered_absence = presentation_is_absent(
                api_client, auth_token, presentation_id
            )
            if recovery.status not in {"success", "already_absent"} or not recovered_absence:
                pytest.fail("CLEANUP_FAILED: history T40 residual", pytrace=False)
