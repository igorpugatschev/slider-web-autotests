"""EF-AUTH-002-01: действующий token и независимая проверка identity."""

from dataclasses import dataclass, field
from hmac import compare_digest

import allure

from clients.api_client import APIClient
from config.settings import get_valid_credentials
from models.auth import AuthSuccessResponse, TokenVerifyResponse
from models.user import UserSuccessResponse
from utils.runtime_output_redaction import (
    register_runtime_sensitive_mapping_values,
    register_runtime_sensitive_values,
)


@dataclass(frozen=True)
class _RedactedCredentials:
    email: str = field(repr=False)
    password: str = field(repr=False)

    def __str__(self) -> str:
        return "<redacted-credentials>"


@allure.feature("Authentication")
@allure.story("B1-CASE-EF-AUTH-002-01: valid token has same-identity read-back")
def test_valid_token_is_verified_and_reads_same_identity() -> None:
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

        access_token = login.data.access_token
        register_runtime_sensitive_values(access_token, login.data.refresh_token)
        headers = {"Authorization": f"Bearer {access_token}"}

        verify_response = client.get("/api/v1/auth/token/verify", headers=headers)
        verify_payload = verify_response.json()
        register_runtime_sensitive_mapping_values(verify_payload)
        register_runtime_sensitive_values(*verify_response.cookies.values())
        assert verify_response.status_code == 200
        verified = TokenVerifyResponse.model_validate(verify_payload)
        assert verified.success is True
        assert verified.data is not None
        assert verified.data.token_status == "valid"

        user_response = client.get("/api/v1/user", headers=headers)
        user_payload = user_response.json()
        register_runtime_sensitive_mapping_values(user_payload)
        register_runtime_sensitive_values(*user_response.cookies.values())
        assert user_response.status_code == 200
        user = UserSuccessResponse.model_validate(user_payload)
        assert user.success is True
        assert compare_digest(user.data.email.casefold(), credentials.email.casefold())
