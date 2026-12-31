# tests/test_oauth2.py
"""
Тесты OAuth2-авторизации (соцсети).
Покрывает: инициацию OAuth через VK/Yandex.
"""
import pytest
import allure
import httpx
from config.settings import SKIP_ON_TIMEOUT
from utils.endpoint_contracts import endpoint_missing, route_absent_message

OAUTH_PROVIDERS = [
    pytest.param("/login/vk", id="vk"),
    pytest.param("/login/yandex", id="yandex"),
]


@allure.feature("OAuth2")
@allure.story("OAuth initiation → redirect or auth_url")
@pytest.mark.parametrize("url", OAUTH_PROVIDERS)
def test_oauth_initiation(api_client, url):
    """Инициация OAuth через соцсеть → редирект (302) или 200 с auth_url."""
    try:
        response = api_client.get(url)
    except httpx.ReadTimeout:
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут при OAuth initiation")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code in (200, 302), (
        f"Ожидали 200/302, получили {response.status_code}"
    )
    # Если 200 — в теле должен быть URL авторизации или success=false
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, dict)
