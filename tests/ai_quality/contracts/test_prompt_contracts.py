"""Контракты hash-encoded промптов: без LLM-вызовов, только decode.

Проверяем, что продуктовые промпты Editor (705/720/730/740) собираются
однозначно и что ошибки кодирования возвращаются, а не проглатываются.
"""

from __future__ import annotations

import json

import pytest

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

DECODE_ENDPOINT = "/ai/v3/prompt_decode"


@pytest.fixture(scope="module")
def auth_headers(auth_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth_token}"}


def _decode(api_client, headers, user, system=None) -> dict:
    payload = {"user": user}
    if system is not None:
        payload["system"] = system
    response = api_client.post(DECODE_ENDPOINT, json=payload, headers=headers)
    if response.status_code == 404:
        pytest.skip(f"{DECODE_ENDPOINT} отсутствует на стенде")
    assert response.status_code == 200, f"{DECODE_ENDPOINT}: {response.status_code} {response.text[:300]}"
    document = response.json()
    assert isinstance(document, dict), "ожидался JSON-объект"
    return document


def _decoded_user(document: dict) -> str:
    data = document.get("data") or {}
    value = data.get("user")
    assert isinstance(value, str) and value.strip(), f"нет декодированного user: {json.dumps(document)[:400]}"
    return value


@pytest.mark.parametrize(
    "user, expected",
    [
        ([[720, ["текст", "Исходный текст про космос"]]], ["Исходный текст про космос"]),
        ([[730, ["текст", "Длинный исходный текст для сокращения"]]], ["Длинный исходный текст"]),
        ([[740, [120, "здоровый сон"]]], ["120", "здоровый сон"]),
    ],
    ids=["rewrite-720", "shorten-730", "generate-740"],
)
def test_product_prompt_decodes_arguments(api_client, auth_headers, user, expected):
    decoded = _decoded_user(_decode(api_client, auth_headers, user))
    missing = [fragment for fragment in expected if fragment not in decoded]
    assert not missing, f"в промпте нет {missing}: {decoded[:400]}"


def test_translation_prompt_keeps_line_contract(api_client, auth_headers):
    decoded = _decoded_user(_decode(api_client, auth_headers, [[705, ["русский", 2, "Hello\nWorld"]]]))
    assert "|#|" in decoded, f"нет разделителя строк: {decoded[:400]}"
    assert "2" in decoded
    assert "Hello" in decoded


def test_parameter_count_mismatch_is_reported(api_client, auth_headers):
    document = _decode(api_client, auth_headers, [[730, ["только один аргумент"]]])
    assert document.get("success") is False, f"ожидалась ошибка: {document}"
    assert "Parameters mismatch" in json.dumps(document, ensure_ascii=False)


def test_unknown_prompt_hash_is_reported(api_client, auth_headers):
    document = _decode(api_client, auth_headers, [[999999, ["текст"]]])
    assert document.get("success") is False, f"ожидалась ошибка: {document}"
    assert "not in hash" in json.dumps(document, ensure_ascii=False)


def test_system_prompt_is_derived_when_omitted(api_client, auth_headers):
    document = _decode(api_client, auth_headers, [[740, [100, "тема"]]])
    data = document.get("data") or {}
    system = data.get("system")
    assert isinstance(system, str) and system.strip(), f"system не собран: {json.dumps(document)[:400]}"
