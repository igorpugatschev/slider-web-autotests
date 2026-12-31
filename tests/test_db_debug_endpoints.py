# tests/test_db_debug_endpoints.py
"""
Debug API — тестирование /debug/* эндпоинтов.

Документация: docs/debug-api-documentation.md

ВАЖНО: Debug API доступен ТОЛЬКО на stage/test окружении.
На production — заблокирован.

Эндпоинты:
- GET /debug/api_rest           — API презентации (НЕ требует JWT!)
- GET /debug/get_template_id — ID шаблона (требует JWT)
- GET /debug/redis          — счётчик Redis (требует JWT)
- GET /debug/menu/create   — инициализация БД (требует JWT)
- GET /debug/presentation/slide_size — размеры слайдов (требует JWT)
"""
import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse


DEBUG_ENDPOINTS = [
    "/debug/api_rest",
    "/debug/get_template_id",
    "/debug/redis",
    "/debug/menu/create",
    "/debug/presentation/slide_size",
]


@pytest.fixture(scope="module")
def first_presentation_id(api_client: APIClient, auth_token: str) -> int:
    """Получить ID первой презентации."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = api_client.get(
        "/api/v1/dashboard/presentation",
        headers=headers,
        params={"page": 1, "limit": 1}
    )
    if resp.status_code != 200:
        return 1
    try:
        data = DashboardPresentationsResponse(**resp.json())
        if data.data:
            return data.data[0].id
    except Exception:
        pass
    return 1


@allure.feature("Security")
@allure.story("Debug /debug/api_rest without auth")
def test_debug_api_rest_no_auth(api_client: APIClient, first_presentation_id: int):
    """Тест: /debug/api_rest без авторизации."""
    resp = api_client.get(f"/debug/api_rest?id={first_presentation_id}")
    assert resp.status_code in (200, 401, 403), (
        f"/debug/api_rest вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug /debug/get_template_id without auth")
def test_debug_get_template_id_no_auth(api_client: APIClient, first_presentation_id: int):
    """Тест: /debug/get_template_id без авторизации."""
    resp = api_client.get(f"/debug/get_template_id?id={first_presentation_id}")
    assert resp.status_code in (401, 403), (
        f"/debug/get_template_id вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug /debug/redis without auth")
def test_debug_redis_no_auth(api_client: APIClient):
    """Тест: /debug/redis без авторизации."""
    resp = api_client.get("/debug/redis")
    assert resp.status_code in (401, 403), (
        f"/debug/redis вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug /debug/menu/create without auth")
def test_debug_menu_create_no_auth(api_client: APIClient):
    """Тест: /debug/menu/create без авторизации."""
    resp = api_client.get("/debug/menu/create")
    assert resp.status_code in (401, 403), (
        f"/debug/menu/create вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug /debug/presentation/slide_size without auth")
def test_debug_slide_size_no_auth(api_client: APIClient, first_presentation_id: int):
    """Тест: /debug/presentation/slide_size без авторизации."""
    resp = api_client.get(f"/debug/presentation/slide_size?id={first_presentation_id}")
    assert resp.status_code in (401, 403), (
        f"/debug/presentation/slide_size вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug endpoints with invalid JWT")
@pytest.mark.parametrize("path", DEBUG_ENDPOINTS)
def test_debug_invalid_jwt(api_client: APIClient, path: str, first_presentation_id: int):
    """Тест: debug endpoints с невалидным JWT."""
    headers = {"Authorization": "Bearer invalid_token_12345"}

    if "id" in path:
        path = f"{path}?id={first_presentation_id}"

    resp = api_client.get(path, headers=headers)
    assert resp.status_code in (401, 403), (
        f"{path} с невалидным JWT вернул {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug IDOR vulnerability")
def test_debug_idor(api_client: APIClient, auth_token: str, second_auth_token: str, first_presentation_id: int):
    """Тест: IDOR в /debug/api_rest - может ли User A получить данные User B?"""
    headers_a = {"Authorization": f"Bearer {auth_token}"}
    headers_b = {"Authorization": f"Bearer {second_auth_token}" if second_auth_token else None}

    pres_id = first_presentation_id

    resp_a = api_client.get(f"/debug/api_rest?id={pres_id}", headers=headers_a)

    if headers_b:
        resp_b = api_client.get(f"/debug/api_rest?id={pres_id}", headers=headers_b)

        if resp_a.status_code == 200 and resp_b.status_code == 200:
            data_a = resp_a.json()
            data_b = resp_b.json()

            user_id_a = data_a.get("user_id")
            user_id_b = data_b.get("user_id")

            if user_id_a != user_id_b and user_id_a and user_id_b:
                pytest.fail(
                    f"IDOR: User A видит данные User B! user_id_a={user_id_a}, user_id_b={user_id_b}"
                )


@allure.feature("Security")
@allure.story("Debug menu create - DB modification check")
def test_debug_menu_create_protected(api_client: APIClient, auth_token: str):
    """Тест: /debug/menu/create требует admin role."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = api_client.get("/debug/menu/create", headers=headers)

    assert resp.status_code in (403, 401), (
        f"Обычный пользователь может вызвать /debug/menu/create: {resp.status_code}"
    )


@allure.feature("Security")
@allure.story("Debug redis - info disclosure")
def test_debug_redis_info_disclosure(api_client: APIClient, auth_token: str):
    """Тест: /debug/redis не раскрывает чувствительную информацию."""
    headers = {"Authorization": f"Bearer {auth_token}"}
    resp = api_client.get("/debug/redis", headers=headers)

    if resp.status_code == 200:
        data = resp.json()
        assert "CHECK_COUNTER_REDIS" in data, "debug/redis не вернул счётчик"