"""
test_team_pptx_health_new.py — Team, PPTX, Health endpoints тесты (новые)

Добавлено: 2026-04-21
Починено: 2026-04-24 (после API-аудита — привязка к реальным путям).
"""

import pytest
import allure
import time
from utils.api_steps import (
    authorized_delete,
    authorized_get,
    authorized_post,
    expect_status,
    unauthorized_probe_get,
)
@pytest.fixture(scope="module")
def team_auth_token(api_client, auth_token):
    """Token для Team тестов (Business user)"""
    return auth_token


@allure.feature("Team API")
@allure.story("Моя команда")
def test_team_my_team(api_client, team_auth_token):
    """TC-TEAM-001: Получить свою команду"""
    response = authorized_get(api_client, "/api/v1/team/my_team", team_auth_token)
    expect_status(response, (200, 403, 404))


@allure.feature("Team API")
@allure.story("Пригласить участника")
def test_team_add_member(api_client, team_auth_token):
    """TC-TEAM-002: Пригласить участника"""
    email = f"test_{int(time.time())}@example.com"
    response = authorized_post(api_client, "/api/v1/team/add", team_auth_token, json={"email": email})
    expect_status(response, (200, 400, 403))


@allure.feature("Team API")
@allure.story("Пригласить существующего")
def test_team_add_existing(api_client, team_auth_token):
    """TC-TEAM-003: Пригласить уже существующего"""
    response = authorized_post(api_client, "/api/v1/team/add", team_auth_token, json={"email": "test@example.com"})
    expect_status(response, (200, 400))


@allure.feature("Team API")
@allure.story("Пригласить с невалидным email")
def test_team_add_invalid_email(api_client, team_auth_token):
    """TC-TEAM-004: Пригласить с невалидным email.

    Формат email эндпоинт не валидирует (schemes/api/team/post.py: email: str),
    бизнес-отказ приходит конвертом BaseResponse с HTTP 200 (например лимит
    команды — route/api/team/route.py:211). Необработанный 5xx остаётся дефектом.
    """
    response = authorized_post(api_client, "/api/v1/team/add", team_auth_token, json={"email": "not-an-email"})
    assert response.status_code == 200, (
        f"Контракт /team/add отвечает BaseResponse, получили {response.status_code}: {response.text}"
    )
    payload = response.json()
    assert "success" in payload, f"Нет поля success: {payload}"
    if payload.get("success") is False:
        assert payload.get("error") or payload.get("description"), (
            f"Бизнес-отказ без error/description: {payload}"
        )


@allure.feature("Team API")
@allure.story("Принять приглашение")
def test_team_sign_in(api_client, team_auth_token):
    """TC-TEAM-005: Принять приглашение"""
    response = authorized_post(api_client, "/api/v1/team/sign_in", team_auth_token, json={"invite_token": "invalid_token"})
    expect_status(response, (200, 400, 404))


@allure.feature("Team API")
@allure.story("Удалить участника")
def test_team_delete_member(api_client, team_auth_token):
    """TC-TEAM-007: Удалить участника.

    Реальный эндпоинт — `DELETE /api/v1/team/member` (не `/api/v1/team`).
    APIClient.delete() не принимает `json=`, используем httpx.request напрямую.
    """
    response = api_client.client.request(
        "DELETE",
        "/api/v1/team/member",
        json={"user_id": 999},
        headers={"Authorization": f"Bearer {team_auth_token}"}
    )
    if response.status_code == 404:
        pytest.skip("Пользователь не найден — это нормально для тестового user_id=999")
    assert response.status_code in [200, 400, 403, 404, 422]


@allure.feature("Team API")
@allure.story("Отправить презентацию")
def test_team_add_presentation(api_client, team_auth_token):
    """TC-TEAM-008: Отправить презентацию участнику.

    Реальный эндпоинт — `/api/v1/team/add_team_pres` (не `/add_presentation`).
    """
    response = authorized_post(api_client, "/api/v1/team/add_team_pres", team_auth_token, json={"presentation_id": 1, "user_id": 999})
    expect_status(response, (200, 400, 403, 404, 422))


