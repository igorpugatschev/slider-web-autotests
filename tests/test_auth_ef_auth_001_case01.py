"""EF-AUTH-001-01: вход и независимое чтение текущего пользователя."""

from dataclasses import dataclass, field
from hmac import compare_digest

import allure

from clients.api_client import APIClient
from config.settings import get_valid_credentials
from models.auth import AuthSuccessResponse
from models.user import UserSuccessResponse
from utils.runtime_output_redaction import register_runtime_sensitive_values
from utils.ui_runtime import RedactedSecret
from utils.api_steps import authorized_get


@dataclass(frozen=True)
class _RedactedCredentials:
    email: str = field(repr=False)
    password: str = field(repr=False)

    def __str__(self) -> str:
        return "<redacted-credentials>"


@allure.feature("Authentication")
@allure.story("B1-CASE-EF-AUTH-001-01: valid login has same-identity read-back")
def test_valid_credentials_return_same_identity_on_protected_readback() -> None:
    """Проверяет приложение как есть; закрытие клиента не объявляется JWT revoke."""
    credentials = _RedactedCredentials(**get_valid_credentials())
    register_runtime_sensitive_values(credentials.email, credentials.password)
    assert credentials.email and credentials.password, (
        "VALID_EMAIL/VALID_PASSWORD должны быть заданы для isolated auth run"
    )

    with APIClient() as client:
        with allure.step("Выполнить ровно один login request"):
            login_response = client.post(
                "/api/v1/auth/login",
                json={"email": credentials.email, "password": credentials.password},
            )
        assert login_response.status_code == 200
        login_payload = login_response.json()
        token_data = login_payload.get("data") or {}
        register_runtime_sensitive_values(
            token_data.get("access_token"), token_data.get("refresh_token")
        )
        login = AuthSuccessResponse.model_validate(login_payload)
        assert login.success is True
        assert login.error is None
        assert login.data.access_token
        assert login.data.token_type.lower() == "bearer"

        with allure.step("Прочитать текущего пользователя новым Bearer token"):
            profile_response = authorized_get(client, "/api/v1/user", RedactedSecret(login.data.access_token))
        assert profile_response.status_code == 200
        profile = UserSuccessResponse.model_validate(profile_response.json())
        assert profile.success is True
        assert profile.error is None
        assert "role" in profile_response.json()["data"]
        assert profile.data.role is None or isinstance(profile.data.role, str)
        assert compare_digest(
            profile.data.email.strip().casefold(),
            credentials.email.strip().casefold(),
        ), "Protected read-back returned another identity"
