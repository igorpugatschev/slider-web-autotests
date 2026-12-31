# tests/test_session.py
"""
Тесты декоратора @is_user_session.
Проверяет, что запросы без валидной сессии (JWT) возвращают 401.
Косвенное тестирование server-side middleware.
"""
import pytest
import allure
from utils.test_layer_contracts import adversarial_runtime_guard
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get


adversarial_runtime_guard()

# Набор защищённых эндпоинтов (GET) для проверки отсутствия сессии
PROTECTED_GET_ENDPOINTS = [
    "/api/v1/dashboard/presentation?page=1&limit=1&title=my",
    "/api/v1/dashboard/templates?page=1&limit=1&title=my",
    "/api/v1/user",
    "/api/v1/dashboard/notification?page=1",
    "/api/v1/team/my_team?page=1&limit=10",
    "/api/v1/fonts",
]

# Набор защищённых эндпоинтов (POST)
PROTECTED_POST_ENDPOINTS = [
    "/api/v1/presentation/rename",
    "/api/v1/team/add",
]

# Набор защищённых эндпоинтов (DELETE)
PROTECTED_DELETE_ENDPOINTS = [
    "/api/v1/dashboard/presentation/1",
    "/api/v1/team/member?user_id=1",
]


@allure.feature("@is_user_session")
@allure.story("Protected GET without session → 401")
@pytest.mark.parametrize("url", PROTECTED_GET_ENDPOINTS,
                         ids=[u.split("?")[0].split("/")[-1] for u in PROTECTED_GET_ENDPOINTS])
def test_protected_get_no_session(api_client, url):
    """GET защищённый эндпоинт без сессии → 401."""
    response = api_client.get(url)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401, (
        f"GET {url}: ожидали 401, получили {response.status_code}"
    )


@allure.feature("@is_user_session")
@allure.story("Protected POST without session → 401 or 422")
@pytest.mark.parametrize("url", PROTECTED_POST_ENDPOINTS,
                         ids=[u.split("/")[-1] for u in PROTECTED_POST_ENDPOINTS])
def test_protected_post_no_session(api_client, url):
    """POST защищённый эндпоинт без сессии → 401 (или 422 если валидация раньше)."""
    response = api_client.post(url, json={"test": True})
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    # Некоторые эндпоинты возвращают 422 (валидация тела) до проверки сессии
    assert response.status_code in (401, 422), (
        f"POST {url}: ожидали 401/422, получили {response.status_code}"
    )


@allure.feature("@is_user_session")
@allure.story("Protected DELETE without session → 401 or 422")
@pytest.mark.parametrize("url", PROTECTED_DELETE_ENDPOINTS,
                         ids=[u.split("?")[0].split("/")[-1] for u in PROTECTED_DELETE_ENDPOINTS])
def test_protected_delete_no_session(api_client, url):
    """DELETE защищённый эндпоинт без сессии → 401 (или 422)."""
    response = api_client.delete(url)
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    # Некоторые эндпоинты возвращают 422 (валидация params) до проверки сессии
    assert response.status_code in (401, 422), (
        f"DELETE {url}: ожидали 401/422, получили {response.status_code}"
    )


@allure.feature("@is_user_session")
@allure.story("Protected endpoint with invalid JWT → 401")
def test_protected_endpoint_invalid_jwt(api_client):
    """Запрос к защищённому эндпоинту с невалидным JWT → 401."""
    headers = {"Authorization": "Bearer invalid.jwt.token"}
    response = api_client.get(
        "/api/v1/user",
        headers=headers,
    )
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 401, (
        f"Ожидали 401, получили {response.status_code}"
    )


@allure.feature("@is_user_session")
@allure.story("Protected endpoint with expired JWT → 401")
def test_protected_endpoint_expired_jwt(api_client):
    """Запрос к защищённому эндпоинту с истекшим JWT → 401."""
    expired_jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxIiwiZXhwIjoxNjAwMDAwMDAwLCJpc3MiOiJzbGlkZXItYXV0aCJ9."
        "fake_signature"
    )
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", expired_jwt, params={"page": 1, "limit": 1, "title": "my"})

    assert response.status_code == 401, (
        f"Ожидали 401, получили {response.status_code}"
    )
