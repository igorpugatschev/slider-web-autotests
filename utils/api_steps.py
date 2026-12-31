"""Шаги API-теста: авторизованный вызов и проверка контракта ответа.

Один шаг сценария повторялся в каждом тесте отдельными строками — сборка
заголовка `Authorization`, вызов клиента, skip отсутствующего маршрута и
allowlist кодов ответа. Пока эти решения записаны в теле теста, они
дублируются и расходятся между файлами, поэтому живут здесь.

Модуль не скрывает результат: `expect_status` падает на неожиданном коде и
пропускает только действительно отсутствующий маршрут.
"""

from __future__ import annotations

import httpx
import pytest

from clients.api_client import auth_headers
from utils.endpoint_contracts import endpoint_missing, route_absent_message


def authorized_get(client, path: str, token: str, **kwargs) -> httpx.Response:
    """GET с авторизацией: заголовок собирается в одном месте."""
    return _authorized_call(client, "get", path, token, **kwargs)


def authorized_post(client, path: str, token: str, **kwargs) -> httpx.Response:
    """POST с авторизацией: тело и параметры передаются как у клиента."""
    return _authorized_call(client, "post", path, token, **kwargs)


def authorized_put(client, path: str, token: str, **kwargs) -> httpx.Response:
    """PUT с авторизацией: тело и параметры передаются как у клиента."""
    return _authorized_call(client, "put", path, token, **kwargs)


def authorized_delete(client, path: str, token: str, **kwargs) -> httpx.Response:
    """DELETE с авторизацией: параметры передаются как у клиента."""
    return _authorized_call(client, "delete", path, token, **kwargs)


async def authorized_get_async(client, path: str, token: str, **kwargs) -> httpx.Response:
    """Async GET с авторизацией для `AsyncAPIClient` (см. `_authorized_call_async`)."""
    return await _authorized_call_async(client, "get", path, token, **kwargs)


async def authorized_post_async(client, path: str, token: str, **kwargs) -> httpx.Response:
    """Async POST с авторизацией для `AsyncAPIClient` (см. `_authorized_call_async`)."""
    return await _authorized_call_async(client, "post", path, token, **kwargs)


def _pop_auth_headers(token: str, kwargs: dict) -> dict:
    """Собрать Bearer-заголовок и дополнить его заголовками из `kwargs`.

    Забирает `headers` из `kwargs`, чтобы вызов клиента получил один словарь.
    """
    headers = auth_headers(token)
    extra_headers = kwargs.pop("headers", None)
    if extra_headers:
        headers.update(extra_headers)
    return headers


async def _authorized_call_async(client, method: str, path: str, token: str, **kwargs) -> httpx.Response:
    """Вызвать async-метод клиента с Bearer-заголовком и дополнительными заголовками."""
    headers = _pop_auth_headers(token, kwargs)
    return await getattr(client, method)(path, headers=headers, **kwargs)


def _authorized_call(client, method: str, path: str, token: str, **kwargs) -> httpx.Response:
    """Вызвать метод клиента с Bearer-заголовком и дополнительными заголовками."""
    headers = _pop_auth_headers(token, kwargs)
    return getattr(client, method)(path, headers=headers, **kwargs)


def expect_status(response: httpx.Response, allowed: tuple[int, ...]) -> None:
    """Проверить код ответа по allowlist, пропустив отсутствующий маршрут.

    Отсутствующий маршрут — наблюдаемый факт сборки, а не пройденная проверка,
    поэтому он даёт skip с причиной. Любой другой код вне allowlist — падение.
    """
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code in allowed, _mismatch_message(response, allowed)


def first_presentation_id_or_skip(client, token: str) -> int:
    """Идентификатор первой презентации тестового аккаунта или skip.

    Сценарии rename и export начинаются одинаково: взять существующую
    презентацию. Без неё проверять нечего, поэтому отсутствие списка или
    пустой список — skip с причиной, а не падение.
    """
    response = authorized_get(
        client,
        "/api/v1/dashboard/presentation",
        token,
        params={"title": "my", "page": 1, "limit": 1},
    )
    if response.status_code != 200:
        pytest.skip(f"Список презентаций недоступен (HTTP {response.status_code})")
    payload = response.json()
    presentations = payload.get("data", payload.get("presentations", payload.get("items", [])))
    if not presentations:
        pytest.skip("У тестового аккаунта нет презентаций")
    return presentations[0]["id"]


def expect_base_response(response: httpx.Response) -> None:
    """Проверить конверт BaseResponse: HTTP 200, поле success, причина отказа.

    Контракт части эндпоинтов таков: валидация формата отсутствует, бизнес-отказ
    приходит с HTTP 200 и полем success. Поэтому код ответа и наличие причины
    проверяются вместе — иначе «200 без success» прошёл бы молча.
    """
    assert response.status_code == 200, (
        f"{_request_label(response)}контракт отвечает BaseResponse, "
        f"получили {response.status_code}: {response.text}"
    )
    payload = response.json()
    assert "success" in payload, f"Нет поля success: {payload}"
    if payload.get("success") is False:
        assert payload.get("error") or payload.get("description"), (
            f"Бизнес-отказ без error/description: {payload}"
        )


def probe_get(client, path: str, token: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба GET: авторизованный запрос и проверка допустимых кодов одним шагом."""
    expect_status(authorized_get(client, path, token, **kwargs), allowed)


def probe_post(client, path: str, token: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба POST: авторизованный запрос и проверка допустимых кодов одним шагом."""
    expect_status(authorized_post(client, path, token, **kwargs), allowed)


def probe_put(client, path: str, token: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба PUT: авторизованный запрос и проверка допустимых кодов одним шагом."""
    expect_status(authorized_put(client, path, token, **kwargs), allowed)


def probe_delete(client, path: str, token: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба DELETE: авторизованный запрос и проверка допустимых кодов одним шагом."""
    expect_status(authorized_delete(client, path, token, **kwargs), allowed)


def unauthorized_probe_get(client, path: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба GET без авторизации: ответ и допустимые коды одним шагом."""
    expect_status(client.get(path, **kwargs), allowed)


def unauthorized_probe_post(client, path: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба POST без авторизации: ответ и допустимые коды одним шагом."""
    expect_status(client.post(path, **kwargs), allowed)


def unauthorized_probe_put(client, path: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба PUT без авторизации: ответ и допустимые коды одним шагом."""
    expect_status(client.put(path, **kwargs), allowed)


def unauthorized_probe_delete(client, path: str, allowed: tuple[int, ...], **kwargs) -> None:
    """Проба DELETE без авторизации: ответ и допустимые коды одним шагом."""
    expect_status(client.delete(path, **kwargs), allowed)


def _mismatch_message(response: httpx.Response, allowed: tuple[int, ...]) -> str:
    allowed_codes = ", ".join(str(code) for code in allowed)
    label = _request_label(response)
    return f"{label}ответ {response.status_code}, ожидались коды: {allowed_codes}"


def _request_label(response: httpx.Response) -> str:
    """Метод и путь запроса для диагностики; пустая строка, если запрос неизвестен."""
    try:
        request = response.request
    except RuntimeError:
        return ""
    return f"{request.method} {request.url.path}: "
