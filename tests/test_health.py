# tests/test_health.py
"""
Health check тесты (Smoke).
Покрывает все 6 health-check эндпоинтов из Postman-коллекции.
Асинхронные по умолчанию (async-first контракт): AsyncAPIClient,
конкурентная проверка всех эндпоинтов через asyncio.gather.
"""
import asyncio

import pytest
import allure
from clients.api_client import AsyncAPIClient

HEALTH_ENDPOINTS = [
    pytest.param("/health/", id="basic"),
    pytest.param("/health/status", id="status"),
    pytest.param("/health/ready", id="readiness"),
    pytest.param("/health/live", id="liveness"),
    pytest.param("/health/info", id="info"),
    pytest.param("/health/metrics", id="metrics"),
]


@allure.feature("Health Check")
@allure.story("Health endpoints → 200")
@pytest.mark.parametrize("url", HEALTH_ENDPOINTS)
async def test_health_check(url):
    """Health check эндпоинты → 200, тело не пустое."""
    async with AsyncAPIClient() as client:
        response = await client.get(url)
    assert response.status_code == 200, (
        f"Health {url}: ожидали 200, получили {response.status_code}"
    )
    assert len(response.text) > 0, f"Health {url}: пустое тело ответа"


@allure.feature("Health Check")
@allure.story("Health response time < 2000ms")
@pytest.mark.parametrize("url", HEALTH_ENDPOINTS)
async def test_health_response_time(url):
    """Health check время ответа < 2000ms."""
    async with AsyncAPIClient() as client:
        response = await client.get(url)
    assert response.status_code == 200, (
        f"Health {url}: ожидали 200, получили {response.status_code}"
    )
    elapsed_ms = response.elapsed.total_seconds() * 1000
    assert elapsed_ms < 2000, (
        f"Health {url}: время ответа {elapsed_ms:.0f}ms > 2000ms"
    )


@allure.feature("Health Check")
@allure.story("Health endpoints конкурентно → 200")
async def test_health_all_endpoints_concurrently():
    """Все 6 health-эндпоинтов проверяются конкурентно одним клиентом."""
    async with AsyncAPIClient() as client:
        responses = await asyncio.gather(
            *(client.get(url) for url in [param.values[0] for param in HEALTH_ENDPOINTS])
        )
    for url, response in zip(HEALTH_ENDPOINTS, responses):
        assert response.status_code == 200, (
            f"Health {url.values[0]}: ожидали 200, получили {response.status_code}"
        )
        assert len(response.text) > 0, f"Health {url.values[0]}: пустое тело ответа"
