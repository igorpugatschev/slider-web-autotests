"""EF-AUTH-001-02: один отказ без identity, token и protected payload."""

from dataclasses import dataclass, field
from hashlib import sha256

import allure

from clients.api_client import APIClient
from config.settings import get_valid_credentials
from models.auth import AuthErrorResponse
from utils.runtime_output_redaction import (
    register_runtime_sensitive_mapping_values,
    register_runtime_sensitive_values,
)


FORBIDDEN_RESPONSE_KEYS = {
    "access_token",
    "refresh_token",
    "identity",
    "presentation",
    "presentations",
    "protected_payload",
    "token",
    "user",
}


@dataclass(frozen=True)
class _RedactedCredentials:
    email: str = field(repr=False)
    password: str = field(repr=False)

    def __str__(self) -> str:
        return "<redacted-credentials>"


def _nested_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _nested_keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _nested_keys(item)}
    return set()


@allure.feature("Authentication")
@allure.story("B1-CASE-EF-AUTH-001-02: invalid credential is denied without payload")
def test_invalid_credentials_return_access_denied_without_identity_or_protected_payload() -> None:
    credentials = _RedactedCredentials(**get_valid_credentials())
    register_runtime_sensitive_values(credentials.email, credentials.password)
    assert credentials.email and credentials.password, (
        "VALID_EMAIL/VALID_PASSWORD должны быть заданы для isolated auth run"
    )
    invalid_password = sha256(
        (credentials.password + "\0EF-AUTH-001-02").encode("utf-8")
    ).hexdigest()
    if invalid_password == credentials.password:
        invalid_password += "!"
    register_runtime_sensitive_values(invalid_password)

    with APIClient() as client:
        with allure.step("Отправить ровно один request с неверным паролем"):
            response = client.post(
                "/api/v1/auth/login",
                json={"email": credentials.email, "password": invalid_password},
            )
        payload = response.json()
        register_runtime_sensitive_mapping_values(payload)
        register_runtime_sensitive_values(*response.cookies.values())
        assert response.status_code == 401
        denial = AuthErrorResponse.model_validate(payload)
        assert denial.success is False
        assert denial.data is None
        assert denial.error.strip().casefold() in {
            "access is denied",
            "invalid credentials",
            "неверный email или пароль",
        }
        assert not (FORBIDDEN_RESPONSE_KEYS & _nested_keys(payload))
        assert not response.cookies
