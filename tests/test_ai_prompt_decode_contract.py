"""Source-level AI prompt traceability contracts.

These tests do not call an AI provider. They verify the hash-based prompt
contract used by Editor/Dashboard AI routes so transport/quality tests can
capture and decode what was actually sent.
"""

import allure
import pytest
from utils.endpoint_contracts import endpoint_missing, route_absent_message


@allure.feature("AI source traceability")
@allure.story("AI-SRC-001: /ai/v3/prompt_decode expands encoded prompt tuples")
@pytest.mark.ai
def test_ai_v3_prompt_decode_expands_user_and_system(api_client, auth_token):
    headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}
    payload = {
        "user": [[10001, ["QA smoke prompt"]]],
        "system": [[800, []]],
    }

    response = api_client.post("/ai/v3/prompt_decode", json=payload, headers=headers)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))

    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body.get("success") is True, body
    assert body["data"]["user"] == "QA smoke prompt."
    assert "структуру презентации" in body["data"]["system"]


@allure.feature("AI source traceability")
@allure.story("AI-SRC-002: /ai/v3/prompt_decode rejects unknown prompt hash key")
@pytest.mark.ai
def test_ai_v3_prompt_decode_rejects_unknown_hash_key(api_client, auth_token):
    headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}
    payload = {
        "user": [[999999, ["unknown"]]],
        "system": [[800, []]],
    }

    response = api_client.post("/ai/v3/prompt_decode", json=payload, headers=headers)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))

    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body.get("success") is False, body
    assert "KEY 999999 not in hash" in body.get("error", "")

