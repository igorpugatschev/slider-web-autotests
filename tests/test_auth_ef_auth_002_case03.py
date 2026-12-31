"""EF-AUTH-002-03: refresh сохраняет identity и фиксирует статус старого token."""

from dataclasses import dataclass, field
from hmac import compare_digest

import allure

from clients.api_client import APIClient
from config.settings import get_valid_credentials
from models.auth import AuthSuccessResponse, RefreshSuccessResponse, TokenVerifyResponse
from models.user import UserSuccessResponse
from utils.runtime_output_redaction import (
    register_runtime_sensitive_mapping_values,
    register_runtime_sensitive_values,
)
from utils.api_steps import authorized_get


@dataclass(frozen=True)
class _RedactedCredentials:
    email: str = field(repr=False)
    password: str = field(repr=False)

    def __str__(self) -> str:
        return "<redacted-credentials>"


@allure.feature("Authentication")
@allure.story("B1-CASE-EF-AUTH-002-03: refresh keeps identity and records old status")
def test_refresh_rotates_access_and_preserves_identity() -> None:
    credentials = _RedactedCredentials(**get_valid_credentials())
    register_runtime_sensitive_values(credentials.email, credentials.password)
    assert credentials.email and credentials.password, (
        "VALID_EMAIL/VALID_PASSWORD должны быть заданы для isolated auth run"
    )

    with APIClient() as client:
        login_response = client.post(
            "/api/v1/auth/login",
            json={"email": credentials.email, "password": credentials.password},
        )
        login_payload = login_response.json()
        register_runtime_sensitive_mapping_values(login_payload)
        register_runtime_sensitive_values(*login_response.cookies.values())
        assert login_response.status_code == 200
        login = AuthSuccessResponse.model_validate(login_payload)
        old_access = login.data.access_token
        refresh_token = login.data.refresh_token
        register_runtime_sensitive_values(old_access, refresh_token)
        assert refresh_token

        refresh_response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
        )
        refresh_payload = refresh_response.json()
        register_runtime_sensitive_mapping_values(refresh_payload)
        register_runtime_sensitive_values(*refresh_response.cookies.values())
        assert refresh_response.status_code == 200
        refreshed = RefreshSuccessResponse.model_validate(refresh_payload)
        new_access = refreshed.data.access_token
        register_runtime_sensitive_values(new_access, refreshed.data.refresh_token)
        assert new_access != old_access

        user_response = authorized_get(client, "/api/v1/user", new_access)
        user_payload = user_response.json()
        register_runtime_sensitive_mapping_values(user_payload)
        register_runtime_sensitive_values(*user_response.cookies.values())
        assert user_response.status_code == 200
        user = UserSuccessResponse.model_validate(user_payload)
        assert compare_digest(user.data.email.casefold(), credentials.email.casefold())

        old_status_response = authorized_get(client, "/api/v1/auth/token/verify", old_access)
        old_status_payload = old_status_response.json()
        register_runtime_sensitive_mapping_values(old_status_payload)
        register_runtime_sensitive_values(*old_status_response.cookies.values())
        assert old_status_response.status_code in {200, 401}
        old_status = TokenVerifyResponse.model_validate(old_status_payload)
        observed_status = (
            old_status.data.token_status
            if old_status.data is not None
            else f"http_{old_status_response.status_code}"
        )
        assert observed_status in {"valid", "expired", "not_found", "invalid", "http_401"}
        allure.attach(observed_status, "Статус прежнего access token")
