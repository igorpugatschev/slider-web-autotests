# tests/test_save_error.py
"""
Тесты декоратора @saver_error.
Проверяет, что при возникновении ошибки сервер сохраняет её
и продолжает работать. Косвенное тестирование server-side middleware.
"""
import pytest
import allure
import httpx
from clients.api_client import auth_headers
from config.settings import SKIP_ON_TIMEOUT
from utils.endpoint_contracts import endpoint_missing, route_absent_message


@allure.feature("@saver_error")
@allure.story("Invalid endpoint method → not 500")
def test_invalid_method(api_client):
    """Неподдерживаемый HTTP метод к существующему эндпоинту → не 500."""
    try:
        response = api_client.put("/api/v1/auth/login", json={"email": "test@test.com", "password": "test"})
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if response.status_code in (404, 501):
        pytest.skip("Эндпоинт /api/v1/auth/login не поддерживает PUT")
    # Должен быть 405 Method Not Allowed, но не 500
    assert response.status_code != 500, (
        f"Сервер вернул 500 на неподдерживаемый метод: {response.status_code}"
    )


@allure.feature("@saver_error")
@allure.story("Invalid request with extra fields → not 500")
def test_request_with_extra_fields(api_client, auth_token):
    """Запрос с лишними полями → не 500."""
    headers = auth_headers(auth_token)
    try:
        response = api_client.get(
            "/api/v1/user",
            headers=headers,
            params={"extra_field_1": "value1", "extra_field_2": "value2", "page": 1},
        )
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code != 500, (
        f"Сервер вернул 500 на запрос с лишними полями"
    )


@allure.feature("@saver_error")
@allure.story("Delete non-existent resource → not 500")
def test_delete_nonexistent(api_client, auth_token):
    """Удаление несуществующего ресурса → не 500."""
    headers = auth_headers(auth_token)
    try:
        response = api_client.delete(
            "/api/v1/dashboard/presentation/99999999",
            headers=headers,
        )
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    # Допустимо 404, 400, 200, но не 500
    assert response.status_code != 500, (
        f"Сервер вернул 500 при удалении несуществующего ресурса"
    )


@allure.feature("@saver_error")
@allure.story("Negative page number → not 500")
def test_negative_page_number(api_client, auth_token):
    """Отрицательный номер страницы в пагинации → не 500."""
    headers = auth_headers(auth_token)
    try:
        response = api_client.get(
            "/api/v1/dashboard/presentation",
            headers=headers,
            params={"page": -1, "limit": 10, "title": "my"},
        )
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code != 500, (
        f"Сервер вернул 500 на отрицательный page"
    )


@allure.feature("@saver_error")
@allure.story("Zero page limit → not 500")
def test_zero_limit(api_client, auth_token):
    """Нулевой limit в пагинации → не 500."""
    headers = auth_headers(auth_token)
    try:
        response = api_client.get(
            "/api/v1/dashboard/presentation",
            headers=headers,
            params={"page": 1, "limit": 0, "title": "my"},
        )
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code != 500, (
        f"Сервер вернул 500 на limit=0"
    )


@allure.feature("@saver_error")
@allure.story("Server stays up after error triggers → health ok")
def test_server_stays_up_after_errors(api_client):
    """После провоцирования ошибок health endpoint работает."""
    # Сначала спровоцируем ошибки
    for method, url, kwargs in [
        ("put", "/api/v1/auth/login", {"json": {"email": "test@test.com", "password": "test"}}),
        ("get", "/api/v1/dashboard/presentation", {"params": {"page": -1, "limit": 10}}),
    ]:
        try:
            getattr(api_client, method)(url, **kwargs)
        except Exception:
            pass

    # Проверяем что health endpoint жив
    try:
        response = api_client.get("/health/")
    except (httpx.ReadTimeout, httpx.ConnectError):
        if SKIP_ON_TIMEOUT:
            pytest.skip("Таймаут health check после провокации ошибок")
        raise
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 200, (
        f"Сервер упал после провоцирования ошибок: {response.status_code}"
    )
