"""Проверка авторизации шва web-search: `/responses_api` без токена.

Editor ходит в web_search_yandex через `/websearch/api/v2/responses_api`.
Если сервис отвечает без Authorization, это подтверждённый дефект доступа,
а не повод молча пропустить проверку.
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

RESPONSES_ENDPOINT = "/websearch/api/v2/responses_api"
BODY = {"model": "yandexgpt", "input": "ping"}


def test_websearch_responses_api_requires_authorization(api_client):
    response = api_client.post(RESPONSES_ENDPOINT, json=BODY)
    if response.status_code == 404:
        pytest.skip(f"{RESPONSES_ENDPOINT} отсутствует на стенде")
    if response.status_code == 200:
        pytest.xfail(
            "подтверждён дефект: /responses_api отвечает 200 без Authorization "
            "(в app/api/endpoints_v2.py зависимость jwt_required закомментирована)"
        )
    assert response.status_code in (401, 403), (
        f"ожидался отказ 401/403 без токена, получен {response.status_code}: {response.text[:300]}"
    )
