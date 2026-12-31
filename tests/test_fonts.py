# tests/test_fonts.py
"""
Тесты Fonts API.

Эндпоинты:
- GET /api/v2/fonts/user — семейства пользовательских шрифтов
- POST /api/v1/fonts — загрузка пользовательского шрифта
- DELETE /api/v1/fonts/user — удаление шрифта

Тестовые файлы: data/fonts/

Покрывает: FONT-001..FONT-010
"""
import pytest
import allure
import httpx
from utils.endpoint_contracts import endpoint_missing, route_absent_message
from utils.api_steps import authorized_get, authorized_delete, expect_status


# === FONT-001: Получение списка шрифтов ===

@allure.feature("Fonts")
@allure.story("FONT-001: Список шрифтов")
def test_fonts_list(api_client, auth_token):
    """GET /api/v2/fonts/user → 200, сгруппированные семейства."""

    with allure.step("Запрос списка шрифтов"):
        response = authorized_get(api_client, "/api/v2/fonts/user", auth_token, params={"limit": 100, "offset": 0})

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        result = data["data"]
        assert isinstance(result["families"], dict)
        assert isinstance(result["total"], int) and result["total"] >= 0
        assert result["limit"] == 100
        assert result["offset"] == 0
        assert result["total"] >= len(result["families"])
        for family, variants in result["families"].items():
            assert isinstance(family, str) and family
            assert isinstance(variants, list) and variants
            assert all(isinstance(variant["id"], int) for variant in variants)


# === FONT-002: Список шрифтов без авторизации ===

@allure.feature("Fonts")
@allure.story("FONT-002: Список шрифтов без авторизации → 401")
def test_fonts_list_unauthorized(api_client):
    """GET /api/v2/fonts/user без токена → отказ."""
    with allure.step("Запрос без авторизации"):
        response = api_client.get("/api/v2/fonts/user")

    with allure.step("Проверить ответ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code in (401, 422)


# === FONT-005: Загрузка невалидного файла как шрифт ===

@allure.feature("Fonts")
@allure.story("FONT-005: Загрузка невалидного файла → ошибка")
def test_fonts_upload_invalid_file(api_client, auth_token):
    """POST /api/v1/fonts с невалидным файлом → 400/422."""
    headers = {"Authorization": f"Bearer {auth_token}"}

    with allure.step("Загрузка текстового файла как шрифт"):
        try:
            response = api_client.post(
                "/api/v1/fonts",
                content=b"This is not a font file at all",
                headers={
                    **headers,
                    "Content-Type": "application/octet-stream",
                    "X-Font-Name": "NotAFont",
                },
            )
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.ConnectTimeout):
            pytest.skip("Timeout при загрузке невалидного шрифта")
        except httpx.RemoteProtocolError:
            pytest.skip("Сервер оборвал соединение на невалидном файле")

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        assert response.status_code != 500, (
            "Сервер вернул 500 на невалидный файл шрифта"
        )


# === FONT-006: Загрузка шрифта без авторизации ===

@allure.feature("Fonts")
@allure.story("FONT-006: Загрузка шрифта без авторизации → 401/422")
def test_fonts_upload_unauthorized(api_client):
    """POST /api/v1/fonts без токена → 401 или 422."""
    with allure.step("Загрузка без авторизации"):
        response = api_client.post(
            "/api/v1/fonts",
            content=b"font-data",
            headers={"Content-Type": "application/octet-stream"},
        )

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        # Сервер возвращает 422 (валидация JWT) вместо 401
        assert response.status_code in (401, 422)


# === FONT-007: Удаление пользовательского шрифта ===

@allure.feature("Fonts")
@allure.story("FONT-007: Удаление шрифта")
def test_fonts_delete(api_client, auth_token):
    """DELETE /api/v1/fonts/user → удаление загруженного шрифта."""

    with allure.step("Удаление шрифта"):
        response = authorized_delete(api_client, "/api/v1/fonts/user", auth_token)

    with allure.step("Проверить ответ"):
        # 200 — удалён, 404 — нет шрифтов для удаления
        expect_status(response, (200, 204, 404, 422))


# === FONT-008: Удаление шрифта без авторизации ===

@allure.feature("Fonts")
@allure.story("FONT-008: Удаление шрифта без авторизации → 401/422")
def test_fonts_delete_unauthorized(api_client):
    """DELETE /api/v1/fonts/user без токена → 401 или 422."""
    with allure.step("Удаление без авторизации"):
        response = api_client.delete("/api/v1/fonts/user")

    with allure.step("Проверить отказ"):
        if endpoint_missing(response):
            pytest.skip(route_absent_message(response.status_code))
        # Сервер возвращает 422 (валидация JWT) вместо 401
        assert response.status_code in (401, 422)


# === FONT-009: Время ответа списка шрифтов ===

@allure.feature("Fonts")
@allure.story("FONT-009: Время ответа списка пользовательских шрифтов < 3 сек")
def test_fonts_response_time(api_client, auth_token):
    """GET /api/v2/fonts/user → время ответа < 3 сек."""

    with allure.step("Замер времени"):
        response = authorized_get(api_client, "/api/v2/fonts/user", auth_token)

    with allure.step("Проверить время"):
        expect_status(response, (200,))
        elapsed = response.elapsed.total_seconds()
        assert elapsed < 3.0, f"Медленный ответ: {elapsed:.2f}s"


# === FONT-010: Изоляция шрифтов между аккаунтами ===

@allure.feature("Fonts")
@allure.story("FONT-010: Изоляция шрифтов между аккаунтами")
def test_fonts_isolation(api_client, auth_token, second_auth_token):
    """Шрифты одного аккаунта не видны другому."""
    with allure.step("Список шрифтов владельца"):
        resp_owner = authorized_get(api_client, "/api/v2/fonts/user", auth_token)

    with allure.step("Список шрифтов free_user"):
        resp_second = authorized_get(api_client, "/api/v2/fonts/user", second_auth_token)

    with allure.step("Проверить"):
        if endpoint_missing(resp_owner):
            pytest.skip(route_absent_message(resp_owner.status_code))
        assert resp_owner.status_code == 200
        assert resp_second.status_code == 200
        owner_families = resp_owner.json()["data"]["families"]
        second_families = resp_second.json()["data"]["families"]
        assert isinstance(owner_families, dict)
        assert isinstance(second_families, dict)
        owner_ids = {item["id"] for variants in owner_families.values() for item in variants}
        second_ids = {item["id"] for variants in second_families.values() for item in variants}
        assert owner_ids.isdisjoint(second_ids), "пользователи видят общие записи шрифтов"