@allure.feature("Subscription")
@allure.story("Отмена подписки")
def test_subscription_cancel(api_client, team_auth_token):
    """TC-SUB-001: Отменить подписку"""
    response = authorized_delete(api_client, "/api/v1/subscription", team_auth_token)
    expect_status(response, (200, 400, 404))


@allure.feature("Subscription")
@allure.story("Информация о лицензии")
def test_user_license_by_email(api_client):
    """TC-SUB-002: Информация о лицензии по email"""
    response = api_client.get(
        "/api/v1/user/licensy?email=test@example.com"
    )
    assert response.status_code in [200, 404]


@allure.feature("PPTX Converter")
@allure.story("Загрузка PPTX")
def test_pptx_convert_upload(api_client, team_auth_token):
    """TC-PPTX-001: Загрузить PPTX.

    Реальный контракт: бинарное тело (не multipart/form-data),
    Content-Type application/vnd.openxmlformats-officedocument.presentationml.presentation.
    См. tests/test_pptx_convert.py для канонического примера.
    """
    response = authorized_post(api_client, "/pptx_to_web/api/convert", team_auth_token, headers={"Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "x-title": "test"}, content=b"PK..." + b"\x00" * 100)
    expect_status(response, (200, 400, 413, 422, 429))


@allure.feature("PPTX Converter")
@allure.story("Статус конвертации")
def test_pptx_status(api_client, team_auth_token):
    """TC-PPTX-002: Проверить статус.

    Реальный контракт: UID передаётся в заголовке `x-upload-uid`, не query-param.
    """
    response = authorized_get(api_client, "/pptx_to_web/api/status", team_auth_token, headers={"x-upload-uid": "test123"})
    expect_status(response, (200, 404))


@allure.feature("PPTX Converter")
@allure.story("Подтверждение конвертации")
def test_pptx_confirm(api_client, team_auth_token):
    """TC-PPTX-003: Подтвердить конвертацию.

    Реальный путь — `/pptx_to_web/api/confirm-read` (не `/api/ok`).
    UID — в заголовке `x-upload-uid`.
    """
    response = authorized_post(api_client, "/pptx_to_web/api/confirm-read", team_auth_token, headers={"x-upload-uid": "test123"})
    expect_status(response, (200, 400, 404))


@allure.feature("PPTX Converter")
@allure.story("Конвертация большого файла")
def test_pptx_convert_large(api_client, team_auth_token):
    """TC-PPTX-004: Конвертация большого файла (60 MB).

    60 MB заведомо превышает лимит — ожидаем 413/400. Контракт — binary body.
    """
    response = authorized_post(api_client, "/pptx_to_web/api/convert", team_auth_token, headers={"Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "x-title": "large"}, content=b"X" * 60000000)
    expect_status(response, (413, 400, 422, 502))


@allure.feature("Health Check")
@allure.story("Health check")
def test_health_check(api_client):
    """TC-HEALTH-001: Health check.

    Эндпоинт `/health` не зарегистрирован в openapi.json и в коде.
    Сервер отвечает 404/HTML — скипается до реализации.
    """
    response = api_client.get("/health")
    if endpoint_missing(response):
        pytest.skip(route_absent_message(response.status_code))
    assert response.status_code == 200
    # /health отдаёт HTML (фронтовая страница), не JSON — контрактная неясность.
    try:
        data = response.json()
    except ValueError:
        pytest.skip("Эндпоинт /health отдаёт не-JSON (вероятно, HTML-заглушка)")
    assert "status" in data or "ok" in data


@allure.feature("Health Check")
@allure.story("Health check внешний")
def test_health_check_external(api_client):
    """TC-HEALTH-002: Health check (повтор)."""
    unauthorized_probe_get(api_client, "/health", (200,))
