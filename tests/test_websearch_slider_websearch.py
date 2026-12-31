"""Контракт HTTP-валидации невалидных запросов WebSearch v2."""

from __future__ import annotations

import allure
import pytest


@allure.feature("WebSearch")
@allure.story("WEB-V2-002-C01: невалидный запрос отклоняется с 422")
@pytest.mark.parametrize(
    ("payload", "rejected_fields"),
    [
        pytest.param({}, {"model", "hash_prompt"}, id="missing-required-fields"),
        pytest.param(
            {"hash_prompt": {"user": []}},
            {"model"},
            id="missing-model",
        ),
        pytest.param(
            {"model": "yandexgpt-lite"},
            {"hash_prompt"},
            id="missing-hash-prompt",
        ),
        pytest.param(
            {
                "model": "yandexgpt-lite",
                "hash_prompt": {"user": []},
                "top_k": 0,
            },
            {"top_k"},
            id="top-k-below-minimum",
        ),
        pytest.param(
            {
                "model": "yandexgpt-lite",
                "hash_prompt": {"user": []},
                "top_k": 21,
            },
            {"top_k"},
            id="top-k-above-maximum",
        ),
        pytest.param(
            {
                "model": "yandexgpt-lite",
                "hash_prompt": {"user": []},
                "search_pool_size": 0,
            },
            {"search_pool_size"},
            id="search-pool-size-below-minimum",
        ),
        pytest.param(
            {
                "model": "yandexgpt-lite",
                "hash_prompt": {"user": []},
                "search_pool_size": 61,
            },
            {"search_pool_size"},
            id="search-pool-size-above-maximum",
        ),
    ],
)
def test_invalid_request_returns_validation_envelope(
    api_client,
    payload: dict[str, object],
    rejected_fields: set[str],
) -> None:
    response = api_client.post(
        "/websearch/api/v2/slider-websearch",
        json=payload,
    )

    assert response.status_code == 422
    envelope = response.json()
    assert isinstance(envelope, dict)
    assert isinstance(envelope.get("detail"), list)

    locations = {
        tuple(error["loc"])
        for error in envelope["detail"]
        if isinstance(error, dict) and isinstance(error.get("loc"), list)
    }
    assert {("body", field) for field in rejected_fields} <= locations
