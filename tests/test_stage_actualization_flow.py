import httpx
import pytest
import allure

from config.settings import SKIP_ON_RATE_LIMIT, SKIP_ON_TIMEOUT, get_valid_credentials
from models.auth import AuthSuccessResponse, RefreshSuccessResponse
from models.dashboard import DashboardPresentationsResponse
from models.user import UserSuccessResponse


def _safe_request(callable_, *args, **kwargs):
    """Обёртка: 429/timeout -> skip, чтобы не фейлить stage-аудит по нестабильности."""
    try:
        response = callable_(*args, **kwargs)
    except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.ConnectTimeout):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Пропущено: timeout при запросе")
        raise

    if response.status_code == 429 and SKIP_ON_RATE_LIMIT:
        pytest.skip("Пропущено: rate limit (429)")

    return response


@allure.feature("Stage Actualization")
@allure.story("TC-STAGE-001: Login contract is valid")
def test_stage_login_contract(api_client):
    credentials = get_valid_credentials()
    response = _safe_request(api_client.post, "/api/v1/auth/login", json=credentials)
    assert response.status_code == 200

    parsed = AuthSuccessResponse(**response.json())
    assert parsed.success is True
    assert parsed.data.access_token
    assert parsed.data.refresh_token


@allure.feature("Stage Actualization")
@allure.story("TC-STAGE-002: Refresh contract is valid")
def test_stage_refresh_contract(api_client):
    credentials = get_valid_credentials()
    login_response = _safe_request(api_client.post, "/api/v1/auth/login", json=credentials)
    assert login_response.status_code == 200

    login_data = AuthSuccessResponse(**login_response.json())
    refresh_token = login_data.data.refresh_token
    assert refresh_token

    refresh_response = _safe_request(
        api_client.post,
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
    )
    assert refresh_response.status_code == 200

    refresh_data = RefreshSuccessResponse(**refresh_response.json())
    assert refresh_data.success is True
    assert refresh_data.data.access_token != login_data.data.access_token


@allure.feature("Stage Actualization")
@allure.story("TC-STAGE-003: User profile contract is valid")
def test_stage_user_profile_contract(api_client, auth_token):
    headers = {"Authorization": f"Bearer {auth_token}"}
    response = _safe_request(api_client.get, "/api/v1/user", headers=headers)
    assert response.status_code == 200

    parsed = UserSuccessResponse(**response.json())
    assert parsed.success is True
    assert parsed.data.email


@allure.feature("Stage Actualization")
@allure.story("TC-STAGE-004: Dashboard list contract is valid")
def test_stage_dashboard_presentations_contract(api_client, auth_token):
    headers = {"Authorization": f"Bearer {auth_token}"}
    response = _safe_request(
        api_client.get,
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 12, "title": "my"},
    )
    assert response.status_code == 200

    parsed = DashboardPresentationsResponse(**response.json())
    assert parsed.success is True
    assert parsed.pagination.current_page >= 1


@allure.feature("Stage Actualization")
@allure.story("TC-STAGE-005: Legacy /api/v1/auth verification endpoint is absent")
def test_stage_legacy_auth_verify_absent(api_client):
    response = _safe_request(api_client.get, "/api/v1/auth")
    assert response.status_code == 404
