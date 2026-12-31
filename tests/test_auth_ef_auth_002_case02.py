"""EF-AUTH-002-02: неправильный token не раскрывает identity или payload."""

import allure

from clients.api_client import APIClient
from models.auth import TokenVerifyResponse
from utils.runtime_output_redaction import (
    register_runtime_sensitive_mapping_values,
    register_runtime_sensitive_values,
)
from utils.api_steps import authorized_get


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


def _nested_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _nested_keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _nested_keys(item)}
    return set()


@allure.feature("Authentication")
@allure.story("B1-CASE-EF-AUTH-002-02: invalid token is denied without identity")
def test_invalid_token_is_denied_without_identity_or_protected_payload() -> None:
    invalid_token = "ef-auth-002.invalid.task-token"
    register_runtime_sensitive_values(invalid_token)

    with APIClient() as client:
        response = authorized_get(client, "/api/v1/auth/token/verify", invalid_token)
        payload = response.json()
        register_runtime_sensitive_mapping_values(payload)
        register_runtime_sensitive_values(*response.cookies.values())

        assert response.status_code == 401
        denial = TokenVerifyResponse.model_validate(payload)
        assert denial.success is False
        assert denial.error
        assert not (FORBIDDEN_RESPONSE_KEYS & _nested_keys(payload))
        assert not response.cookies
